"""실제 구버전 스키마의 페이지 링크 이전과 백업 복원을 확인한다."""

import json
from pathlib import Path
from uuid import UUID

import pytest

from src.application.settings.work_settings import empty_work_settings
from src.infrastructure.sqlite.connection import Database
from src.infrastructure.sqlite.notion_watch import SQLiteWatchStore
from src.infrastructure.sqlite.portable_backup import (
    build_portable_database,
    prepare_portable_restore,
    validate_portable_database,
)
from src.infrastructure.sqlite.schema import SCHEMA_VERSION, migrate
from src.infrastructure.sqlite.schema_versions import PORTABLE_SCHEMAS


def prior_database(path: Path, version: int) -> Database:
    """출시한 기준 DDL과 이력으로 해당 버전을 직접 만든다."""
    database = Database(str(path))
    database.prepare()
    with database.transaction() as connection:
        for statement in PORTABLE_SCHEMAS[version]:
            connection.execute(statement)
        connection.executemany(
            "INSERT INTO schema_versions VALUES(?)", ((i,) for i in range(1, version + 1))
        )
    return database


@pytest.mark.parametrize("portable", [False, True])
@pytest.mark.parametrize("version", [17, 19, 20])
async def test_saved_source_links_migrate_once(
    tmp_path: Path, version: int, portable: bool
) -> None:
    """원본 경로의 ID로 중복을 합치고 등록 순서·수동 등록·삭제 결정을 보존한다."""
    database = prior_database(tmp_path / "old.db", version)
    first, second, manual, view = (UUID(int=i) for i in range(1, 5))
    first_url = f"https://app.notion.com/p/qa-{first.hex}?v={view.hex}#section"
    second_url = f"https://www.notion.so/title-{second}?v={view.hex}"
    fallback = f"https://app.notion.com/p/{view.hex}"
    payload = empty_work_settings()
    urls = [
        first_url,
        second_url,
        f"https://app.notion.com/p/{first}",
        None,
        "https://www.notion.so/?v=" + view.hex,
    ]
    payload["sources"] = [
        {
            "kind": "task",
            "dataSourceId": f"fixture-{i}",
            "flexible": True,
            "properties": {"title": "t"},
            **({"pageUrl": url} if url else {}),
        }
        for i, url in enumerate(urls)
    ]
    with database.transaction() as c:
        c.execute("INSERT INTO work_settings VALUES(1,1,?)", (json.dumps(payload),))
        c.execute(
            "INSERT INTO notion_page_link_preferences VALUES(1,1,?)",
            (json.dumps({"old": fallback}),),
        )
    store = SQLiteWatchStore(database)
    manual_url = f"https://app.notion.com/p/{manual.hex}"
    expected = {first.hex: first_url, second.hex: second_url}
    if version == 20:
        store.add(manual_url)
        store.add(second_url)
        checkpoint = store.checkpoint(second.hex, "fixture-user")
        expected = {manual.hex: manual_url, second.hex: second_url, first.hex: first_url}
    if portable:
        assert validate_portable_database(database.path) == version
        prepare_portable_restore(database.path)
    else:
        await migrate(database)
    assert list(store.pages().items()) == list(expected.items())
    if version == 20:
        assert store.checkpoint(second.hex, "fixture-user") == checkpoint
    store.remove(first.hex)
    await migrate(database)
    exported = tmp_path / "saved.db"
    build_portable_database(database.path, exported)
    assert validate_portable_database(exported) == SCHEMA_VERSION
    prepare_portable_restore(exported)
    assert SQLiteWatchStore(Database(str(exported))).pages() == store.pages()
    assert first.hex not in store.pages()


@pytest.mark.parametrize("empty_document", [False, True])
async def test_fallback_only_without_work_settings(tmp_path: Path, empty_document: bool) -> None:
    """공통 설정이 없을 때만 예전 링크 사전을 사용하며 빈 소스 목록을 존중한다."""
    database = prior_database(tmp_path / "legacy.db", 20)
    page = UUID(int=7)
    url = f"https://app.notion.com/p/{page.hex}"
    with database.transaction() as c:
        c.execute(
            "INSERT INTO notion_page_link_preferences VALUES(1,1,?)",
            (json.dumps({"fixture": url, "duplicate": url, "cleared": None}),),
        )
        if empty_document:
            c.execute(
                "INSERT INTO work_settings VALUES(1,1,?)", (json.dumps(empty_work_settings()),)
            )
    await migrate(database)
    assert SQLiteWatchStore(database).pages() == ({} if empty_document else {page.hex: url})
    fresh = Database(str(tmp_path / "fresh.db"))
    await migrate(fresh)
    assert SQLiteWatchStore(fresh).pages() == {}
