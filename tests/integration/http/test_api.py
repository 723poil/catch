"""본인 인증과 안전한 상태 응답을 검증한다."""

import httpx

from src.bootstrap.composition.wiring import build_api
from src.bootstrap.environment import app_environment


async def test_authentication_and_status() -> None:
    """잘못된 인증은 거부하고 실제 연결되지 않은 서비스를 정직하게 표시한다."""
    token = "test-secret-" * 5
    app = build_api(app_environment({"LOCAL_API_TOKEN": token, "NOTION_TOKEN": "private-notion"}))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://local"
    ) as client:
        assert (await client.get("/v1/status")).status_code == 401
        assert (
            await client.get("/v1/status", headers={"Authorization": "Bearer wrong"})
        ).status_code == 401
        response = await client.get(
            "/v1/status",
            headers={"Authorization": f"Bearer {token}", "Origin": "https://example.com"},
        )
        assert response.status_code == 200
        assert response.json()["phase"] == "notion_watch"
        assert "private-notion" not in response.text
        assert token not in response.text
        assert response.headers["cache-control"] == "no-store"
        assert "access-control-allow-origin" not in response.headers
