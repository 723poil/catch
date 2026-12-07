"""유스케이스의 실행 식별자와 안전한 입력 값이다."""

from dataclasses import dataclass, field

from src.domain.models import SourceMapping


@dataclass(frozen=True)
class SyncRun:
    """소스의 실행 세대와 매핑 근거를 식별한다."""

    id: int
    source_id: str
    kind: str
    generation: int
    mapping_hash: str
    source: SourceMapping | None = field(default=None, repr=False, compare=False)
