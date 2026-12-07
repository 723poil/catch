"""인증된 로컬 클라이언트의 페이지 설정과 알림함 요청을 처리한다."""

import asyncio
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, Request

from src.application.errors import SnapshotError
from src.application.notion_watch import WatchInbox
from src.presentation.http.request_body import read_limited_body


@contextmanager
def _storage_errors() -> Iterator[None]:
    """저장 오류는 잘못된 입력과 구분하고 내부 정보는 노출하지 않는다."""
    try:
        yield
    except SnapshotError:
        raise HTTPException(503, detail="알림 저장소를 확인하세요.") from None


async def _fields(request: Request) -> dict[str, object]:
    """작은 JSON 객체만 허용하고 원문이 오류에 포함되지 않도록 한다."""
    raw = await read_limited_body(request, max_bytes=8192, too_large="입력 크기를 줄여 주세요.")
    try:
        value: object = json.loads(raw)
    except (ValueError, UnicodeError):
        raise HTTPException(422, detail="입력을 확인하세요.") from None
    if not isinstance(value, dict):
        raise HTTPException(422, detail="입력을 확인하세요.")
    return value


def create_watch_router(
    store: WatchInbox, pages_changed: Callable[[], None] | None = None, default_interval: int = 900
) -> APIRouter:
    """조회와 명시적 변경을 구분해 페이지 확인을 요청 경로와 분리한다."""
    router = APIRouter(prefix="/v1/notion-watch")

    @router.get("/pages")
    def pages() -> dict[str, object]:
        """등록된 페이지의 주소만 반환한다."""
        with _storage_errors():
            return {"pages": [{"id": key, "url": url} for key, url in store.pages().items()]}

    @router.post("/pages")
    async def add(request: Request) -> dict[str, bool]:
        """명시적으로 입력한 Notion 주소를 등록한다."""
        fields = await _fields(request)
        url = fields.get("url")
        if set(fields) != {"url"} or not isinstance(url, str):
            raise HTTPException(422, detail="페이지 주소를 확인하세요.")
        try:
            with _storage_errors():
                await asyncio.to_thread(store.add, url)
        except ValueError:
            raise HTTPException(422, detail="페이지 주소를 확인하세요.") from None
        if pages_changed is not None:
            pages_changed()
        return {"saved": True}

    @router.delete("/pages/{page_id}")
    def remove(page_id: str) -> dict[str, bool]:
        """감시 페이지 하나를 해제한다."""
        try:
            with _storage_errors():
                store.remove(page_id)
        except KeyError:
            raise HTTPException(404, detail="등록된 페이지를 찾을 수 없습니다.") from None
        return {"removed": True}

    @router.put("/interval")
    async def change_interval(request: Request) -> dict[str, bool]:
        """등록된 페이지의 다음 수집부터 새 주기를 적용한다."""
        fields = await _fields(request)
        seconds = fields.get("seconds")
        if set(fields) != {"seconds"} or type(seconds) is not int or not 60 <= seconds <= 86400:
            raise HTTPException(422, detail="수집 주기를 확인하세요.")
        try:
            with _storage_errors():
                await asyncio.to_thread(store.set_interval, seconds)
        except KeyError:
            raise HTTPException(409, detail="등록된 알림 페이지가 없습니다.") from None
        if pages_changed is not None:
            pages_changed()
        return {"saved": True}

    @router.get("/inbox")
    def inbox(archived: bool | None = None, before: str | None = None) -> dict[str, object]:
        """알림 조회만으로 읽음 상태나 원천이 변경되지 않게 한다."""
        try:
            with _storage_errors():
                items, cursor = store.inbox_page(archived, before)
                interval = store.interval(default_interval)
        except ValueError:
            raise HTTPException(422, detail="알림 조회 위치를 확인하세요.") from None
        return {"items": items, "intervalSeconds": interval, **({"next": cursor} if cursor else {})}

    @router.post("/inbox/mark-all-read")
    def mark_all_read() -> dict[str, bool]:
        """아직 읽지 않은 받은 알림을 한 번에 정리한다."""
        with _storage_errors():
            store.mark_all_read()
        return {"saved": True}

    @router.patch("/inbox/{identifier}")
    async def update(identifier: str, request: Request) -> dict[str, bool]:
        """제공한 상태만 수정해 다른 상태가 초기화되지 않게 한다."""
        fields = await _fields(request)
        if not fields or set(fields) - {"read", "archived"}:
            raise HTTPException(422, detail="변경할 알림 상태를 확인하세요.")
        read, archived = fields.get("read"), fields.get("archived")
        if ("read" in fields and not isinstance(read, bool)) or (
            "archived" in fields and not isinstance(archived, bool)
        ):
            raise HTTPException(422, detail="알림 상태를 확인하세요.")
        try:
            with _storage_errors():
                await asyncio.to_thread(
                    store.update,
                    identifier,
                    read if isinstance(read, bool) else None,
                    archived if isinstance(archived, bool) else None,
                )
        except KeyError:
            raise HTTPException(404, detail="알림을 찾을 수 없습니다.") from None
        return {"saved": True}

    return router
