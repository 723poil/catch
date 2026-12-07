"""소스 편집 시 저장된 속성 연결을 복원하고 역할별 후보를 고른다."""

from urllib.parse import unquote

from src.application.settings.source_settings_contracts import SourceColumn, SourceSchema
from src.domain.models import SourceKind
from src.domain.source_roles import ColumnRole
from src.domain.work_dates import canonical_identity

EVENT_CHOICES = ("other", "meeting", "leave")


# 새 표에서 종류가 맞는 첫 칼럼을 미리 골라 둘 역할이다. 사람 칸은 본인 ID 설정이 필요해 고르지 않는다.
AUTO_ROLES = frozenset({"title", "status", "dueDate", "period"})


def uses_saved_layout(
    original: dict[str, object], schema_id: str | None, has_profiles: bool, rounds: bool
) -> bool:
    """같은 표와 같은 차시 탐색 방식에서만 저장한 매핑을 재사용한다."""
    saved = original.get("dataSourceId")
    if not isinstance(saved, str):
        return False

    saved_rounds = "parentTitleProperty" in original or "roundTitleProperty" in original
    if rounds != saved_rounds:
        return False

    if schema_id is None:
        return not has_profiles

    return canonical_identity(schema_id) == canonical_identity(saved)


def matches_property(candidate: str, previous: str | None, rounds: bool) -> bool:
    """하위 표는 이름을 그대로 비교하고 일반 표는 속성 ID의 인코딩 차이를 허용한다."""
    if previous is None:
        return False

    return candidate == previous if rounds else unquote(candidate) == unquote(previous)


def selected_properties(selected: dict[str, str], original: object, rounds: bool) -> dict[str, str]:
    """같은 속성을 다시 선택하면 저장된 ID의 원래 표기를 보존한다."""
    if not isinstance(original, dict):
        return selected

    return {
        key: previous
        if isinstance(previous := original.get(key), str)
        and matches_property(candidate, previous, rounds)
        else candidate
        for key, candidate in selected.items()
    }


def saved_choices(original: dict[str, object], kind: SourceKind) -> dict[str, int]:
    """이미 저장된 일정 분류와 휴가 승인 값을 같은 이름으로 복원한다."""
    if kind == "meeting":
        rules = original.get("eventTypes", {})
        if not isinstance(rules, dict):
            return {}

        return {
            name: EVENT_CHOICES.index(value)
            for name, value in rules.items()
            if value in EVENT_CHOICES
        }

    if kind not in ("task", "leave"):
        return {}

    values = original.get("approvedValues" if kind == "leave" else "completedStatuses")
    if not isinstance(values, list):
        return {}

    return {str(name): 1 for name in values}


def column_value(column: SourceColumn, *, rounds: bool) -> str:
    """일반 표는 속성 ID로, 차시별 하위 표는 공통 이름으로 연결한다."""
    return column.name if rounds else column.id


def initial_mapping(
    original: dict[str, object],
    schema: SourceSchema | None,
    kind: SourceKind,
    *,
    rounds: bool,
    same_layout: bool,
) -> tuple[dict[str, str], dict[str, int]]:
    """같은 표 구성과 업무 종류에서만 저장한 매핑과 분류 옵션을 복원한다."""
    restore = same_layout and kind == original.get("kind")
    raw = original.get("properties") if restore else None
    selected = {str(key): str(value) for key, value in raw.items()} if isinstance(raw, dict) else {}
    choices = saved_choices(original, kind) if restore else {}

    # 휴가에는 제목 연결을 제안하지 않고, 기존 제목 선택이 있으면 유지한다.
    if schema is None or kind == "leave" or "title" in selected:
        return selected, choices

    title = next((column for column in schema.columns if column.kind == "title"), None)
    if title is not None:
        selected["title"] = column_value(title, rounds=rounds)

    return selected, choices


def role_choices(
    role: ColumnRole,
    schema: SourceSchema,
    selected: dict[str, str],
    *,
    rounds: bool,
    new_source: bool,
) -> tuple[tuple[SourceColumn, ...], int]:
    """역할에 맞는 칼럼과 선택 위치를 반환하며 0은 연결 해제를 뜻한다."""
    columns = tuple(column for column in schema.columns if column.kind in role.types)
    previous = selected.get(role.key, "")

    for index, column in enumerate(columns, 1):
        if matches_property(column_value(column, rounds=rounds), previous, rounds):
            return columns, index

    # 새 연결의 기본 역할에만 첫 후보를 제안하고 명시된 선택이 사라졌다면 대체하지 않는다.
    if columns and new_source and role.key in AUTO_ROLES and role.key not in selected:
        return columns, 1
    return columns, 0
