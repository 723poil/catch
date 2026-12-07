"""설정과 구체 구현을 연결하는 조립부다."""

from collections.abc import Callable

from fastapi import FastAPI

from src.application.mcp_access import McpSettingsService
from src.application.settings.runtime_settings_service import RuntimeSettingsService
from src.application.settings.work_rules_settings import WorkRulesService
from src.application.settings.work_settings import Settings
from src.bootstrap.composition.calendar_wiring import build_calendar_service
from src.bootstrap.composition.day_wiring import build_day_services
from src.bootstrap.composition.mcp_wiring import build_mcp
from src.bootstrap.composition.notification_wiring import build_notifications
from src.bootstrap.environment import AppEnvironment, McpEnvironment
from src.bootstrap.notification_channels import CHANNELS
from src.bootstrap.notion_credentials import build_notion_credentials
from src.bootstrap.slack_settings import build_slack_delivery, build_slack_settings
from src.domain.daily_work import DEFAULT_WORK_RULES
from src.domain.runtime_settings import GeneralSettings, NotionSettings, RuntimeSettings
from src.infrastructure.sqlite.connection import Database
from src.infrastructure.sqlite.mcp_access import SQLiteMcpAccess
from src.infrastructure.sqlite.preferences import SQLitePreferences
from src.infrastructure.sqlite.runtime_settings import SQLiteRuntimeSettings
from src.presentation.http.server import create_app


def build_api(
    environment: AppEnvironment,
    settings: Settings | None = None,
    *,
    notion_legacy_token: str | None = None,
    work_rules_service: WorkRulesService | None = None,
    pages_changed: Callable[[], None] | None = None,
    restore_committed: Callable[[], bool] | None = None,
) -> FastAPI:
    """비밀값은 인증에만 전달하고 업무 조회에는 설정 여부만 주입한다."""

    def query_status() -> dict[str, object]:
        """연결 상태만 반환하고 개인 정보와 비밀값은 공개하지 않는다."""
        return {
            "phase": "notion_watch",
            "configuration": {
                "database": environment.database is not None,
                "notion": environment.notion_token is not None,
            },
        }

    access = SQLiteMcpAccess(Database(environment.database)) if environment.database else None
    mcp_service = (
        McpSettingsService(access, f"http://127.0.0.1:{environment.port}/mcp/") if access else None
    )
    mcp_server, mcp_query_client = (
        build_mcp(McpEnvironment(f"http://127.0.0.1:{environment.port}", environment.token))
        if access
        else (None, None)
    )

    def set_mcp_ready(ready: bool) -> None:
        """실제 SDK 시작·종료를 관리 화면의 준비 상태에 반영한다."""
        if mcp_service is not None:
            mcp_service.ready = ready

    legacy = settings.work_rules if settings else None
    day_service, work_records_service = build_day_services(
        environment,
        work_rules_service.current_rules
        if work_rules_service
        else lambda: legacy or DEFAULT_WORK_RULES,
    )
    runtime_settings = (
        RuntimeSettingsService(
            SQLiteRuntimeSettings(Database(environment.database)),
            RuntimeSettings(
                general=GeneralSettings(
                    "assignment"
                    if environment.relevance_policy == "assignment"
                    else "participation",
                    environment.snapshot_max_age_seconds,
                ),
                notion=NotionSettings(environment.notion_user_id),
            ),
        )
        if environment.database
        else None
    )
    credentials = build_notion_credentials(
        environment.notion_token,
        (),
        legacy_token=notion_legacy_token,
        # 개인 토큰을 저장하면 토큰 주인을 비어 있는 본인 ID로 채운다.
        owner_found=runtime_settings.fill_notion_user if runtime_settings else None,
    )
    notifications = build_notifications(environment)
    app = create_app(
        environment.token,
        query_status,
        mcp_service=mcp_service,
        mcp_access=access,
        mcp_server=mcp_server,
        mcp_query_client=mcp_query_client,
        on_mcp_ready=set_mcp_ready,
        restore_committed=restore_committed,
        day_service=day_service,
        calendar_service=build_calendar_service(environment),
        slack_settings_service=build_slack_settings(environment),
        work_rules_service=work_rules_service,
        work_records_service=work_records_service,
        notification_store=notifications,
        slack_notification_delivery=build_slack_delivery(environment, notifications),
        notification_channels=tuple(channel.key for channel in CHANNELS),
        notion_credentials_service=credentials,
        runtime_settings_service=runtime_settings,
        preferences_store=SQLitePreferences(
            Database(environment.database),
            tuple(channel.key for channel in CHANNELS),
        )
        if environment.database
        else None,
    )
    if environment.database:
        from src.infrastructure.sqlite.notion_watch import SQLiteWatchStore
        from src.infrastructure.sqlite.todos import SQLiteTodos
        from src.presentation.http.notion_watch_http import create_watch_router
        from src.presentation.http.todo_http import create_todo_router

        app.include_router(create_todo_router(SQLiteTodos(Database(environment.database))))
        app.include_router(
            create_watch_router(
                SQLiteWatchStore(Database(environment.database)),
                pages_changed,
                environment.watch_interval,
            )
        )
    return app
