"""HTTP 인증과 응답 변환을 담당한다."""

import asyncio
import hashlib
import hmac
import time
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager, nullcontext

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from mcp.server.fastmcp import FastMCP
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from src.application.calendar import CalendarService
from src.application.day_ports import DayUseCases
from src.application.errors import SnapshotError
from src.application.mcp_access import McpAccessStore, McpSettingsClient, is_mcp_read_route
from src.application.notifications import NotificationStore
from src.application.notion_credentials import NotionCredentialsClient
from src.application.preferences import PreferencesStore
from src.application.settings.runtime_settings_service import RuntimeSettingsClient
from src.application.settings.work_rules_settings import WorkRulesClient
from src.application.slack_notifications import SlackNotificationDelivery
from src.application.slack_settings import SlackSettingsClient
from src.application.work_records import WorkRecordsService
from src.presentation.http.calendar_http import create_calendar_router
from src.presentation.http.day_http import create_day_router
from src.presentation.http.mcp_settings_http import create_mcp_settings_router
from src.presentation.http.notification_http import create_notification_router
from src.presentation.http.notion_credentials_http import create_notion_credentials_router
from src.presentation.http.preferences_http import create_preferences_router
from src.presentation.http.runtime_settings_http import create_runtime_settings_router
from src.presentation.http.slack_settings_http import create_slack_settings_router
from src.presentation.http.work_records_http import create_work_records_router
from src.presentation.http.work_rules_http import create_work_rules_router


def create_app(
    token: str,
    query_status: Callable[[], dict[str, object]],
    *,
    day_service: DayUseCases | None = None,
    notification_store: NotificationStore | None = None,
    slack_notification_delivery: SlackNotificationDelivery | None = None,
    preferences_store: PreferencesStore | None = None,
    notification_channels: tuple[str, ...] = ("macos",),
    runtime_settings_service: RuntimeSettingsClient | None = None,
    notion_credentials_service: NotionCredentialsClient | None = None,
    mcp_service: McpSettingsClient | None = None,
    mcp_access: McpAccessStore | None = None,
    mcp_server: FastMCP | None = None,
    mcp_query_client: AbstractAsyncContextManager[object] | None = None,
    on_mcp_ready: Callable[[bool], None] | None = None,
    restore_committed: Callable[[], bool] | None = None,
    work_records_service: WorkRecordsService | None = None,
    work_rules_service: WorkRulesClient | None = None,
    calendar_service: CalendarService | None = None,
    slack_settings_service: SlackSettingsClient | None = None,
) -> FastAPI:
    """설정과 어댑터를 만들지 않고 주입받은 상태 조회만 노출한다."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """MCP 수명을 같은 앱의 시작·종료에 묶는다."""
        if mcp_server is None:
            yield
            return
        # 도구 세션을 먼저 종료한 뒤 그 세션들이 사용한 루프백 연결을 닫는다.
        async with AsyncExitStack() as stack:
            await stack.enter_async_context(mcp_query_client or nullcontext())
            await stack.enter_async_context(mcp_server.session_manager.run())
            if on_mcp_ready is not None:
                on_mcp_ready(True)
            try:
                yield
            finally:
                if on_mcp_ready is not None:
                    on_mcp_ready(False)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    expected = hashlib.sha256(token.encode()).digest()

    @app.middleware("http")
    async def authenticate(request: Request, call_next: RequestResponseEndpoint) -> Response:
        """모든 경로의 인증과 개인 응답의 캐시 금지를 적용한다."""
        header = request.headers.get("Authorization", "")
        raw = header.removeprefix("Bearer ")
        candidate = hashlib.sha256(raw.encode()).digest()
        internal = header.startswith("Bearer ") and hmac.compare_digest(expected, candidate)
        mcp_path = request.url.path == "/mcp" or request.url.path.startswith("/mcp/")
        response: Response
        if not header.startswith("Bearer ") or len(header) > 4096:
            response = JSONResponse({"detail": "Unauthorized"}, status_code=401)
        elif (
            restore_committed is not None
            and not restore_committed()
            and not (internal and request.method == "GET" and request.url.path == "/v1/status")
        ):
            # 복원 확정 전에는 내부 준비 검사만 허용한다. MCP 인증도 최근 사용을 기록한다.
            response = JSONResponse({"detail": "데이터 복원 중입니다."}, status_code=503)
        elif internal and not mcp_path:
            response = await call_next(request)
        elif internal:
            response = JSONResponse({"detail": "MCP access token required"}, status_code=403)
        else:
            try:
                allowed = mcp_access is not None and await asyncio.to_thread(
                    mcp_access.authorize, candidate.hex(), time.time()
                )
            except SnapshotError:
                response = JSONResponse({"detail": "Authentication unavailable"}, status_code=503)
            else:
                if not allowed:
                    response = JSONResponse({"detail": "Unauthorized"}, status_code=401)
                elif mcp_path or is_mcp_read_route(request.method, request.url.path):
                    request.scope["maeng.mcp_read_only"] = True
                    response = await call_next(request)
                else:
                    response = JSONResponse({"detail": "Read-only token"}, status_code=403)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/v1/status")
    async def status() -> dict[str, object]:
        """현재 앱의 연결 상태를 조회한다."""
        return query_status()

    app.include_router(create_day_router(day_service))
    app.include_router(create_work_records_router(work_records_service))
    app.include_router(create_work_rules_router(work_rules_service))
    app.include_router(create_calendar_router(calendar_service))
    app.include_router(create_slack_settings_router(slack_settings_service))
    app.include_router(create_notification_router(notification_store, slack_notification_delivery))
    app.include_router(create_preferences_router(preferences_store, notification_channels))
    app.include_router(create_runtime_settings_router(runtime_settings_service))
    app.include_router(create_notion_credentials_router(notion_credentials_service))
    app.include_router(create_mcp_settings_router(mcp_service))
    if mcp_server is not None:
        app.mount("/mcp", mcp_server.streamable_http_app())
    return app
