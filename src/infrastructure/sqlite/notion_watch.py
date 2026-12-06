"""지정 페이지의 변경 기준과 사용자의 알림함을 SQLite에 보존한다."""

import json
import re
import sqlite3
import time
from dataclasses import replace
from hashlib import sha256
from uuid import uuid4

from src.application.notion_links import notion_link
from src.application.notion_watch import WatchEvent
from src.infrastructure.sqlite.connection import Database
from src.infrastructure.sqlite.preference_document import read_preferences
from src.infrastructure.sqlite.watch_page_registry import register_watch_page, watch_page_link


def _digest(value: str) -> str:
    """관측 원문을 복제하지 않고 동일 여부만 비교한다."""
    return sha256(value.encode()).hexdigest()


def _assignment_body(event: WatchEvent, stored: str | None, current: dict[str, str]) -> str:
    """변경된 속성만 제한된 길이로 표시하고 이전 값이나 원문은 보관하지 않는다."""
    if stored is None:
        return event.body + "\n사람 속성에 내 계정이 지정되었습니다."
    previous: object = json.loads(stored)
    if not isinstance(previous, dict):
        raise ValueError("속성 기준값을 확인하세요.")
    changes = [
        prop.description[:160]
        for prop in event.properties
        if previous.get(_digest(prop.key)) != current[_digest(prop.key)]
    ]
    removed = len(previous.keys() - current.keys())
    if removed:
        changes.append(f"속성 {removed}개가 삭제되었습니다.")
    if not changes:
        return event.body + "\n페이지 내용이 업데이트되었습니다."
    details = changes[:5]
    if len(changes) > len(details):
        details.append(f"외 {len(changes) - len(details)}개 변경")
    return "\n".join((event.body, *details))


class SQLiteWatchStore:
    """등록 세대와 마지막 성공한 관측 회차를 함께 확인한다."""

    def __init__(self, database: Database) -> None:
        """공유 DB에 짧은 트랜잭션 단위로 접근한다."""
        self._database = database

    def interval(self, default: int) -> int | None:
        """등록 페이지가 있으면 저장 주기를, 첫 선택 전에는 환경 기본값을 읽는다."""
        with self._database.transaction(read_only=True) as connection:
            row = connection.execute(
                """SELECT COALESCE((SELECT interval_seconds FROM collection_preferences
                WHERE id=1), ?) WHERE EXISTS(SELECT 1 FROM notion_watch_pages)""",
                (default,),
            ).fetchone()
            return int(row[0]) if row is not None else None

    def set_interval(self, seconds: int) -> None:
        """마지막 페이지 해제와 경쟁해도 등록된 페이지가 있을 때만 주기를 저장한다."""
        with self._database.transaction() as connection:
            changed = connection.execute(
                """INSERT INTO collection_preferences(id,interval_seconds)
                SELECT 1,? WHERE EXISTS(SELECT 1 FROM notion_watch_pages)
                ON CONFLICT(id) DO UPDATE SET interval_seconds=excluded.interval_seconds""",
                (seconds,),
            ).rowcount
        if not changed:
            raise KeyError("등록된 알림 페이지가 없습니다.")

    def pages(self) -> dict[str, str]:
        """등록된 페이지를 등록 순서대로 조회한다."""
        with self._database.transaction(read_only=True) as connection:
            return dict(connection.execute("SELECT id,url FROM notion_watch_pages ORDER BY rowid"))

    def add(self, url: str) -> None:
        """검증된 Notion 페이지 링크의 경로에서만 등록 ID를 구한다."""
        link = watch_page_link(url)
        if link is None:
            raise ValueError("Notion 페이지 URL을 확인하세요.")
        with self._database.transaction() as connection:
            register_watch_page(connection, *link)

    def remove(self, page_id: str) -> None:
        """등록과 기준 해시만 삭제해 이미 수신한 알림은 보존한다."""
        with self._database.transaction() as connection:
            changed = connection.execute(
                "DELETE FROM notion_watch_pages WHERE id=?", (page_id,)
            ).rowcount
        if not changed:
            raise KeyError(page_id)

    def checkpoint(self, page_id: str, user_id: str) -> str | None:
        """외부 조회 전에 읽은 등록 세대와 관측 회차의 토큰을 반환한다."""
        user_hash = _digest(user_id.replace("-", "").lower())
        with self._database.transaction() as connection:
            # 본인 계정이 바뀌면 과거 계정의 조건과 실행권이 새 알림으로 이어지지 않는다.
            generation = uuid4().hex
            changed = connection.execute(
                """UPDATE notion_watch_pages SET user_hash=?,initialized=0,
                checkpoint=?,registration=? WHERE id=? AND user_hash IS NOT ?""",
                (user_hash, generation, generation, page_id, user_hash),
            ).rowcount
            if changed:
                connection.execute("DELETE FROM notion_watch_versions WHERE page_id=?", (page_id,))
            row = connection.execute(
                "SELECT checkpoint FROM notion_watch_pages WHERE id=?", (page_id,)
            ).fetchone()
            return str(row[0]) if row else None

    def record(
        self,
        page_id: str,
        checkpoint: str | None,
        observations: dict[str, WatchEvent],
        user_id: str,
        *,
        properties_only: bool = False,
    ) -> None:
        """동일 토큰의 완성된 관측만 기준과 알림함에 원자적으로 적용한다."""
        with self._database.transaction() as connection:
            page = connection.execute(
                "SELECT id,initialized,registration,user_hash FROM notion_watch_pages WHERE id=? AND checkpoint=? AND user_hash=?",
                (page_id, checkpoint, _digest(user_id.replace("-", "").lower())),
            ).fetchone()
            if page is None or (properties_only and not page["initialized"]):
                return
            previous = {
                row["item_hash"]: row
                for row in connection.execute(
                    "SELECT item_hash,version_hash,property_hashes FROM notion_watch_versions WHERE page_id=?",
                    (page_id,),
                )
            }
            before = connection.total_changes
            for key, event in observations.items():
                item_hash = _digest(key)
                _record_observation(
                    connection, page, key, item_hash, event, previous.pop(item_hash, None)
                )
            if properties_only:
                # 미확인 항목의 삭제는 전체 순회의 책임이다. 변경이 있을 때만
                # 이전에 시작한 전체 순회가 최신 속성을 덮지 못하게 세대를 바꾼다.
                if connection.total_changes != before:
                    connection.execute(
                        "UPDATE notion_watch_pages SET checkpoint=? WHERE id=?",
                        (uuid4().hex, page_id),
                    )
                return
            # 완전한 관측에서 사라진 연결은 다음 재등장 때 새 멘션으로 인식한다.
            connection.executemany(
                "DELETE FROM notion_watch_versions WHERE page_id=? AND item_hash=?",
                ((page_id, item) for item in previous),
            )
            connection.execute(
                "UPDATE notion_watch_pages SET checkpoint=?,initialized=1 WHERE id=?",
                (uuid4().hex, page_id),
            )

    def inbox_page(
        self, archived: bool | None, before: str | None, limit: int = 50
    ) -> tuple[list[dict[str, object]], str | None]:
        """마지막 행의 불투명 ID 뒤에서 한 페이지와 다음 조회 위치를 읽는다."""
        if not 1 <= limit <= 100:
            raise ValueError("알림 조회 개수는 1~100개여야 합니다.")
        if before is not None and re.fullmatch("[0-9a-f]{32}", before) is None:
            raise ValueError("알림 조회 위치를 확인하세요.")
        with self._database.transaction(read_only=True) as connection:
            boundary = ""
            scope = " WHERE archived=?" if archived is not None else " WHERE 1=1"
            values: tuple[object, ...] = (archived,) if archived is not None else ()
            if before is not None:
                # 커서 행을 옮겨 보관해도 같은 발생 시각·행 번호에서 이어 읽는다.
                anchor = connection.execute(
                    "SELECT occurred_at,rowid FROM notion_watch_inbox WHERE id=?", (before,)
                ).fetchone()
                if anchor is not None:
                    boundary = " AND (occurred_at,rowid)<(?,?)"
                    values += (anchor["occurred_at"], anchor["rowid"])
            if before is None or boundary:
                rows = connection.execute(
                    """SELECT id,title,body,url,occurred_at AS occurredAt,is_read AS read,archived
                    FROM notion_watch_inbox"""
                    + scope
                    + boundary
                    + " ORDER BY occurred_at DESC,rowid DESC LIMIT ?",
                    (*values, limit + 1),
                ).fetchall()
                items = [
                    {**dict(row), "read": bool(row["read"]), "archived": bool(row["archived"])}
                    for row in rows[:limit]
                ]
                return items, rows[limit - 1]["id"] if len(rows) > limit else None
        raise ValueError("알림 조회 위치를 확인하세요.")

    def mark_all_read(self) -> None:
        """기존 보관 상태를 유지하며 모든 알림을 읽음 처리한다."""
        with self._database.transaction() as connection:
            connection.execute("UPDATE notion_watch_inbox SET is_read=1 WHERE is_read=0")

    def update(self, identifier: str, read: bool | None, archived: bool | None) -> None:
        """지정한 상태만 바꾸고 다른 상태는 그대로 유지한다."""
        with self._database.transaction() as connection:
            changed = connection.execute(
                "UPDATE notion_watch_inbox SET is_read=COALESCE(?,is_read),archived=COALESCE(?,archived) WHERE id=?",
                (read, archived, identifier),
            ).rowcount
        if not changed:
            raise KeyError(identifier)


def _record_observation(
    connection: sqlite3.Connection,
    page: sqlite3.Row,
    key: str,
    item_hash: str,
    event: WatchEvent,
    old: sqlite3.Row | None,
) -> None:
    """항목 기준을 비교하고 이번 변경을 처음 발견한 등록에만 알림을 만든다."""
    properties = {_digest(prop.key): _digest(prop.version) for prop in event.properties}
    encoded = json.dumps(properties, sort_keys=True, separators=(",", ":"))
    # 편집 시간이 같아도 속성값이 달라진 경우 같은 변경으로 오인하지 않는다.
    version = _digest(json.dumps([event.version, encoded]))
    if old is not None and old["version_hash"] == version:
        return
    # 등록 직후의 전체 결과는 과거 변경을 발송하지 않고 기준으로만 삼는다.
    # 겹치는 등록 경로가 같은 항목의 같은 변경을 본 경우 한 알림을 참조한다.
    shared = connection.execute(
        """SELECT v.inbox_id FROM notion_watch_versions v
        JOIN notion_watch_pages p ON p.id=v.page_id WHERE v.page_id<>? AND p.user_hash=?
        AND v.item_hash=? AND v.version_hash=? AND v.inbox_id IS NOT NULL LIMIT 1""",
        (page["id"], page["user_hash"], item_hash, version),
    ).fetchone()
    inbox_id = shared[0] if shared else None
    if page["initialized"] and inbox_id is None:
        if key.startswith("assigned:"):
            old_properties = old["property_hashes"] if old is not None else None
            event = replace(event, body=_assignment_body(event, old_properties, properties))
        inbox_id = _insert_event(connection, page["id"], page["registration"], event)
    connection.execute(
        """INSERT INTO notion_watch_versions(page_id,item_hash,version_hash,inbox_id,property_hashes) VALUES(?,?,?,?,?)
        ON CONFLICT(page_id,item_hash) DO UPDATE SET version_hash=excluded.version_hash,inbox_id=excluded.inbox_id,property_hashes=excluded.property_hashes""",
        (page["id"], item_hash, version, inbox_id, encoded),
    )


def _insert_event(
    connection: sqlite3.Connection, page_id: str, registration: str, event: WatchEvent
) -> str:
    """알림함을 저장하고 사용자가 허용한 macOS 전달만 같은 트랜잭션에서 예약한다."""
    identifier = uuid4().hex
    url = notion_link(event.url)
    if url is None:
        raise ValueError("Notion 원본 주소를 확인하세요.")
    connection.execute(
        """INSERT INTO notion_watch_inbox(id,page_id,registration,title,body,url,occurred_at)
        VALUES(?,?,?,?,?,?,?)""",
        (identifier, page_id, registration, event.title, event.body, url, event.occurred_at),
    )
    preferences = read_preferences(connection, ("macos", "slack"))
    if not preferences.notifications_enabled or "macos" not in preferences.channels:
        return identifier
    now = time.time()
    # 개인 페이지 알림에는 카테고리나 Slack 채널을 상속하지 않는다.
    connection.execute(
        """INSERT INTO notification_jobs(id,logical_key,kind,title,body,notion_url,due_at,expires_at,state)
        VALUES(?,?,'source_change','','',NULL,?,?,'delivering')""",
        (identifier, identifier, now, now + 86400),
    )
    connection.execute(
        """INSERT INTO notification_deliveries(id,job_id,channel,kinds,state)
        VALUES(?,?,'macos','["notion_watch"]','pending')""",
        (uuid4().hex, identifier),
    )
    return identifier
