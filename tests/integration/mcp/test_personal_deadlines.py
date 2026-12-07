"""발급한 개인 MCP 키의 근무 조회와 알림함 접근 경계를 검증한다."""

from pathlib import Path

import httpx

from src.bootstrap.composition.wiring import build_api
from src.bootstrap.environment import AppEnvironment
from src.infrastructure.sqlite.connection import Database
from src.infrastructure.sqlite.schema import migrate


async def test_personal_access_cannot_read_inbox(tmp_path: Path) -> None:
    """발급 키는 상태·근무만 읽으며 비밀값 재조회나 알림 변경을 할 수 없다."""
    database = Database(str(tmp_path / "personal.sqlite3"))
    await migrate(database)
    admin = "fixture-admin-" * 4
    app = build_api(AppEnvironment(admin, database=str(database.path)))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://fixture",
        headers={"Authorization": f"Bearer {admin}"},
    ) as client:
        issued = await client.post("/v1/mcp/tokens", json={"name": "fixture", "expiresInDays": 1})
        assert issued.is_success
        token, identifier = issued.json()["token"], issued.json()["id"]
        assert token not in (await client.get("/v1/mcp/settings")).text
        consumer = {"Authorization": f"Bearer {token}"}
        for path in ("/v1/status", "/v1/day"):
            assert (await client.get(path, headers=consumer)).is_success
        for path in ("/v1/notion-watch/pages", "/v1/notion-watch/inbox", "/v1/mcp/settings"):
            assert (await client.get(path, headers=consumer)).status_code == 403
        assert (await client.post("/v1/mcp/tokens/" + identifier + "/revoke")).is_success
        assert (await client.get("/v1/day", headers=consumer)).status_code == 401
