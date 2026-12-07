"""이전 목록 데이터를 담은 임시 SQLite와 MCP 통합 검사 자료다."""

import json
from dataclasses import replace
from pathlib import Path

from src.application.settings.work_settings import Settings
from src.domain.category_configuration import CategoryConfiguration
from src.domain.display_columns import DisplayColumn
from src.domain.main_list import ListFilter, MainListRules
from src.domain.models import SourceMapping
from src.domain.source_display import SourceCategory, SourceDisplay
from src.infrastructure.sqlite.connection import Database
from src.infrastructure.sqlite.schema import migrate

ADMIN = "fake-list-admin-" * 4
RAW_TEXT = "원형  공백\n" + "가" * 300


def settings() -> Settings:
    """담당자 연결 유무와 화면 숨김 조건이 서로 다른 가상 목록을 만든다."""
    category = SourceCategory(
        "list-category",
        "가상 목록",
        CategoryConfiguration(
            main_list=MainListRules(exclusions=(ListFilter("title", "contains", "가상"),))
        ),
    )
    column = DisplayColumn("note", "설명", "rich_text", "n")
    source = SourceMapping(
        "task",
        "list-scoped",
        {"title": "t", "status": "s", "assignees": "p", "dueDate": "d"},
        flexible=True,
        stored_columns=(
            column,
            DisplayColumn("amount", "수량", "number", "num"),
            DisplayColumn("checked", "확인", "checkbox", "chk"),
            DisplayColumn("tags", "선택", "multi_select", "multi"),
        ),
    )
    free = replace(
        source, source_id="list-free", properties={"title": "t", "status": "s", "dueDate": "d"}
    )
    hidden = replace(source, source_id="list-ungranted")
    sources = (source, free, hidden)
    return Settings(
        sources,
        display=tuple(
            SourceDisplay(s.source_id, "task", "tasks", category=category) for s in sources
        ),
    )


async def prepare(path: Path) -> tuple[Database, Settings]:
    """이전 소스의 원문이 현재 API에서 노출되지 않는지 검사할 DB를 준비한다."""
    database = Database(str(path))
    await migrate(database)
    configured = settings()

    seed_snapshots(database, configured.sources)
    return database, configured


def seed_snapshots(database: Database, sources: tuple[SourceMapping, ...]) -> None:
    """이전 버전에서 보존해야 할 가상 원문을 기존 테이블에 채운다."""
    # 구버전 스냅샷이 남은 DB를 만들어 현재 API와 백업에서의 보존 여부를 확인한다.
    with database.transaction() as connection:
        for source in sources:
            connection.execute(
                "INSERT INTO work_source_state(source_id,kind) VALUES(?,?)",
                (source.source_id, source.kind),
            )
            run = connection.execute(
                "INSERT INTO sync_runs(source_id,generation,mapping_hash,started_at,status) "
                "VALUES(?,1,'legacy','2026-01-01','succeeded')",
                (source.source_id,),
            )
            for index in range(3):
                connection.execute(
                    "INSERT INTO item_snapshots VALUES(?,?,?,'legacy','legacy',?,"
                    "'2026-01-01','present')",
                    (
                        source.source_id,
                        f"item-{index}",
                        json.dumps({"title": RAW_TEXT}),
                        run.lastrowid,
                    ),
                )


async def business_state(database: Database) -> dict[str, list[dict[str, object]]]:
    """인증 사용 시각을 제외한 수집·설정·근무·알림 저장 상태를 대조한다."""
    tables = (
        "item_snapshots",
        "work_source_state",
        "sync_runs",
        "sync_schedules",
        "work_settings",
        "runtime_settings",
        "app_preferences",
        "collection_preferences",
        "day_records",
        "day_record_revisions",
        "notification_jobs",
        "notification_deliveries",
        "task_changes",
        "source_alert_baselines",
        "source_alert_events",
    )
    return {
        table: await database.fetch(f"SELECT * FROM {table} ORDER BY rowid") for table in tables
    }
