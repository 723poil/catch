"""예약과 스냅샷이 같은 SQLite 실행권을 사용하는지 검증한다."""

from src.infrastructure.sqlite.connection import Database
from tests.fixtures.legacy.normalization import normalize_page
from tests.fixtures.legacy.snapshots import SQLiteSnapshots
from tests.fixtures.notion import OBSERVED, SOURCE, page


async def test_migration_preserves_existing_snapshots(db: Database) -> None:
    """기존 버전 DB를 명시적으로 올려도 정상 자료는 그대로 남는다."""
    from src.infrastructure.sqlite.schema import SCHEMA_VERSION, migrate

    manual = SQLiteSnapshots(db)
    run = await manual.begin_run(SOURCE, OBSERVED)
    await manual.complete_run(run, [normalize_page(page(), SOURCE, OBSERVED)], OBSERVED)
    query = "SELECT item_id,payload,semantic_hash,mapping_hash,availability FROM item_snapshots"
    published = await db.fetch(query)
    assert len(published) == 1 and published[0]["item_id"] == "fake-page"
    with db.transaction() as connection:
        connection.execute("DROP TABLE sync_schedules")
        connection.execute("DELETE FROM schema_versions WHERE version=2")
    await migrate(db)
    assert await db.fetch(query) == published
    assert await db.fetch("SELECT source_id FROM sync_schedules") == []
    assert await db.fetch("SELECT version FROM schema_versions ORDER BY version") == [
        {"version": version} for version in range(1, SCHEMA_VERSION + 1)
    ]
