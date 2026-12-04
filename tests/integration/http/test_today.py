"""등록된 페이지의 관측과 저장된 개인 알림의 HTTP 계약을 확인한다."""

from pathlib import Path

import httpx

from src.application.notion_watch import WatchEvent
from src.bootstrap.environment import AppEnvironment
from src.bootstrap.wiring import build_api
from src.infrastructure.sqlite.connection import Database
from src.infrastructure.sqlite.notion_watch import SQLiteWatchStore
from src.infrastructure.sqlite.schema import migrate


async def test_watch_inbox_survives_page_removal(tmp_path: Path) -> None:
    """처음 등록한 상태를 기준으로 삼고 새 변경은 읽음과 보관을 독립 저장한다."""
    token = "fake-local-api-token-" * 3
    database = Database(str(tmp_path / "watch.sqlite3"))
    await migrate(database)
    app = build_api(AppEnvironment(token, database=str(database.path)))
    store = SQLiteWatchStore(database)
    page = "a" * 32
    url = f"https://app.notion.com/p/{page}"
    prefix = "/v1/notion-watch"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://local"
    ) as client:
        assert (await client.get(prefix + "/inbox")).status_code == 401
        assert (await client.post(prefix + "/pages", json={"url": url})).status_code == 401
        client.headers["Authorization"] = f"Bearer {token}"
        assert (await client.get(prefix + "/pages")).json() == {"pages": []}
        assert (await client.post(prefix + "/pages", json={"url": "private"})).status_code == 422
        assert (await client.post(prefix + "/pages", json={"url": url})).is_success
        assert (await client.get(prefix + "/pages")).json() == {"pages": [{"id": page, "url": url}]}

        # 첫 관측과 후속 회차를 같은 DB에 적용해 실제 조회 응답을 확인한다.
        store.record(page, store.checkpoint(page, "user"), {}, "user")
        assert (await client.get(prefix + "/inbox")).json() == {"items": []}
        event = WatchEvent("2", "가상 변경", "가상 본문", url, "2026-12-01T02:00:00Z")
        store.record(page, store.checkpoint(page, "user"), {"mention": event}, "user")
        assert (await client.delete(prefix + "/pages/" + page)).is_success
        result = (await client.get(prefix + "/inbox")).json()
        assert (await client.get(prefix + "/inbox")).json() == result
        (item,) = result["items"]
        assert item["title"] == event.title and item["read"] is False
        path = prefix + "/inbox/" + item["id"]
        assert (await client.patch(path, json={"read": "true"})).status_code == 422
        assert (await client.patch(path, json={"archived": True})).is_success
        assert (await client.get(prefix + "/inbox", params={"archived": False})).json() == {
            "items": []
        }
        assert (await client.get(prefix + "/inbox")).json()["items"][0]["read"] is False
        assert (await client.post(prefix + "/inbox/mark-all-read")).is_success
        assert (await client.get(prefix + "/inbox")).json()["items"][0]["read"] is True
        (archived,) = (await client.get(prefix + "/inbox", params={"archived": True})).json()[
            "items"
        ]
        assert archived["read"] is True and archived["archived"] is True
        assert (await client.get("/v1/today")).status_code == 404
