"""Notion 감시 페이지의 등록 주소와 이전 설정의 일회성 가져오기를 관리한다."""

import json
import re
import sqlite3
from urllib.parse import urlsplit
from uuid import uuid4

from src.application.notion_links import notion_link
from src.application.settings.work_settings import source_documents


def watch_page_link(url: object) -> tuple[str, str] | None:
    """검증된 Notion 주소의 마지막 경로에서 페이지 ID만 추출한다."""
    if not isinstance(url, str):
        return None
    supplied = url.strip()
    canonical = notion_link(supplied)
    path = urlsplit(canonical).path if canonical else ""
    match = re.fullmatch(
        r"/p/(?:[^/]*[^/a-fA-F0-9])?([a-fA-F0-9]{32}|[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12})",
        path,
    )
    return (match[1].replace("-", "").lower(), supplied) if match else None


def register_watch_page(connection: sqlite3.Connection, page_id: str, url: str) -> None:
    """기존 등록의 순서와 관측 세대를 보존하며 새 페이지에만 기준을 만든다."""
    generation = uuid4().hex
    connection.execute(
        """INSERT INTO notion_watch_pages(id,url,registration,checkpoint)
        VALUES(?,?,?,?) ON CONFLICT(id) DO NOTHING""",
        (page_id, url, generation, generation),
    )


def migrate_watch_links(connection: sqlite3.Connection) -> None:
    """기존 화면에 저장된 페이지 주소만 순서대로 감시 목록에 이전한다."""
    work = connection.execute("SELECT payload FROM work_settings WHERE id=1").fetchone()
    if work is not None:
        # 공통 문서에서 사용자가 지운 주소는 이전 형식의 값으로 되살리지 않는다.
        document: object = json.loads(work[0])
        if not isinstance(document, dict):
            raise ValueError("저장된 업무 설정을 확인하세요.")
        urls = [source.get("pageUrl") for source in source_documents(document)]
    else:
        legacy = connection.execute(
            "SELECT payload FROM notion_page_link_preferences WHERE id=1"
        ).fetchone()
        if legacy is None:
            return
        links: object = json.loads(legacy[0])
        if not isinstance(links, dict):
            raise ValueError("저장된 페이지 링크 설정을 확인하세요.")
        urls = list(links.values())
    for url in urls:
        if (link := watch_page_link(url)) is not None:
            register_watch_page(connection, *link)
