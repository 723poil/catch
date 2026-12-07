"""인증된 로컬 HTTP 연결로 감시 페이지와 알림함을 관리한다."""

from datetime import datetime
from urllib.parse import quote, urlencode

import httpx

from src.application.notion_watch_desktop import InboxPage, InboxRow, PageRow
from src.infrastructure.local_api_client.local_http import local_client, response_json


def rows(payload: object, key: str) -> list[dict[str, object]]:
    """응답의 행 배열과 각 행의 객체 형식을 확인한다."""
    if not isinstance(payload, dict) or not isinstance(values := payload.get(key), list):
        raise ValueError("알림함 응답 형식을 확인하세요.")
    result: list[dict[str, object]] = []
    for row in values:
        if not isinstance(row, dict):
            raise ValueError("알림함 행 형식을 확인하세요.")
        result.append(row)
    return result


def string(row: dict[str, object], key: str) -> str:
    """응답 문자열을 확인하고 누락을 오류로 알린다."""
    value = row.get(key)
    if not isinstance(value, str):
        raise ValueError("알림함 응답에 필요한 값이 없습니다.")
    return value


class NotionWatchApi:
    """감시 경로의 로컬 인증 요청과 응답 검사를 담당한다."""

    def __init__(self, address: str, token: str) -> None:
        """검증된 로컬 주소와 자격 증명을 보관한다."""
        self.address, self.token = address, token

    def _request(self, method: str, path: str, body: dict[str, object] | None = None) -> object:
        """응답 본문이나 요청 주소가 오류 메시지로 노출되지 않게 한다."""
        try:
            with local_client(self.address, self.token, timeout=5) as client:
                response = client.request(method, "/v1/notion-watch/" + path, json=body)
                if response.status_code == 422:
                    raise ValueError("페이지 주소와 입력값을 확인하세요.")
                response.raise_for_status()
                return response_json(response, max_bytes=8_388_608) if method == "GET" else None
        except httpx.HTTPError:
            raise ValueError("로컬 서비스 요청을 완료하지 못했습니다.") from None

    def set_interval(self, seconds: int) -> None:
        """메뉴에서 고른 주기를 로컬 서비스에 저장한다."""
        self._request("PUT", "interval", {"seconds": seconds})

    def pages(self) -> tuple[PageRow, ...]:
        """감시 페이지 식별자와 주소를 읽는다."""
        return tuple(
            PageRow(string(r, "id"), string(r, "url"))
            for r in rows(self._request("GET", "pages"), "pages")
        )

    def inbox(self, archived: bool, before: str | None = None) -> InboxPage:
        """통합 목록 또는 이전 보관 목록을 읽고 알림 상태를 확인한다."""
        result: list[InboxRow] = []
        params = {"archived": "true"} if archived else {}
        if before is not None:
            params["before"] = before
        path = "inbox?" + urlencode(params) if params else "inbox"
        payload = self._request("GET", path)
        if not isinstance(payload, dict):
            raise ValueError("알림함 응답을 확인하세요.")
        next_cursor = payload.get("next")
        if next_cursor is not None and (not isinstance(next_cursor, str) or not next_cursor):
            raise ValueError("다음 페이지 주소를 확인하세요.")
        items = rows(payload, "items")
        if len(items) > 50:
            raise ValueError("한 번에 표시할 알림 수를 초과했습니다.")
        for row in items:
            read, stored = row.get("read"), row.get("archived")
            if not isinstance(read, bool) or not isinstance(stored, bool):
                raise ValueError("알림 상태를 확인하세요.")
            occurred_at = string(row, "occurredAt")
            try:
                timestamp = datetime.fromisoformat(occurred_at)
            except ValueError:
                raise ValueError("알림 시각을 확인하세요.") from None
            if timestamp.tzinfo is None:
                raise ValueError("알림 시각의 시간대를 확인하세요.")
            result.append(
                InboxRow(
                    string(row, "id"),
                    string(row, "title"),
                    string(row, "body"),
                    string(row, "url"),
                    occurred_at,
                    read,
                    stored,
                )
            )
        interval = payload.get("intervalSeconds")
        if interval is not None and (type(interval) is not int or not 60 <= interval <= 86400):
            raise ValueError("수집 주기 응답을 확인하세요.")
        return InboxPage(tuple(result), next_cursor, interval)

    def add(self, url: str) -> None:
        """사용자가 입력한 페이지 주소를 등록한다."""
        self._request("POST", "pages", {"url": url})

    def remove(self, identifier: str) -> None:
        """선택한 페이지의 감시를 해제한다."""
        self._request("DELETE", "pages/" + quote(identifier, safe=""))

    def mark_all_read(self) -> None:
        """기존 보관 상태를 유지하며 모든 알림을 읽음 처리한다."""
        self._request("POST", "inbox/mark-all-read")

    def update(
        self, identifier: str, *, read: bool | None = None, archived: bool | None = None
    ) -> None:
        """변경한 필드만 서버에 전달한다."""
        body: dict[str, object] = {}
        if read is not None:
            body["read"] = read
        if archived is not None:
            body["archived"] = archived
        self._request("PATCH", "inbox/" + quote(identifier, safe=""), body)
