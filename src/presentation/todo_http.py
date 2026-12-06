"""인증된 개인 할 일 API의 요청 검증과 응답 변환이다."""

import asyncio
import json
from datetime import date, datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response

from src.application.errors import SnapshotError
from src.application.todos import Todo, TodoConflict, TodoList
from src.domain.work_dates import SEOUL
from src.presentation.request_body import read_limited_body


def create_todo_router(store: TodoList) -> APIRouter:
    """인증 미들웨어 아래에 항목 단위 읽기·쓰기 경로를 등록한다."""
    router = APIRouter(prefix="/v1/todos")

    @router.get("")
    def items(day: date | None = None) -> tuple[Todo, ...]:
        """읽기 전용 트랜잭션에서 현재 목록을 반환한다."""
        try:
            return store.items(day or datetime.now(SEOUL).date())
        except SnapshotError:
            raise HTTPException(503, "할 일을 읽지 못했습니다.") from None

    @router.put("/{key}", status_code=204)
    async def save(key: UUID, request: Request) -> Response:
        """엄격히 검증한 단일 행만 저장한다."""
        body = await read_limited_body(request, max_bytes=4096, too_large="할 일이 너무 깁니다.")
        try:
            raw: object = json.loads(body)
            if not isinstance(raw, dict) or set(raw) not in (
                {"title", "done", "revision"},
                {"title", "done", "revision", "day"},
            ):
                raise ValueError
            title, done, revision = raw["title"], raw["done"], raw["revision"]
            if (
                not isinstance(title, str)
                or not isinstance(done, bool)
                or type(revision) is not int
            ):
                raise ValueError
            raw_day = raw.get("day", datetime.now(SEOUL).date().isoformat())
            if not isinstance(raw_day, str):
                raise ValueError
            day = date.fromisoformat(raw_day)
            if raw_day != day.isoformat():
                raise ValueError
            await asyncio.to_thread(store.save, Todo(key, title.strip(), done, revision, day))
        except (ValueError, UnicodeError):
            raise HTTPException(422, "할 일 입력을 확인하세요.") from None
        except TodoConflict:
            raise HTTPException(409, "변경된 목록을 다시 확인하세요.") from None
        except SnapshotError:
            raise HTTPException(503, "할 일 저장을 확인하지 못했습니다.") from None
        return Response(status_code=204)

    @router.delete("/{key}", status_code=204)
    def remove(key: UUID, revision: int) -> Response:
        """클라이언트가 확인한 버전만 삭제한다."""
        try:
            store.remove(key, revision)
        except TodoConflict:
            raise HTTPException(409, "변경된 목록을 다시 확인하세요.") from None
        except SnapshotError:
            raise HTTPException(503, "할 일 삭제를 확인하지 못했습니다.") from None
        return Response(status_code=204)

    return router
