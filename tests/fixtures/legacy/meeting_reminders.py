"""정상 스냅샷과 회의 사전 알림을 원자적으로 연결한다."""

import sqlite3
from collections.abc import Iterator, Sequence
from datetime import datetime
from itertools import batched

from src.application.notion_links import notion_link
from src.domain.models import CalendarEvent, WorkItem
from src.domain.work_dates import canonical_identity, seoul_clock
from src.infrastructure.sqlite.notification_deliveries import logical_completed
from src.infrastructure.sqlite.notification_keys import meeting_scope, notification_key
from tests.fixtures.legacy.models import SyncRun
from tests.fixtures.legacy.reminder_policy import MeetingReminderPolicy


def meetings_with_jobs(
    connection: sqlite3.Connection,
    source_id: str,
    user: str,
    items: Sequence[WorkItem],
    origin: str | None = None,
) -> Iterator[tuple[CalendarEvent, str, list[sqlite3.Row]]]:
    """이번 수집에 포함된 본인 예약을 묶어서 조회하고 원래 회의 순서로 넘긴다."""
    meetings = (item for item in items if isinstance(item, CalendarEvent))
    for batch in batched(meetings, 128):
        keys = [
            notification_key(f"meeting:{origin or source_id}:{item.id}:{user}") for item in batch
        ]
        placeholders = ",".join("?" for _ in keys)
        # 묶음마다 전체 대기 큐를 순회하지 않도록 현재 회의 키의 인덱스로 찾는다.
        rows = connection.execute(
            f"""SELECT id,logical_key,state,body,notion_url,meeting_start_at,meeting_mapping_hash
                FROM notification_jobs INDEXED BY notification_logical_idx
                WHERE logical_key IN ({placeholders})
                AND meeting_source_id=? AND kind='meeting' AND state IN ('pending','delivering') ORDER BY logical_key,rowid""",
            (*keys, source_id),
        )
        grouped: dict[str, list[sqlite3.Row]] = {}
        for row in rows:
            grouped.setdefault(row["logical_key"], []).append(row)
        for item, logical in zip(batch, keys, strict=True):
            yield item, logical, grouped.get(logical, [])


def enqueue_meeting_reminders(
    connection: sqlite3.Connection,
    run: SyncRun,
    items: Sequence[WorkItem],
    user_id: str | None,
    completed_at: str,
    policy: MeetingReminderPolicy | None,
) -> None:
    """정상 수집에서만 예약을 정정하고 미확인 누락은 발송하지 않는다."""
    if run.kind != "meeting" or user_id is None or policy is None:
        return
    user = canonical_identity(user_id)
    scope = meeting_scope(run.source_id, user, run.mapping_hash)
    now = datetime.fromisoformat(completed_at)
    current: set[str] = set()
    for item, logical, jobs in meetings_with_jobs(
        connection, run.source_id, user, items, run.source.origin if run.source else None
    ):
        current.add(item.id)
        timing = policy.schedule(item, user, now)
        start = timing.start.timestamp() if timing is not None else None
        existing = None
        for job in jobs:
            if (
                start is None
                or job["meeting_start_at"] != start
                or job["meeting_mapping_hash"] != run.mapping_hash
            ):
                connection.execute(
                    "UPDATE notification_jobs SET state='obsolete' WHERE id=?", (job["id"],)
                )
            elif existing is None:
                existing = job
        if timing is None or (existing is not None and existing["state"] == "delivering"):
            continue
        body = f"{seoul_clock(timing.start)} · {item.title[:160]}"
        url = notion_link(item.url)
        if existing is not None and body == existing["body"] and url == existing["notion_url"]:
            continue
        # 새 예약이나 대기 중 본문을 확정하기 전에는 채널별 전달 완료 여부를 다시 검사한다.
        if logical_completed(connection, logical, scope):
            continue
        if existing is not None:
            connection.execute(
                "UPDATE notification_jobs SET body=?,notion_url=? WHERE id=?",
                (body, url, existing["id"]),
            )
            continue
        identifier = notification_key(f"{logical}:{run.id}")
        connection.execute(
            """INSERT INTO notification_jobs(id,logical_key,kind,title,body,notion_url,due_at,expires_at,state,
                source_key,meeting_source_id,meeting_item_id,meeting_mapping_hash,meeting_start_at)
            VALUES(?,?,'meeting','회의 시작 알림',?,?,?,?,'pending',?,?,?,?,?)""",
            (
                identifier,
                logical,
                body,
                url,
                timing.due.timestamp(),
                start,
                scope,
                run.source_id,
                item.id,
                run.mapping_hash,
                start,
            ),
        )
    # 누락은 삭제 확정이 아니다. 마지막 스냅샷은 보존하되 확인되지 않은 예약만 멈춘다.
    rows = connection.execute(
        """SELECT id,meeting_item_id FROM notification_jobs WHERE kind='meeting'
        AND source_key=? AND state IN ('pending','delivering')""",
        (scope,),
    )
    missing = [(row["id"],) for row in rows if row["meeting_item_id"] not in current]
    connection.executemany("UPDATE notification_jobs SET state='obsolete' WHERE id=?", missing)
