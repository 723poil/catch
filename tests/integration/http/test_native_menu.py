"""macOS 네이티브 메뉴 객체와 실제 근무 저장 연결을 검증한다."""

import asyncio
import sys
import time
from datetime import UTC, datetime
from datetime import time as day_time
from pathlib import Path

import pytest


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS 전용 선택 UI")
def test_native_menu_renders_and_saves_attendance(tmp_path: Path) -> None:
    """기본 팝오버의 출근 시각 입력·즉시 계산·자동 저장이 서버 기록과 일치한다."""
    pytest.importorskip("AppKit")
    from unittest.mock import patch

    from AppKit import NSButton

    from src.application.day_records import DayService
    from src.application.desktop import DayUpdate, DayView
    from src.application.notion_watch_desktop import InboxPage
    from src.domain.daily_work import FlexibleDeparturePolicy, WorkRules
    from src.infrastructure.local_api_client.day_response import day_view
    from src.infrastructure.sqlite.connection import Database
    from src.infrastructure.sqlite.day_records import SQLiteDayStore
    from src.infrastructure.sqlite.preferences import SQLitePreferences
    from src.infrastructure.sqlite.schema import migrate
    from src.infrastructure.sqlite.todos import SQLiteTodos
    from src.presentation.macos.menubar import MenuBarApp
    from src.presentation.macos.settings.preferences_sidebar import SettingsPage
    from tests.fixtures.preferences import WatchFixture

    def now() -> datetime:
        """개인 정보 없는 날짜와 계산 시각을 고정한다."""
        return datetime(2026, 11, 16, 0, tzinfo=UTC)

    db = Database(str(tmp_path / "work.sqlite3"))
    asyncio.run(migrate(db))
    service = DayService(
        SQLiteDayStore(
            db,
            now=now,
            current_rules=lambda: WorkRules(
                480, 240, 120, day_time(12), day_time(13), day_time(0), day_time(23, 59)
            ),
        ),
        FlexibleDeparturePolicy(),
        now=now,
    )

    class Client:
        """UI의 네트워크만 대체하고 계산과 SQLite는 실제로 사용한다."""

        def fetch(self) -> DayView:
            """실제 저장된 근무 기록을 네이티브 표시 모델로 바꾼다."""
            return day_view(asyncio.run(service.read()))

        def save(self, update: DayUpdate) -> DayView:
            """서버 유스케이스가 확정한 결과만 반환한다."""
            return day_view(asyncio.run(service.update(update.payload())))

    from functools import partial

    from src.application.desktop import preview_departure

    opened: list[str] = []
    watch = WatchFixture()
    app = MenuBarApp(
        Client(),
        partial(preview_departure, policy=FlexibleDeparturePolicy()),
        preferences_client=SQLitePreferences(db),
        watch_client=watch,
        todos=SQLiteTodos(db),
        open_url=opened.append,
        today=lambda: now().date().isoformat(),
    )

    def settle() -> None:
        """실제 긴 타이머를 기다리지 않고 메인 루프의 결과 반영을 실행한다."""
        deadline = time.monotonic() + 3
        while (
            app._controller.busy
            or app._preferences_controller.busy
            or app._preferences_controller.dirty
            or app._controller.dirty
            or app.menu_panel.todos.controller.busy
            or app.menu_panel.panel_inbox.future is not None
            or (
                app._settings_window is not None
                and app._settings_window.watch_view is not None
                and app._settings_window.watch_view.future is not None
            )
        ) and time.monotonic() < deadline:
            app.tick()
            time.sleep(0.002)
        assert not app._controller.busy

    def assert_on_screen() -> None:
        """최초 열기와 설정에서 돌아온 패널 모두 사용 가능한 화면 안에 있어야 한다."""
        panel = app.menu_panel.window._window
        assert panel.isVisible() and panel.screen() is not None
        (x, y), (width, height) = panel.frame()
        (left, bottom), (sw, sh) = panel.screen().visibleFrame()
        assert x >= left and y >= bottom
        assert x + width <= left + sw and y + height <= bottom + sh

    try:
        settle()
        assert app._status_item.button().image().isTemplate()
        app.open_main()
        settle()
        window = app.menu_panel.panel_inbox
        assert_on_screen()
        assert app._settings_window is None
        assert window.root.window() == app.menu_panel.window._window
        assert (
            window.root.frame()[0][1] + window.root.frame()[1][1]
            <= app.menu_panel.inbox_header.frame()[0][1]
        )
        assert window.rows[0] == watch.row
        panel_height = app.menu_panel.root.frame()[1][1]
        # 두 탭은 같은 크기를 사용하며 전환으로 알림의 읽음 상태를 바꾸지 않는다.
        # 패널 좌표에서 날짜와 탭의 시작점, 수집 주기의 오른쪽 여백을 확인한다.
        (tab_left, _), _ = app.menu_panel.tabs.convertRect_toView_(
            app.menu_panel.tabs.bounds(), app.menu_panel.root
        )
        (interval_left, _), (interval_width, _) = app.menu_panel.interval.convertRect_toView_(
            app.menu_panel.interval.bounds(), app.menu_panel.root
        )
        assert tab_left == app.menu_panel.date_label.frame()[0][0]
        assert interval_left + interval_width == app.menu_panel.root.bounds()[1][0] - 32
        original_frame = app.menu_panel.root.frame()
        app.menu_panel.tabs.setSelectedSegment_(1)
        app.show_active_tab()
        settle()
        assert window.root.isHidden() and not app.menu_panel.todos.root.isHidden()
        assert app.menu_panel.todos.root.frame() == window.root.frame()
        assert app.menu_panel.root.frame() == original_frame
        assert app.menu_panel.interval.isHidden() and app.menu_panel.read_all_button.isHidden()
        app.menu_panel.tabs.setSelectedSegment_(0)
        app.show_active_tab()
        settle()
        assert not window.root.isHidden() and app.menu_panel.todos.root.isHidden()
        assert app.menu_panel.root.frame() == original_frame
        assert window.root.frame()[1][1] == 244
        for control in window.scroll.documentView().subviews():
            if isinstance(control, NSButton):
                assert "보관" not in (control.accessibilityLabel() or "")
        assert not app.menu_panel.read_all_button.isHidden()
        app.menu_panel.read_all_button.performClick_(None)
        settle()
        assert watch.row.read and app.menu_panel.read_all_button.isHidden()
        window.toggle_read(0)
        settle()
        assert not watch.row.read and not app.menu_panel.read_all_button.isHidden()
        from AppKit import NSProgressIndicator, NSProgressIndicatorStyleSpinning, NSTextField

        # 여러 속성의 문맥은 도움말을 열지 않고도 두 줄 이상으로 읽힌다.
        document = window.scroll.documentView()
        details = [
            field
            for field in document.subviews()
            if isinstance(field, NSTextField) and "상태가 바뀌었습니다." in field.stringValue()
        ]
        assert details and all(field.frame()[1][1] >= 26 for field in details)
        # 화면 끝에서 다음 커서의 결과가 기존 행 아래에 붙는다.
        window.tick(True)
        settle()
        assert window.rows == (watch.row, watch.older_row)
        window.load()
        settle()
        assert window.rows == (watch.row, watch.older_row)
        from dataclasses import replace

        def paged_inbox(archived: bool, before: str | None = None) -> InboxPage:
            """동일 시각의 합성 알림 175건을 커서로 나눠 반환한다."""
            start = int(before or 0)
            end = min(start + 50, 175)
            return InboxPage(
                tuple(replace(watch.row, id=str(n)) for n in range(start, end)),
                str(end) if end < 175 else None,
            )

        def loading_positions() -> list[float]:
            """문서 안 회전 표시기의 실제 세로 위치를 확인한다."""
            return [
                field.frame()[0][1]
                for field in window.scroll.documentView().subviews()
                if isinstance(field, NSProgressIndicator)
                and field.style() == NSProgressIndicatorStyleSpinning
                and field.isIndeterminate()
            ]

        with patch.object(watch, "inbox", side_effect=paged_inbox):
            window.load()
            settle()
            for last_id in ("149", "174"):
                window.scroll.documentView().scrollPoint_((0, 0))
                window.tick(True)
                assert 0 <= loading_positions()[0] < 10
                settle()
                assert not loading_positions()
                assert window.rows[-1].id == last_id and len(window.rows) <= 100
                assert len(window.scroll.documentView().subviews()) < 100
            for first_id in ("50", "0"):
                doc = window.scroll.documentView()
                doc.scrollPoint_((0, doc.frame()[1][1]))
                window.tick(True)
                assert 0 < doc.frame()[1][1] - loading_positions()[0] <= 28
                settle()
                assert not loading_positions()
                assert window.rows[0].id == first_id
        window.load()
        settle()
        window.open_row(0)
        settle()
        assert opened == [watch.url] and watch.row.read
        # 비어 있거나 스크롤이 필요한 경우에도 근무 입력과 알림함 높이는 일정하다.
        for rows in ((), (watch.row,) * 20):
            with patch.object(watch, "inbox", return_value=InboxPage(rows, None)):
                window.load()
                settle()
                assert window.rows == rows
                assert window.root.frame()[1][1] == 244
                assert app.menu_panel.root.frame()[1][1] == panel_height
                if rows:
                    assert window.scroll.documentView().frame()[1][1] > 244
        window.load()
        settle()
        app.open_settings(page=SettingsPage.WATCH)
        settings = app._settings_window
        assert settings is not None and settings.watch_view is not None
        assert not app.menu_panel.window.is_visible()
        # 근무 카드를 접어도 두 목록은 같은 공간을 쓰고 설정을 다시 열어 복구할 수 있다.
        settings._sidebar.select(SettingsPage.SCREEN)
        settings._screen_view.work_card_toggle.performClick_(None)
        settle()
        assert not SQLitePreferences(db).read().show_work_card
        settings.close()
        app.open_main()
        settle()
        assert app.menu_panel.body.isHidden()
        collapsed = app.menu_panel.root.frame()
        assert collapsed[1][0] == original_frame[1][0] and collapsed[1][1] < panel_height
        app.menu_panel.tabs.setSelectedSegment_(1)
        app.show_active_tab()
        settle()
        assert (
            app.menu_panel.root.frame() == collapsed
            and app.menu_panel.todos.root.frame() == window.root.frame()
        )
        app.menu_panel.tabs.setSelectedSegment_(0)
        app.show_active_tab()
        app.open_settings(page=SettingsPage.SCREEN)
        settings._screen_view.work_card_toggle.performClick_(None)
        settle()
        assert SQLitePreferences(db).read().show_work_card and not app.menu_panel.body.isHidden()
        assert app.menu_panel.root.frame() == original_frame
        settings._sidebar.select(SettingsPage.WATCH)
        pages = settings.watch_view
        settle()
        pages.input.setStringValue_(watch.url)
        pages.add()
        settle()
        assert len(pages.rows) == 1
        pages.move(0)
        settle()
        assert not pages.rows
        assert pages.status.stringValue() == "연결한 페이지가 없습니다."
        settings.close()
        app.open_settings()
        settle()
        assert app._settings_window is settings and settings._selected_page == SettingsPage.WATCH
        settings._sidebar.select(SettingsPage.NOTIFICATIONS)
        display = settings._notification_view.inbox_display
        assert not SQLitePreferences(db).read().notifications_enabled
        assert display.fields == ("title", "body", "time") and display.checks["body"].isEnabled()
        display.checks["body"].performClick_(None)
        display.checks["time"].performClick_(None)
        assert display.fields == ("title",)
        assert not display.checks["title"].isEnabled()
        assert display.preview["body"].isHidden() and display.preview["time"].isHidden()
        display.checks["time"].performClick_(None)
        display.up["time"].performClick_(None)
        assert display.fields == ("time", "title")
        assert display.preview["time"].frame()[0][1] > display.preview["title"].frame()[0][1]
        settle()
        saved = SQLitePreferences(db).read()
        assert saved.inbox_fields == ("time", "title") and not saved.notifications_enabled
        settings.controller.reload()
        settle()
        assert display.fields == saved.inbox_fields and display.preview["body"].isHidden()
        settings._sidebar.select(SettingsPage.SCREEN)
        assert pages.root.isHidden()
        window.next_refresh = 0
        app.tick()
        assert window.future is None
        settings.close()
        app.open_main()
        settle()
        assert not window.root.isHidden()
        assert settings._selected_page == SettingsPage.SCREEN
        assert_on_screen()
        assert not settings._window.isVisible()
        assert window.tab == "inbox" and window.rows[0] == watch.row
        assert app.menu_panel.arrival_text() == "09:00"
        assert asyncio.run(service.read())["revision"] == 0
        app.menu_panel.leave.selectItemAtIndex_(3)
        app.menu_panel.set_arrival(9, 1)
        app.mark_dirty()
        assert app.menu_panel.departure_label.stringValue() == "14:01"
        settle()
        assert app.menu_panel.departure_label.stringValue() == "14:01"
        assert app.menu_panel.arrival_text() == "09:01"
        assert app.menu_panel.leave.indexOfSelectedItem() == 3
        record = asyncio.run(service.read())
        assert record["revision"] == 1
        assert record["attendanceTime"] == "09:01"
        # 첫 저장 응답이 나중에 도착해도 사용자의 다음 선택을 되돌리면 안 된다.
        app.menu_panel.set_arrival(10, 0)
        app.menu_panel.leave.selectItemAtIndex_(0)
        app.mark_dirty()
        app._controller._last_edit -= 1
        app.tick()
        assert app._controller.busy
        app.menu_panel.set_arrival(8, 30)
        app.menu_panel.leave.selectItemAtIndex_(3)
        app.mark_dirty()
        assert app.menu_panel.departure_label.stringValue() == "12:30"
        settle()
        final = asyncio.run(service.read())
        assert final["attendanceTime"] == "08:30"
        assert final["leaveType"] == "pm_half"
        assert final["revision"] == 3
        assert app.menu_panel.arrival_text() == "08:30"
        assert app.menu_panel.departure_label.stringValue() == "12:30"
        # 자정 경계는 저장 전 미리보기와 저장 응답 뒤 모두 같은 이유를 보여 준다.
        app.menu_panel.set_arrival(16, 0)
        app.menu_panel.leave.selectItemAtIndex_(0)
        app.mark_dirty()
        assert app.menu_panel.departure_label.stringValue() == "11/17 00:00"
        assert app.menu_panel.departure_warning.stringValue() == "익일 확정 불가, 알림 없음"
        assert (
            app.menu_panel.departure_warning.fittingSize().width
            <= app.menu_panel.departure_warning.frame().size.width
        )
        settle()
        assert app.menu_panel.departure_warning.stringValue() == "익일 확정 불가, 알림 없음"
        assert asyncio.run(service.read())["calculationState"] == "overnight"
        app.menu_panel.set_arrival(15, 59)
        app.mark_dirty()
        assert app.menu_panel.departure_warning.stringValue() == ""
        settle()
        app._notification_status = lambda: "알림 연결 확인 필요"
        app.tick()
        assert app.menu_panel.work_message.stringValue() == "알림 연결 확인 필요"
    finally:
        app.close()
