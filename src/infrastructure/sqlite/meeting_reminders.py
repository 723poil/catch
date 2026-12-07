"""이전 스냅샷 알림의 발송 가능 상태를 검증한다."""

import json
from datetime import datetime

from src.application.errors import QueryReadError, SnapshotError
from src.domain.models import CalendarEvent, SourceMapping
from src.domain.work_dates import canonical_identity
from src.infrastructure.sqlite.decoding import decode_item


def meeting_job_current(row: dict[str, object], user_id: str | None, now: datetime) -> bool:
    """실행권 뒤에도 현재 본인 참석·유형·취소·시각·매핑을 다시 검사한다."""
    if user_id is None or row["current_availability"] != "present":
        return False
    if row["current_mapping"] != row["meeting_mapping_hash"]:
        return False
    payload, source_id = row["current_payload"], row["meeting_source_id"]
    if not isinstance(payload, str) or not isinstance(source_id, str):
        raise SnapshotError("invalid_snapshot")
    try:
        value: object = json.loads(payload)
        item = decode_item(value, SourceMapping("meeting", source_id, {}))
        if not isinstance(item, CalendarEvent):
            raise QueryReadError()
        start = row["meeting_start_at"]
        # 예약 정책을 바꾸더라도 승인에는 저장한 시작 시각과 현재 회의 사실을 사용한다.
        return (
            item.id == row["meeting_item_id"]
            and item.event_type == "meeting"
            and not item.cancelled
            and canonical_identity(user_id) in {canonical_identity(p) for p in item.participant_ids}
            and item.period is not None
            and item.period.kind == "instant"
            and datetime.fromisoformat(item.period.start).timestamp() == start
            and isinstance(start, (int, float))
            and now.timestamp() < start
        )
    except (ValueError, TypeError, QueryReadError):
        raise SnapshotError("invalid_snapshot") from None
