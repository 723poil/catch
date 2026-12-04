"""실제 회사 연결 없이 설정 화면을 확인하기 위한 가상 업무 자료다."""

from dataclasses import replace
from datetime import datetime

from src.application.desktop import DayUpdate, DayView
from src.application.notion_watch_desktop import InboxPage, InboxRow, PageRow
from src.domain.daily_work import LeaveType
from src.domain.preferences import Preferences
from src.domain.work_dates import SEOUL
from src.infrastructure.sqlite.connection import Database
from src.infrastructure.sqlite.preferences import SQLitePreferences


def enable_notifications(database: Database, *kinds: str) -> None:
    """임시 DB에 시나리오에 필요한 알림과 전달 채널만 명시한다."""
    SQLitePreferences(database).save(
        Preferences(notifications_enabled=True, channels=("macos",), notification_types=kinds)
    )


class PreferencesDesktopFixture:
    """출근 입력을 메모리에만 반영한다."""

    def __init__(self) -> None:
        """개인 자료가 없는 근무 기록을 준비한다."""
        day = datetime.now(SEOUL).date().isoformat()
        self.snapshot = DayView(
            DayUpdate(day, 0, None, LeaveType.NONE, ""), None, "unrecorded", None, 0, False, ()
        )

    def fetch(self) -> DayView:
        """현재 가상 근무 기록을 반환한다."""
        return self.snapshot

    def save(self, update: DayUpdate) -> DayView:
        """가상 근무 버전만 올리고 운영 기록은 읽지 않는다."""
        self.snapshot = replace(self.snapshot, update=replace(update, revision=update.revision + 1))
        return self.snapshot


class WatchFixture:
    """가상 변경 알림과 감시 주소만 메모리에 보관한다."""

    def __init__(self) -> None:
        """사용자 식별 정보가 없는 합성 페이지를 준비한다."""
        self.url = "https://app.notion.com/p/" + "1" * 32
        self.row = InboxRow(
            "change",
            "나를 멘션함",
            "가상 페이지\n제목이 바뀌었습니다.\n상태가 바뀌었습니다.",
            self.url,
            "2026-11-16T09:00:00+09:00",
            False,
            False,
        )
        self.registered: tuple[PageRow, ...] = ()
        self.older_row = replace(self.row, id="older")

    def pages(self) -> tuple[PageRow, ...]:
        """가상 등록 목록을 읽는다."""
        return self.registered

    def inbox(self, archived: bool, before: str | None = None) -> InboxPage:
        """현재 보관 선택에 해당하는 알림을 반환한다."""
        if before == "older" and not archived:
            return InboxPage((self.older_row,), None)
        rows = (self.row,) if self.row.archived == archived else ()
        return InboxPage(rows, None if archived else "older")

    def add(self, url: str) -> None:
        """가상 페이지를 추가한다."""
        self.registered = (PageRow("page", url),)

    def remove(self, identifier: str) -> None:
        """지정한 가상 페이지를 해제한다."""
        self.registered = tuple(page for page in self.registered if page.id != identifier)

    def mark_all_read(self) -> None:
        """보관함을 제외한 받은 알림을 모두 읽음 처리한다."""
        if not self.row.archived:
            self.row = replace(self.row, read=True)
        self.older_row = replace(self.older_row, read=True)

    def update(
        self, identifier: str, *, read: bool | None = None, archived: bool | None = None
    ) -> None:
        """요청한 가상 행의 상태만 바꾼다."""
        assert identifier == self.row.id
        self.row = replace(
            self.row,
            read=self.row.read if read is None else read,
            archived=self.row.archived if archived is None else archived,
        )
