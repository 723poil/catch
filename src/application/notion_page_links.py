"""기존 소스 설정과 저장 자료의 Notion 이동 주소를 검증한다."""

from src.application.notion_links import notion_link


class PageLinksError(Exception):
    """주소 원문 없이 입력·동시 변경을 구분한다."""

    def __init__(self, code: str) -> None:
        """알 수 없는 오류 문자열을 외부에 노출하지 않는다."""
        self.code = code if code in {"invalid", "conflict"} else "storage"
        super().__init__(self.code)


def page_url(value: object) -> str | None:
    """빈 주소는 이동 끄기로 처리하고 Notion HTTPS만 허용한다."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str) or len(value) > 4096:
        raise PageLinksError("invalid")
    result = notion_link(value.strip())
    if result is None:
        raise PageLinksError("invalid")
    return result
