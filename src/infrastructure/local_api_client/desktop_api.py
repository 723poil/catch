"""메뉴바를 위한 인증된 루프백 API 어댑터다."""

import httpx

from src.application.day_ports import DayConflictError, DayInputError
from src.application.desktop import (
    DayUpdate,
    DayView,
)
from src.application.errors import StatusReadError
from src.infrastructure.local_api_client.api_decoding import (
    json_object,
)
from src.infrastructure.local_api_client.day_response import day_view
from src.infrastructure.local_api_client.local_http import local_client, response_json


class DesktopApi:
    """DB·Notion 자격정보 없이 공통 로컬 포트·토큰만 사용한다."""

    def __init__(
        self, address: str, token: str, *, transport: httpx.BaseTransport | None = None
    ) -> None:
        """bootstrap에서 검증한 루프백 주소와 테스트 전송을 받는다."""
        self._address = address
        self._token = token
        self._transport = transport

    def _client(self) -> httpx.Client:
        """프록시·리다이렉트를 끄고 GUI 종료를 위해 요청 대기를 제한한다."""
        return local_client(self._address, self._token, timeout=3, transport=self._transport)

    def _payload(self, response: httpx.Response) -> dict[str, object]:
        """응답 크기와 JSON 객체 여부를 확인한다."""
        response.raise_for_status()
        value: object = response_json(response, max_bytes=1024 * 1024)
        return json_object(value)

    def fetch(self) -> DayView:
        """출퇴근 입력에 필요한 오늘의 기록만 조회한다."""
        try:
            with self._client() as client:
                return day_view(self._payload(client.get("/v1/day")))
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise StatusReadError("오늘 근무 기록을 읽지 못했습니다.") from None

    def save(self, update: DayUpdate) -> DayView:
        """쓰기 성공 응답으로만 갱신하고 충돌이나 오류는 재전송하지 않는다."""
        try:
            with self._client() as client:
                response = client.put("/v1/day", json=update.payload())
                if response.status_code == 409:
                    raise DayConflictError()
                if response.status_code in {413, 422}:
                    raise DayInputError()
                saved = day_view(self._payload(response))
                if saved.update.day != update.day or saved.update.revision != update.revision + 1:
                    raise ValueError
                return saved
        except (DayConflictError, DayInputError):
            raise
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise StatusReadError(
                "저장 여부를 확인하지 못했습니다. 새로고침 후 기록을 확인하세요."
            ) from None
