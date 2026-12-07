"""개인 업무 조회의 입력과 저장소 읽기 결과다."""

from dataclasses import dataclass
from datetime import datetime

from src.domain.models import WorkItem


@dataclass(frozen=True)
class SourceSnapshot:
    """정상 자료와 직전 실행 상태를 함께 전달하는 읽기 모델이다."""

    source_id: str
    kind: str
    last_success_at: datetime | None
    latest_run_status: str | None
    mapping_matches: bool
    items: tuple[WorkItem, ...]
    next_scheduled_at: datetime | None = None
    status_options: tuple[str, ...] | None = None
