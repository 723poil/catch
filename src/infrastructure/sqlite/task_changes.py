"""이전 스냅샷 알림의 발송 가능 상태를 검증한다."""

import json
from dataclasses import asdict

from src.application.errors import QueryReadError, SnapshotError
from src.domain.models import SourceMapping, Task
from src.domain.task_changes import TaskFacts, task_facts
from src.domain.work_dates import canonical_identity
from src.infrastructure.sqlite.decoding import decode_item
from src.infrastructure.sqlite.notification_keys import notification_key
from src.utils.fingerprints import fingerprint


def facts_hash(facts: TaskFacts) -> str:
    """관측 시각·제목·다른 담당자 순서가 기존 알림을 중복시키지 않게 한다."""
    return fingerprint(asdict(facts))


def task_from_payload(payload: str, source: SourceMapping) -> Task:
    """손상된 이전 자료를 없는 업무로 가장하지 않는다."""
    value: object = json.loads(payload)
    item = decode_item(value, source)
    if not isinstance(item, Task):
        raise QueryReadError()
    return item


def task_job_current(row: dict[str, object], user_id: str | None) -> bool:
    """발송 직전 현재 스냅샷의 본인·변경 사실·가용성을 함께 확인한다."""
    if (
        user_id is None
        or row["current_availability"] != "present"
        or row["change_mapping"] != row["current_mapping"]
    ):
        return False
    user = canonical_identity(user_id)
    if row["change_user"] != notification_key(user):
        return False
    payload, source = row["current_payload"], row["change_source"]
    if not isinstance(payload, str) or not isinstance(source, str):
        raise SnapshotError("storage_failed")
    try:
        current = task_from_payload(payload, SourceMapping("task", source, {}))
        facts = task_facts(current, user)
        return facts.assigned and facts_hash(facts) == row["change_after_hash"]
    except (ValueError, TypeError, KeyError):
        raise SnapshotError("storage_failed") from None
