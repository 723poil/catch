"""로컬 API가 주고받는 소스 설정 요청과 응답을 변환한다."""

from uuid import UUID

from src.application.notion_links import notion_link
from src.application.settings.category_settings_codec import (
    category_documents,
    parse_categories,
    read_category,
)
from src.application.settings.settings_validation import nonblank
from src.application.settings.source_settings_contracts import (
    MAX_SOURCE_TABLES,
    CategoryDraft,
    CollectionDraft,
    SourceColumn,
    SourceDraft,
    SourceSchema,
    SourceSettingsError,
    SourceTable,
)
from src.application.settings.work_settings import (
    source_documents,
)
from src.domain.alerts.category_event_alerts import EVENT_ALERT_TRIGGERS, EventAlertSelection
from src.domain.alerts.source_alerts import is_source_alert_kind
from src.domain.source_display import SourceDisplay


def draft_payload(value: CollectionDraft) -> dict[str, object]:
    """편집한 목록과 버전만 전송한다."""
    if isinstance(value, CategoryDraft):
        return {
            "revision": value.revision,
            "categories": category_documents(value.categories),
            **(
                {
                    "eventSelections": [
                        {
                            "categoryId": item.category_id,
                            "trigger": item.trigger,
                            "enabled": item.enabled,
                        }
                        for item in value.event_selections
                    ]
                }
                if value.event_selections
                else {}
            ),
        }
    return {"revision": value.revision, "sources": list(value.sources)}


def parse_collection_draft(value: object) -> CollectionDraft:
    """카테고리 요청과 수집 연결 요청을 구분한다."""
    if isinstance(value, dict) and set(value) - {"eventSelections"} == {"revision", "categories"}:
        revision = value["revision"]
        if type(revision) is not int or revision < 0:
            raise SourceSettingsError("카테고리 설정을 확인하세요.")
        try:
            return CategoryDraft(
                revision,
                parse_categories(value["categories"]),
                parse_event_selections(value.get("eventSelections", [])),
            )
        except (ValueError, KeyError):
            raise SourceSettingsError("카테고리 이름을 입력하고 중복을 확인하세요.") from None
    return parse_source_draft(value)


def parse_event_selections(value: object) -> tuple[EventAlertSelection, ...]:
    """사용자가 변경한 카테고리 규칙 스위치만 받는다."""
    if not isinstance(value, list):
        raise ValueError
    result = []
    for item in value:
        if not isinstance(item, dict) or set(item) != {"categoryId", "trigger", "enabled"}:
            raise ValueError
        identifier, trigger = map(nonblank, (item["categoryId"], item["trigger"]))
        if trigger not in EVENT_ALERT_TRIGGERS or type(item["enabled"]) is not bool:
            raise ValueError
        result.append(EventAlertSelection(str(UUID(identifier)), trigger, item["enabled"]))
    if len({(item.category_id, item.trigger) for item in result}) != len(result):
        raise ValueError
    return tuple(result)


def parse_source_draft(value: object) -> SourceDraft:
    """관리자 요청과 응답의 기본 입력 범위를 확인한다."""
    if (
        not isinstance(value, dict)
        or set(value) != {"revision", "sources"}
        or type(value["revision"]) is not int
        or value["revision"] < 0
    ):
        raise SourceSettingsError("수집 소스 설정을 확인하세요.")
    return SourceDraft(value["revision"], tuple(source_documents({"sources": value["sources"]})))


def schema_payload(schema: SourceSchema) -> dict[str, object]:
    """메타데이터만 직렬화한다."""
    return {
        "id": schema.id,
        "name": schema.name,
        "columns": [
            {
                "id": item.id,
                "name": item.name,
                "kind": item.kind,
                "options": list(item.options),
                **({"optionIds": list(item.option_ids)} if item.option_ids else {}),
            }
            for item in schema.columns
        ],
        "roundTitles": list(schema.round_titles),
        "parentNumbers": list(schema.parent_numbers),
    }


def tables_payload(tables: tuple[SourceTable, ...]) -> list[dict[str, str]]:
    """표 목록을 관리자 화면 응답으로 바꾼다."""
    return [{"id": table.id, "title": table.title} for table in tables]


def parse_tables(value: object) -> tuple[SourceTable, ...]:
    """표 목록 응답을 검사한 뒤 타입을 좁힌다."""
    if not isinstance(value, list) or len(value) > MAX_SOURCE_TABLES:
        raise ValueError("표 목록 응답을 확인하세요.")
    tables = []
    for item in value:
        if not isinstance(item, dict) or set(item) != {"id", "title"}:
            raise ValueError("표 목록 응답을 확인하세요.")
        identifier, title = item["id"], item["title"]
        if not isinstance(identifier, str) or not identifier or not isinstance(title, str):
            raise ValueError("표 목록 응답을 확인하세요.")
        tables.append(SourceTable(identifier, title[:200]))
    return tuple(tables)


def parse_schemas(value: object) -> tuple[SourceSchema, ...]:
    """로컬 응답의 칼럼과 선택값을 같은 계약으로 좁힌다."""
    if not isinstance(value, list) or len(value) > 16:
        raise ValueError
    result = []
    for schema in value:
        if not isinstance(schema, dict):
            raise ValueError
        columns, rounds = schema.get("columns"), schema.get("roundTitles")
        if not isinstance(columns, list) or not isinstance(rounds, list):
            raise ValueError
        numbers = schema.get("parentNumbers", [])
        if not isinstance(numbers, list):
            raise ValueError
        parsed = []
        for column in columns:
            if not isinstance(column, dict) or not isinstance(column.get("options"), list):
                raise ValueError
            ids = column.get("optionIds", [])
            if not isinstance(ids, list):
                raise ValueError
            parsed.append(
                SourceColumn(
                    nonblank(column["id"]),
                    nonblank(column["name"]),
                    nonblank(column["kind"]),
                    tuple(nonblank(item) for item in column["options"]),
                    tuple(nonblank(item) for item in ids),
                )
            )
        result.append(
            SourceSchema(
                nonblank(schema["id"]),
                nonblank(schema["name"]),
                tuple(parsed),
                tuple(nonblank(name) for name in rounds),
                tuple(nonblank(name) for name in numbers),
            )
        )
    return tuple(result)


def display_payload(value: SourceDisplay) -> dict[str, object]:
    """활성 화면의 표시 자료만 전달한다."""
    return {
        "id": value.id,
        "kind": value.kind,
        "section": value.section,
        "name": value.name,
        "color": value.color,
        "sort": value.sort,
        "sortDirection": value.sort_direction,
        "url": value.url,
        "calendarVisible": value.calendar_visible,
        "flexible": value.flexible,
        "category": {"id": value.category.id, "name": value.category.name}
        if value.category
        else None,
        "events": [
            list(event)
            for event in value.events
            if value.channels != ()
            and (
                is_source_alert_kind(event[0])
                or value.notification_types is None
                or event[0] in value.notification_types
            )
        ],
    }


def parse_active_display(value: object) -> tuple[SourceDisplay, ...]:
    """관리자 응답의 활성 카드 구성을 검증한다."""
    if not isinstance(value, list):
        raise ValueError
    result = []
    for raw in value:
        if not isinstance(raw, dict):
            raise ValueError
        kind = raw.get("kind")
        if kind not in ("task", "meeting", "leave"):
            raise ValueError
        identifier = nonblank(raw["id"])
        name = nonblank(raw["name"]) if raw.get("name") is not None else None
        color = nonblank(raw["color"]) if raw.get("color") is not None else None
        result.append(
            SourceDisplay(
                identifier,
                kind,
                nonblank(raw["section"]),
                name,
                color,
                nonblank(raw["sort"]),
                url=notion_link(raw.get("url")),
                calendar_visible=raw.get("calendarVisible", True) is True,
                category=read_category(raw.get("category")),
                flexible=raw.get("flexible") is True,
                sort_direction=nonblank(raw.get("sortDirection", "asc")),
                events=parse_display_events(raw.get("events", [])),
            )
        )
    return tuple(result)


def parse_display_events(value: object) -> tuple[tuple[str, str], ...]:
    """활성 카테고리에서 쓸 알림 키와 이름을 확인한다."""
    if not isinstance(value, list):
        raise ValueError
    events: list[tuple[str, str]] = []
    for event in value:
        if not isinstance(event, list) or len(event) != 2:
            raise ValueError
        events.append((nonblank(event[0]), nonblank(event[1])))
    return tuple(events)
