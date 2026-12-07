"""소스 설정이 주고받는 편집값과 저장·조회 계약이다."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from src.application.settings.work_settings import (
    Settings,
    WorkSettingsDocument,
)
from src.domain.alerts.category_event_alerts import EventAlertSelection
from src.domain.source_display import SourceCategory, SourceDisplay

# 표 목록 한 번에 보여 줄 최대 개수다. 더 많으면 Notion 검색 결과의 최근 편집 순으로 자른다.
MAX_SOURCE_TABLES = 300


class SourceSettingsError(ValueError):
    """연결·입력 오류를 원본 응답과 분리한다."""


@dataclass(frozen=True)
class SourceColumn:
    """행을 읽지 않고 편집에 필요한 칼럼과 선택 값을 반환한다."""

    id: str = field(repr=False)
    name: str
    kind: str
    options: tuple[str, ...] = ()
    option_ids: tuple[str, ...] = field(default=(), repr=False)

    def __post_init__(self) -> None:
        """ID가 있는 경우 각 선택값과 유일하게 일대일로 대응해야 한다."""
        if self.option_ids and (
            self.kind not in {"select", "status"}
            or len(self.options) != len(self.option_ids)
            or len(set(self.option_ids)) != len(self.option_ids)
            or any(not value.strip() for value in self.option_ids)
        ):
            raise ValueError("원본 선택값의 ID 연결을 확인하세요.")


@dataclass(frozen=True)
class SourceSchema:
    """선택 가능한 데이터 소스와 매핑에 쓰는 스키마다."""

    id: str = field(repr=False)
    name: str
    columns: tuple[SourceColumn, ...]
    round_titles: tuple[str, ...] = ()
    parent_numbers: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceTable:
    """연동이 읽을 수 있는 원본 표 하나의 ID와 이름이다."""

    id: str = field(repr=False)
    title: str


class SourceCatalog(Protocol):
    """프로바이더의 메타데이터 조회를 편집 화면에서 분리한다."""

    def inspect(self, reference: str, *, rounds: bool) -> tuple[SourceSchema, ...]:
        """입력한 참조에서 선택 가능한 스키마를 읽는다."""
        ...

    def tables(self) -> tuple[SourceTable, ...]:
        """주소를 몰라도 고를 수 있도록 연동에 공유된 표 목록을 읽는다."""
        ...


class SourceSettingsStore(Protocol):
    """공통 JSON에서 소스 목록만 편집하는 저장 계약이다."""

    def read_validated(self) -> tuple[WorkSettingsDocument, Settings] | None:
        """같은 읽기에서 얻은 설정 문서와 검증된 매핑을 반환한다."""
        ...

    def observed_choices(
        self, category_id: str, now: datetime, max_age_seconds: int
    ) -> dict[str, tuple[str, ...]]:
        """현재 설정과 같은 시점의 정상 스냅샷에서 선택값만 읽는다."""
        ...

    def save_document(
        self,
        revision: int,
        payload: dict[str, object],
        *,
        event_selections: tuple[EventAlertSelection, ...] = (),
    ) -> tuple[WorkSettingsDocument, Settings]:
        """같은 버전에서 저장한 문서와 실제로 확정한 매핑을 반환한다."""
        ...


@dataclass(frozen=True)
class SourceDraft:
    """관리자 화면에 전달하는 버전이 있는 소스 편집값이다."""

    revision: int
    sources: tuple[dict[str, object], ...] = field(repr=False)


@dataclass(frozen=True)
class CategoryDraft:
    """소스 목록과 분리된 카테고리 편집값이다."""

    revision: int
    categories: tuple[SourceCategory, ...]
    event_selections: tuple[EventAlertSelection, ...] = ()


type CollectionDraft = SourceDraft | CategoryDraft


@dataclass(frozen=True)
class SourceSettingsState:
    """저장한 편집값과 수집 재시작 필요 여부다."""

    settings: SourceDraft
    restart_required: bool
    active_display: tuple[SourceDisplay, ...] = ()
    categories: tuple[SourceCategory, ...] = ()

    @property
    def initialized(self) -> bool:
        """저장 문서가 있으면 설정이 준비된 상태다."""
        return self.settings.revision > 0


class SourceSettingsClient(Protocol):
    """관리자 설정이 사용하는 조회·저장·칼럼 탐색이다."""

    def read(self) -> SourceSettingsState:
        """저장 소스를 읽는다."""
        ...

    def observed_choices(self, category_id: str) -> dict[str, tuple[str, ...]]:
        """카테고리의 원본 선택·상태 칼럼에서 수집한 규칙 후보를 읽는다."""
        ...

    def save(self, value: CollectionDraft) -> SourceSettingsState:
        """버전을 확인하고 소스나 카테고리 중 제출한 쪽만 교체한다."""
        ...

    def inspect(self, provider: str, reference: str, *, rounds: bool) -> tuple[SourceSchema, ...]:
        """선택한 프로바이더에서 속성을 조회한다."""
        ...

    def tables(self, provider: str) -> tuple[SourceTable, ...]:
        """선택한 프로바이더에서 연결할 수 있는 표 목록을 읽는다."""
        ...
