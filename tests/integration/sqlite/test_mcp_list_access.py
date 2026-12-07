"""목록 권한의 기기 경계·이전·복원과 폐기를 실제 SQLite에서 검증한다."""

from pathlib import Path

import pytest

from src.application.settings.work_settings import empty_work_settings
from src.infrastructure.sqlite.portable_backup import (
    build_portable_database,
    prepare_portable_restore,
    preserve_device_access,
    validate_portable_database,
)
from src.infrastructure.sqlite.schema import SCHEMA_VERSION, migrate
from src.infrastructure.sqlite.work_settings import SQLiteWorkSettings
from tests.fixtures.legacy.database import prior_database
from tests.fixtures.mcp_lists import prepare, seed_snapshots, settings


async def test_portable_backup_excludes_grants_and_restores_current_revocation(
    tmp_path: Path,
) -> None:
    """과거 업무 복원이 목록 접근 원문·허용 범위·폐기를 되살리지 않는다."""
    database, _ = await prepare(tmp_path / "device.sqlite3")
    SQLiteWorkSettings(database).initialize(empty_work_settings())
    # 이전 버전에서 남긴 기기 권한으로 백업 경계를 검증한다.
    with database.transaction() as connection:
        connection.execute(
            "INSERT INTO mcp_list_tokens(id,name,digest,created_at,grants) VALUES(?,?,?,0,'[]')",
            ("old-token", "fixture", "legacy-digest"),
        )
    portable = tmp_path / "portable.sqlite3"
    build_portable_database(database.path, portable)
    assert validate_portable_database(portable) == SCHEMA_VERSION
    from src.infrastructure.sqlite.connection import Database

    assert await Database(str(portable)).fetch("SELECT * FROM mcp_list_tokens") == []
    with database.transaction() as connection:
        connection.execute("UPDATE mcp_list_tokens SET revoked_at=1 WHERE id='old-token'")
    preserve_device_access(database.path, portable)
    current = await Database(str(portable)).fetch("SELECT revoked_at FROM mcp_list_tokens")
    assert current[0]["revoked_at"] is not None
    assert len(await Database(str(portable)).fetch("SELECT * FROM item_snapshots")) == 9


@pytest.mark.parametrize("old_version", [17, 18, 19])
async def test_old_backups_gain_empty_list_access_without_data_loss(
    tmp_path: Path, old_version: int
) -> None:
    """이전 스키마의 정상 업무를 보존하고 새 권한은 빈 상태로 준비한다."""
    database = prior_database(tmp_path / "old.sqlite3", old_version)
    seed_snapshots(database, settings().sources)
    SQLiteWorkSettings(database).initialize(empty_work_settings())

    assert validate_portable_database(database.path) == old_version
    prepare_portable_restore(database.path)
    assert validate_portable_database(database.path) == SCHEMA_VERSION
    assert await database.fetch("SELECT * FROM notion_watch_inbox") == []
    assert await database.fetch("SELECT * FROM notion_watch_pages") == []
    assert await database.fetch("SELECT * FROM mcp_list_tokens") == []
    assert len(await database.fetch("SELECT * FROM item_snapshots")) == 9
    await migrate(database)
