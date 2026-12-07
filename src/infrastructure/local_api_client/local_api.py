"""인증된 로컬 API를 읽는 외부 조회 어댑터다."""

import httpx

from src.application.errors import StatusReadError
from src.application.workday import workday_summary
from src.infrastructure.local_api_client.api_decoding import json_object
from src.infrastructure.local_api_client.day_response import day_view
from src.infrastructure.local_api_client.local_http import response_json


class LocalStatusReader:
    """조회 포트의 HTTP 구현이며 다른 서비스 자격정보는 보유하지 않는다."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        """MCP 실행 수명에 연결된 로컬 조회 클라이언트를 받는다."""
        self._client = client

    async def read_status(self) -> dict[str, object]:
        """리다이렉트와 프록시 환경을 사용하지 않고 원본 HTTP 오류를 숨긴다."""
        return await self._read("/v1/status")

    async def read_workday(self) -> dict[str, object]:
        """기존 근무 API 응답을 검증하고 조회에 필요한 사실만 반환한다."""
        try:
            return workday_summary(day_view(await self._read("/v1/day")))
        except (ValueError, KeyError, TypeError):
            raise StatusReadError("오늘 근무 기록 조회에 실패했습니다.") from None

    async def _read(self, path: str) -> dict[str, object]:
        """인증된 읽기 경로의 응답 크기와 JSON 객체를 확인한다."""
        try:
            response = await self._client.get(path)
            response.raise_for_status()
            return json_object(response_json(response, max_bytes=1024 * 1024))
        except (httpx.HTTPError, ValueError):
            raise StatusReadError("로컬 앱 조회에 실패했습니다.") from None
