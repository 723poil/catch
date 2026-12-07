"""로컬 API 응답에서 공통 값과 표시 칼럼을 검증한다."""

from datetime import datetime

from src.utils.json_values import boolean, json_object, text


def instant(value: object) -> datetime | None:
    """시점은 시간대가 명시돼 있어야 한다."""
    if value is None:
        return None
    result = datetime.fromisoformat(text(value))
    if result.tzinfo is None:
        raise ValueError
    return result


def strings(value: object) -> tuple[str, ...]:
    """알림 코드를 정상 목록으로 가장하지 않도록 타입을 검사한다."""
    if not isinstance(value, list):
        raise ValueError
    return tuple(text(item) for item in value)


def parse_display_fields(value: object) -> tuple[tuple[str, str], ...] | None:
    """기본 표시와 직접 비워 둔 사용자 표시를 구분한다."""
    fields, _ = parse_menu_display_fields(value)
    return fields


def parse_menu_display_fields(
    value: object,
) -> tuple[tuple[tuple[str, str], ...] | None, frozenset[int]]:
    """칼럼 순서로 배지를 식별하고 표시 방식이 없는 이전 응답은 텍스트로 읽는다."""
    if value is None:
        return None, frozenset()
    if not isinstance(value, list):
        raise ValueError
    fields = []
    badges: set[int] = set()
    for index, raw in enumerate(value):
        field = json_object(raw)
        fields.append((text(field["label"]), text(field["value"])))
        if boolean(field.get("badge", False)):
            badges.add(index)
    return tuple(fields), frozenset(badges)


def error_code(payload: object) -> str | None:
    """로컬 API 오류 본문의 detail에서 문자열 코드만 읽는다."""
    detail = payload.get("detail") if isinstance(payload, dict) else None
    code = detail.get("code") if isinstance(detail, dict) else None
    return code if isinstance(code, str) else None
