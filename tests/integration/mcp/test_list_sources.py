"""기존 설치본의 스냅샷이 변경된 HTTP 경계에 노출되지 않는지 확인한다."""

from pathlib import Path

import httpx

from src.bootstrap.composition.wiring import build_api
from src.bootstrap.environment import AppEnvironment
from tests.fixtures.mcp_lists import ADMIN, RAW_TEXT, business_state, prepare


async def test_old_snapshot_is_private_after_transition(tmp_path: Path) -> None:
    """가상 원천에서 저장한 원본을 보존하고 제거한 공개 경로의 접근을 차단한다."""
    database, settings = await prepare(tmp_path / "lists.sqlite3")
    app = build_api(AppEnvironment(ADMIN, database=str(database.path)), settings)
    before = await business_state(database)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://fixture",
        headers={"Authorization": f"Bearer {ADMIN}"},
    ) as client:
        for path in (
            "/v1/source-settings",
            "/v1/notion/page-links",
            "/v1/today",
            "/v1/tasks/statuses",
            "/v1/mcp/list-access/tokens",
            "/mcp-lists/",
        ):
            response = await client.get(path)
            assert response.status_code == 404
            assert RAW_TEXT not in response.text
        for method, path in (("POST", "/v1/tasks/search"), ("PUT", "/v1/collection/interval")):
            assert (await client.request(method, path)).status_code == 404
        assert (await client.get("/v1/notion-watch/pages")).json() == {"pages": []}
        assert (await client.get("/v1/notion-watch/inbox")).json() == {
            "items": [],
            "intervalSeconds": None,
        }
    assert await business_state(database) == before
