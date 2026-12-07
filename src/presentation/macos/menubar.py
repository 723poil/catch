"""근무 선택과 스크롤 일정을 한 화면에 모은 macOS 팝오버다."""

import math
import time
import webbrowser
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyRegular,
    NSBezelStyleRounded,
    NSBezierPath,
    NSColor,
    NSControlSizeRegular,
    NSDatePicker,
    NSDatePickerElementFlagHourMinute,
    NSDatePickerStyleTextField,
    NSFont,
    NSFontAttributeName,
    NSFontWeightMedium,
    NSFontWeightSemibold,
    NSForegroundColorAttributeName,
    NSImage,
    NSMenu,
    NSMenuItem,
    NSPopUpButton,
    NSRectFill,
    NSScreen,
    NSSegmentedControl,
    NSStatusBar,
    NSTextAlignmentRight,
    NSVariableStatusItemLength,
    NSView,
)
from Foundation import (
    NSDate,
    NSLocale,
    NSObject,
    NSString,
    NSTimer,
    NSTimeZone,
)

from src.application.ai_skills import SkillInstaller
from src.application.app_updates import AppUpdates
from src.application.data_backup import DataBackupActions
from src.application.desktop import DayUpdate, DayView, DesktopClient
from src.application.mcp_access import McpSettingsClient
from src.application.notification_identity import NotificationBranding
from src.application.notifications import NotificationChannel
from src.application.notion_credentials import NotionCredentialsClient
from src.application.notion_watch_desktop import InboxRow, WatchClient
from src.application.preferences import PreferencesClient
from src.application.settings.runtime_settings_service import (
    RestartOperation,
    RuntimeSettingsClient,
)
from src.application.settings.work_rules_settings import WorkRulesClient
from src.application.slack_settings import SlackSettingsClient
from src.application.todos import TodoList
from src.application.work_records import WorkRecordsClient
from src.application.workday import LEAVE_LABELS, SELECTABLE_LEAVES
from src.domain.daily_work import (
    OVERNIGHT_DEPARTURE_REASON,
    DepartureResult,
    LeaveType,
    WorkRules,
    parse_clock,
)
from src.domain.preferences import DepartureDisplay, Preferences
from src.domain.work_dates import SEOUL
from src.presentation.macos.design_system.cards import card, glass_container
from src.presentation.macos.design_system.controls import button, label, symbol
from src.presentation.macos.design_system.tokens import ENTRY_TITLE_X
from src.presentation.macos.desktop_controller import DesktopController
from src.presentation.macos.glass_panel import GlassPanel
from src.presentation.macos.settings.mcp_settings_controller import McpSettingsController
from src.presentation.macos.settings.notification_identity_controller import (
    NotificationIdentityController,
)
from src.presentation.macos.settings.notion_credentials_controller import (
    NotionCredentialsController,
)
from src.presentation.macos.settings.preferences_controller import PreferencesController
from src.presentation.macos.settings.preferences_sidebar import SettingsPage
from src.presentation.macos.settings.preferences_window import PreferencesWindow
from src.presentation.macos.settings.runtime_settings_controller import (
    RuntimeSettingsController,
    SettingsEditor,
)
from src.presentation.macos.settings.slack_settings_controller import SlackSettingsController
from src.presentation.macos.settings.watch_settings_view import WatchSettingsView
from src.presentation.macos.settings.work_rules_form import WorkRulesEditor
from src.presentation.macos.todo_panel import TodoPanel
from src.presentation.macos.update_button import UpdateChecks
from src.presentation.macos.utils.layout import frame, place_label
from src.presentation.macos.work_records_controller import WorkRecordsController
from src.presentation.macos.work_records_window import WorkRecordsWindow

type Preview = Callable[[DayUpdate, WorkRules | None], DepartureResult]
POPOVER_WIDTH = 480
PANEL_CHROME_HEIGHT = 212.0
INBOX_HEIGHT = 244.0
INBOX_FOOTER_HEIGHT = 42.0
INTERVAL_MINUTES = (1, 5, 10, 15, 30, 60)


def local_day() -> str:
    """화면의 날짜 전환은 서울 날짜로 확인한다."""
    return datetime.now(SEOUL).date().isoformat()


def remaining_label(departure: datetime, now: datetime) -> str | None:
    """퇴근까지 남은 시간을 ‘2시간 13분’ 꼴로 만든다. 이미 지났으면 None이다."""
    # 30초 남아도 0분이 되지 않도록 분 단위는 올림한다.
    minutes = math.ceil((departure - now).total_seconds() / 60)
    if minutes <= 0:
        return None
    hours, rest = divmod(minutes, 60)
    if not hours:
        return f"{rest}분"
    return f"{hours}시간 {rest}분" if rest else f"{hours}시간"


def clock_label(value: datetime | None) -> str:
    """표시 시점은 서울 시간으로 통일한다."""
    return value.astimezone(SEOUL).strftime("%H:%M") if value else "—"


class MenuPanelTabs(NSSegmentedControl):
    """기본 탭 선택과 키보드 동작을 유지하며 하나의 외곽선 안에 두 탭을 그린다."""

    def drawRect_(self, dirty: tuple[tuple[float, float], tuple[float, float]]) -> None:
        """선택 면은 중앙에서 직선으로 만나고 양 끝만 공통 모양으로 자른다."""
        (_, _), (width, height) = self.bounds()
        segment = width / 2
        outer = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            frame(0, 1, width, height - 2), 5, 5
        )
        outer.addClip()
        NSColor.labelColor().colorWithAlphaComponent_(0.09).setFill()
        outer.fill()
        selected = self.selectedSegment()
        NSColor.controlAccentColor().setFill()
        NSRectFill(frame(selected * segment, 1, segment, height - 2))
        for index in range(2):
            title = NSString.stringWithString_(self.labelForSegment_(index))
            attributes: dict[str, object] = {
                NSFontAttributeName: NSFont.systemFontOfSize_weight_(13, NSFontWeightSemibold),
                NSForegroundColorAttributeName: (
                    NSColor.selectedMenuItemTextColor()
                    if index == selected
                    else NSColor.labelColor()
                ),
            }
            w, h = title.sizeWithAttributes_(attributes)
            title.drawAtPoint_withAttributes_(
                (index * segment + (segment - w) / 2, (height - h) / 2), attributes
            )


class Callbacks(NSObject):
    """Cocoa 선택자와 Python 화면 로직을 연결한다."""

    owner: "MenuBarApp"

    def toggle_(self, sender: object) -> None:
        """팝오버를 열거나 닫는다."""
        self.owner.toggle()

    def applicationShouldHandleReopen_hasVisibleWindows_(self, app: object, visible: bool) -> bool:
        """Finder가 실행 중인 메뉴바로 직접 보낸 재열기를 처리한다."""
        self.owner.open_main()
        return False

    def panelTab_(self, sender: object) -> None:
        """선택한 탭의 목록으로 전환한다."""
        self.owner.show_active_tab()

    def readAll_(self, sender: object) -> None:
        """알림함의 읽지 않은 항목을 모두 읽음 처리한다."""
        self.owner.panel_inbox.mark_all_read()

    def applicationShouldTerminate_(self, app: NSApplication) -> int:
        """Dock과 단축키의 종료 요청에도 미완료 입력을 보호한다."""
        return 0 if self.owner.termination_pending() else 1

    def toggleDeparture_(self, sender: object) -> None:
        """근무 카드의 큰 시각을 누르면 퇴근 시각과 남은 시간 표시를 바꾼다."""
        self.owner.toggle_departure_display()

    def records_(self, sender: object) -> None:
        """근무 카드에서 별도 출퇴근 기록 창을 연다."""
        self.owner.open_records()

    def interval_(self, sender: object) -> None:
        """메뉴에서 고른 주기를 저장하고 알림함 상태를 다시 읽는다."""
        self.owner.change_interval()

    def tick_(self, sender: object) -> None:
        """계산·저장 결과를 메인 루프에서 처리한다."""
        self.owner.tick()

    def refresh_(self, sender: object) -> None:
        """명시적으로 마지막 저장값과 목록을 다시 읽는다."""
        self.owner.refresh(manual=True)
        self.owner.show_active_tab()

    def changed_(self, sender: object) -> None:
        """선택 변경은 즉시 계산하고 잠시 뒤 자동 저장한다."""
        self.owner.mark_dirty()
        self.owner._place_departure_title()

    def settings_(self, sender: object) -> None:
        """독립된 설정 창을 연다."""
        self.owner.open_settings()

    def quit_(self, sender: object) -> None:
        """메뉴바 프로세스만 종료한다."""
        self.owner.quit()


def open_browser_url(url: str) -> None:
    """검증한 Notion 페이지를 기본 브라우저의 새 탭에서 연다."""
    webbrowser.open(url, new=2)


class MenuBarApp:
    """화면 이동·별도 저장 버튼 없이 근무를 조정한다."""

    def __init__(
        self,
        client: DesktopClient,
        preview: Preview,
        *,
        preferences_client: PreferencesClient,
        runtime_settings_client: RuntimeSettingsClient | None = None,
        notion_credentials_client: NotionCredentialsClient | None = None,
        mcp_settings_client: McpSettingsClient | None = None,
        skills: SkillInstaller | None = None,
        notification_branding: NotificationBranding | None = None,
        work_records_client: WorkRecordsClient | None = None,
        watch_client: WatchClient,
        todos: TodoList,
        slack_settings_client: SlackSettingsClient | None = None,
        work_rules_client: WorkRulesClient | None = None,
        open_url: Callable[[str], None] = open_browser_url,
        restart_services: Callable[[], RestartOperation] | None = None,
        data_backup: DataBackupActions | None = None,
        app_updates: AppUpdates | None = None,
        notification_channels: tuple[NotificationChannel, ...] = (
            NotificationChannel("macos", "macOS 알림"),
        ),
        notification_status: Callable[[], str | None] | None = None,
        panel_requested: Callable[[], bool] | None = None,
        shutdown_requested: Callable[[], bool] | None = None,
        today: Callable[[], str] = local_day,
    ) -> None:
        """로컬 연결과 순수 예상시간 계산 유스케이스를 주입받는다."""
        self._app_updates = UpdateChecks(app_updates, self._update_pending) if app_updates else None
        self._data_backup = data_backup
        self._notification_channels = notification_channels
        self._open_url = open_url
        self._preferences = Preferences()
        self._preferences_controller = PreferencesController(preferences_client)
        self._identity_controller = (
            NotificationIdentityController(notification_branding) if notification_branding else None
        )
        self._runtime_settings_controller = (
            RuntimeSettingsController(runtime_settings_client, restart_services)
            if runtime_settings_client is not None
            else None
        )
        self._notion_credentials_controller = (
            NotionCredentialsController(notion_credentials_client)
            if notion_credentials_client
            else None
        )
        self._notion_people = (
            notion_credentials_client.people if notion_credentials_client else None
        )
        self._mcp_settings_controller = (
            McpSettingsController(mcp_settings_client, skills) if mcp_settings_client else None
        )
        self._slack_settings_controller = (
            SlackSettingsController(slack_settings_client, self._slack_member_saved)
            if slack_settings_client
            else None
        )
        self._work_rules_controller: WorkRulesEditor | None = (
            SettingsEditor(work_rules_client, restart_services) if work_rules_client else None
        )
        # 같은 설정 작업들을 갱신하고, 종료 전에는 진행 여부를 확인한 뒤 정리한다.
        self._settings_controllers = tuple(
            controller
            for controller in (
                self._slack_settings_controller,
                self._mcp_settings_controller,
                self._notion_credentials_controller,
                self._runtime_settings_controller,
                self._work_rules_controller,
            )
            if controller is not None
        )
        self._settings_window: PreferencesWindow | None = None
        self._records_controller = (
            WorkRecordsController(work_records_client, self._records_saved)
            if work_records_client
            else None
        )
        self._records_window: WorkRecordsWindow | None = None
        self._watch_client = watch_client
        self._today = today
        self._display_day = today()
        self._preview = preview
        self._notification_status = notification_status
        self._panel_requested = panel_requested
        self._shutdown_requested = shutdown_requested
        self._notification_error: str | None = None
        self._application = NSApplication.sharedApplication()
        self._application.setActivationPolicy_(NSApplicationActivationPolicyRegular)
        self._callbacks = Callbacks.alloc().init()
        self._callbacks.owner = self
        self._application.setDelegate_(self._callbacks)
        # Dock·응용 프로그램 메뉴에서 같은 정식 종료 경로를 사용한다.
        menu = NSMenu.alloc().init()
        app_item = NSMenuItem.alloc().init()
        menu.addItem_(app_item)
        app_menu = NSMenu.alloc().init()
        app_menu.addItem_(
            NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Catch 종료", "terminate:", "q")
        )
        app_item.setSubmenu_(app_menu)
        self._application.setMainMenu_(menu)
        self._controller = DesktopController(client)
        self._dirty = False
        self._save_blocked = False
        self._last_edit = 0.0
        # 남은 시간 표시를 1분마다 다시 그리기 위해 마지막으로 그린 분을 기억한다.
        self._countdown_minute = 0
        self._base: DayUpdate | None = None
        self._next_refresh = time.monotonic() + 15
        self._maximum_height = 660.0
        self._status_item = NSStatusBar.systemStatusBar().statusItemWithLength_(
            NSVariableStatusItemLength
        )
        status_button = self._status_item.button()
        # 템플릿의 투명 영역을 살려 메뉴바 배경과 선택 상태에 맞게 시스템이 채색한다.
        # 개발용도 같은 도안을 쓰고 도움말·VoiceOver 이름과 설정의 버전 표시로 구분한다.
        mark = NSImage.alloc().initWithContentsOfFile_(
            str(Path(__file__).resolve().parents[1] / "assets" / "MenuMark.svg")
        )
        if mark is None:
            raise RuntimeError("메뉴바 아이콘을 불러오지 못했습니다.")
        mark.setTemplate_(True)
        status_button.setImage_(mark)
        self._set_status_description("연결 중")
        status_button.setTarget_(self._callbacks)
        status_button.setAction_("toggle:")
        self._view = NSView.alloc().initWithFrame_(frame(0, 0, POPOVER_WIDTH, 660))
        self._glass = glass_container(self._view, POPOVER_WIDTH, 660)
        self._panel = GlassPanel(self._glass, POPOVER_WIDTH, 660)
        self._build(todos)
        self._timer: NSTimer | None = None
        self.refresh()

    def _build(self, todos: TodoList) -> None:
        """알림함과 설정 버튼 아래에 오늘의 근무 입력을 배치한다."""
        view = self._view
        self._date = label(view, "오늘", 22, 615, POPOVER_WIDTH - 202, size=14)
        # 날짜는 패널의 기준 정보일 뿐이라 아래 카드 제목과 비슷한 무게로 둔다.
        self._date.setFont_(NSFont.systemFontOfSize_weight_(14, NSFontWeightMedium))
        self._refresh_button = button(
            view, "", POPOVER_WIDTH - 74, 614, 26, self._callbacks, "refresh:", bordered=False
        )
        self._refresh_button.setImage_(
            NSImage.imageWithSystemSymbolName_accessibilityDescription_(
                "arrow.clockwise", "새로고침"
            )
        )
        self._refresh_button.setToolTip_("화면 새로고침")
        settings_button = button(
            view, "", POPOVER_WIDTH - 106, 614, 26, self._callbacks, "settings:", bordered=False
        )
        settings_button.setImage_(
            NSImage.imageWithSystemSymbolName_accessibilityDescription_("gearshape", "설정")
        )
        settings_button.setToolTip_("화면 구성 및 알림 설정")
        close = button(
            view, "", POPOVER_WIDTH - 42, 614, 26, self._callbacks, "quit:", bordered=False
        )
        close.setImage_(
            NSImage.imageWithSystemSymbolName_accessibilityDescription_("power", "메뉴바 종료")
        )
        self._header_frames = [(control, control.frame()) for control in view.subviews()]
        self._body = NSView.alloc().initWithFrame_(frame(0, 0, POPOVER_WIDTH, 126))
        view.addSubview_(self._body)
        view = self._body
        card(view, 16, 443, POPOVER_WIDTH - 32, 112, glass=True)
        symbol(view, "clock", 30, 525)
        label(view, "근무", ENTRY_TITLE_X, 525, 140, size=13, bold=True)
        self._records_button = button(
            view, "기록 ↗", POPOVER_WIDTH - 92, 520, 66, self._callbacks, "records:", bordered=False
        )
        self._records_button.setEnabled_(self._records_controller is not None)
        # 저장 실패·휴무처럼 사용자가 알아야 하는 상태만 제목 옆에 표시한다.
        self._work_message = label(view, "", 96, 525, POPOVER_WIDTH - 196, size=11, secondary=True)
        # 카드의 주인공은 퇴근 시각이다. 제목은 실제 글자 폭 바로 뒤에 붙여 한 덩어리로 읽힌다.
        self._departure = label(view, "--:--", 30, 482, 220, size=30, bold=True)
        self._departure.setTextColor_(NSColor.tertiaryLabelColor())
        self._departure_title = label(view, "퇴근 예정", 120, 487, 80, size=12, secondary=True)
        self._departure_warning = label(
            view, "", POPOVER_WIDTH - 222, 488, 180, size=10, secondary=True
        )
        self._departure_warning.setAlignment_(NSTextAlignmentRight)
        # 큰 시각과 제목을 누르면 퇴근 시각과 남은 시간 표시를 바꾼다. 투명 버튼을 위에 둔다.
        self._departure_toggle = button(
            view, "", 30, 482, 220, self._callbacks, "toggleDeparture:", bordered=False
        )
        self._departure_toggle.setTransparent_(True)
        self._departure_toggle.setToolTip_("눌러서 퇴근 시각과 남은 시간을 바꿉니다")
        self._departure_toggle.setAccessibilityLabel_("퇴근 표시 바꾸기")
        # 입력은 테두리 없는 한 줄 문장으로 두고 누른 부분만 편집 상태가 된다.
        label(view, "출근", 30, 455, 30, size=13, secondary=True)
        self.arrival = self._time_picker(60, 453, 50, view)
        self._set_arrival(9, 0)
        self.leave = self._selector(
            120,
            451,
            140,
            [
                # 휴가가 없는 날을 '출근'으로 쓰면 앞의 출근 시각과 겹쳐 읽혀 이 화면에서만 바꿔 부른다.
                "일반 근무" if leave == LeaveType.NONE else LEAVE_LABELS[leave]
                for leave in SELECTABLE_LEAVES
            ],
            parent=view,
        )
        self.leave.setBordered_(False)
        # 연차인 날은 근무 카드로 출근을 기록하지 않으므로 고를 수 없게 숨긴다. 기록 창에서 연차로
        # 정한 날도 같은 이름으로 보여야 해서 항목을 지우지 않고 숨겨 목록 위치를 유지한다.
        self.leave.itemAtIndex_(SELECTABLE_LEAVES.index(LeaveType.FULL)).setHidden_(True)
        for control in view.subviews():
            (x, y), size = control.frame()
            control.setFrame_(frame(x, y - 433, *size))
        # 상단 근무 입력을 고정하고 알림 목록만 별도로 스크롤한다.
        # 탭은 날짜와 왼쪽 기준선을 공유하고 수집 주기는 기존 오른쪽 여백을 유지한다.
        header_left = self._date.frame()[0][0]
        self.inbox_header = NSView.alloc().initWithFrame_(
            frame(header_left, 0, POPOVER_WIDTH - header_left - 32, 30)
        )
        self._view.addSubview_(self.inbox_header)
        self.tabs = MenuPanelTabs.alloc().initWithFrame_(frame(0, 2, 120, 26))
        self.tabs.setSegmentCount_(2)
        for index, title in enumerate(("알림함", "할 일")):
            self.tabs.setLabel_forSegment_(title, index)
            self.tabs.setWidth_forSegment_(60, index)
        self.tabs.setSelectedSegment_(0)
        self.tabs.setTarget_(self._callbacks)
        self.tabs.setAction_("panelTab:")
        self.tabs.setToolTip_("메뉴바 목록 전환")
        self.inbox_header.addSubview_(self.tabs)
        self.read_all_button = button(
            self.inbox_header, "모두 읽음", 0, 3, 80, self._callbacks, "readAll:", bordered=False
        )
        self.read_all_button.setFont_(NSFont.systemFontOfSize_(12))
        width = math.ceil(self.read_all_button.fittingSize()[0])
        self.read_all_button.setFrame_(frame(130, 3, width, 25))
        self.read_all_button.setContentTintColor_(NSColor.secondaryLabelColor())
        self.read_all_button.setRefusesFirstResponder_(False)
        self.read_all_button.setAccessibilityLabel_("알림함의 모든 알림을 읽음으로 표시")
        self.read_all_button.setHidden_(True)
        # 선택기는 헤더 오른쪽에 붙이고 레이블은 선택값의 글자 높이에 맞춘다.
        selector_width = 92
        selector_x = self.inbox_header.frame()[1][0] - selector_width
        progress_x = 130 + width + 4
        self.inbox_progress = label(
            self.inbox_header,
            "",
            progress_x,
            8,
            selector_x - 65 - progress_x,
            size=11,
            secondary=True,
        )
        self._interval_label = label(
            self.inbox_header, "수집 주기", selector_x - 65, 8, 60, size=12
        )
        self._interval_label.setAlignment_(NSTextAlignmentRight)
        self._interval = self._selector(
            selector_x,
            0,
            selector_width,
            [f"{minutes}분" for minutes in INTERVAL_MINUTES],
            parent=self.inbox_header,
        )
        self._interval.setAction_("interval:")
        self._interval.setAccessibilityLabel_("알림 수집 주기")
        self._interval.setHidden_(True)
        self._interval_label.setHidden_(True)
        self.panel_inbox = WatchSettingsView(
            self._view,
            INBOX_HEIGHT - INBOX_FOOTER_HEIGHT,
            self._watch_client,
            self._open_url,
            panel=True,
            progress_label=self.inbox_progress,
        )
        self.todos = TodoPanel(
            self._view, todos, self.panel_inbox.width, date.fromisoformat(self._display_day)
        )
        self._panel_height = 0.0
        self._layout_panel()
        self.arrival.setEnabled_(False)
        self.leave.setEnabled_(False)

    def show_active_tab(self) -> None:
        """같은 본문 영역에서 선택한 목록만 표시하고 새로 읽는다."""
        todo = self.tabs.selectedSegment() == 1
        self.todos.root.setHidden_(not todo)
        self.panel_inbox.root.setHidden_(todo)
        self.inbox_progress.setHidden_(todo)
        if todo:
            self.todos.load()
        else:
            self.panel_inbox.show("inbox")
        self._update_interval()
        self._update_read_all()

    def change_interval(self) -> None:
        """사용자가 선택한 기본 항목만 저장하고 목록 조회와 직렬화한다."""
        index = self._interval.indexOfSelectedItem()
        if 0 <= index < len(INTERVAL_MINUTES):
            seconds = INTERVAL_MINUTES[index] * 60
            self.panel_inbox.load(lambda: self._watch_client.set_interval(seconds))

    def _update_interval(self) -> None:
        """알림 등록 페이지가 있을 때만 저장된 주기를 표시한다."""
        seconds = self.panel_inbox.interval_seconds if self.tabs.selectedSegment() == 0 else None
        self._interval.setHidden_(seconds is None)
        self._interval_label.setHidden_(seconds is None)
        if seconds is None:
            return
        self._interval.setEnabled_(self.panel_inbox.future is None)
        # 환경이나 기존 설정에 저장된 사용자 지정 간격도 정확하게 표시한다.
        title = f"{seconds}초" if seconds % 60 else f"{seconds // 60}분"
        if self._interval.titleOfSelectedItem() == title:
            return
        titles = [f"{minutes}분" for minutes in INTERVAL_MINUTES]
        if title not in titles:
            titles.append(title)
        self._interval.removeAllItems()
        self._interval.addItemsWithTitles_(titles)
        self._interval.selectItemAtIndex_(titles.index(title))

    def _update_read_all(self) -> None:
        """현재 알림함 페이지에 읽지 않은 알림이 있을 때만 조작을 표시한다."""
        unread = any(isinstance(row, InboxRow) and not row.read for row in self.panel_inbox.rows)
        self.read_all_button.setHidden_(not unread or self.tabs.selectedSegment() == 1)
        self.read_all_button.setEnabled_(self.panel_inbox.future is None)

    def _layout_panel(self) -> None:
        """근무 카드와 알림함을 고정 높이로 배치한다."""
        anchor = self._status_item.button().window()
        monitor = anchor.screen() if anchor is not None else NSScreen.mainScreen()
        # 카드가 비운 공간만큼 패널을 줄여 알림함 높이를 유지한다.
        hidden_height = 0 if self._preferences.show_work_card else 126
        chrome_height = PANEL_CHROME_HEIGHT - hidden_height
        target_height = chrome_height + INBOX_HEIGHT
        # 알림 개수와 읽음 변경은 패널 크기를 바꾸지 않고 작은 화면에서만 줄인다.
        height = min(target_height, monitor.visibleFrame()[1][1] - 22) if monitor else target_height
        hidden = not self._preferences.show_work_card
        if height == self._panel_height and self._body.isHidden() == hidden:
            self.panel_inbox.resize_panel(height - chrome_height)
            return
        self.todos.resize(height - chrome_height)
        self._body.setHidden_(hidden)
        self._panel_height = height
        self._panel.resize(POPOVER_WIDTH, height)
        self._view.setFrameSize_((POPOVER_WIDTH, height))
        for control, original in self._header_frames:
            (x, y), size = original
            control.setFrame_(frame(x, y + height - 651, *size))
        self._body.setFrame_(frame(0, height - 169, POPOVER_WIDTH, 126))
        (left, _), size = self.inbox_header.frame()
        self.inbox_header.setFrame_(frame(left, height - 197 + hidden_height, *size))
        self.panel_inbox.resize_panel(height - chrome_height)

    def _selector(
        self, x: float, y: float, width: float, titles: list[str], *, parent: NSView | None = None
    ) -> NSPopUpButton:
        """근무 형태와 수집 주기는 기본 macOS 선택 컨트롤을 사용한다."""
        view = NSPopUpButton.alloc().initWithFrame_pullsDown_(frame(x, y, width, 30), False)
        view.addItemsWithTitles_(titles)
        view.setFont_(NSFont.systemFontOfSize_(13))
        view.setControlSize_(NSControlSizeRegular)
        view.setBezelStyle_(NSBezelStyleRounded)
        view.setTarget_(self._callbacks)
        view.setAction_("changed:")
        (parent if parent is not None else self._view).addSubview_(view)
        return view

    def _time_picker(self, x: float, y: float, width: float, parent: NSView) -> NSDatePicker:
        """출근 시각은 글자처럼 보이다가 누르면 시·분을 키보드와 방향키로 고치는 기본 입력이다."""
        view = NSDatePicker.alloc().initWithFrame_(frame(x, y, width, 22))
        view.setDatePickerStyle_(NSDatePickerStyleTextField)
        view.setDatePickerElements_(NSDatePickerElementFlagHourMinute)
        view.setBezeled_(False)
        view.setBordered_(False)
        view.setDrawsBackground_(False)
        # 퇴근 예정과 같은 24시간 표기를 쓰고 기기 시간대와 무관하게 서울 시각으로 읽는다.
        view.setLocale_(NSLocale.localeWithLocaleIdentifier_("en_GB"))
        view.setTimeZone_(NSTimeZone.timeZoneWithName_(SEOUL.key))
        # 숫자 폭이 같은 글꼴로 시각을 바꿔도 뒤의 근무 형태가 흔들리지 않는다.
        view.setFont_(NSFont.monospacedDigitSystemFontOfSize_weight_(13, NSFontWeightSemibold))
        view.setControlSize_(NSControlSizeRegular)
        view.setTarget_(self._callbacks)
        view.setAction_("changed:")
        parent.addSubview_(view)
        return view

    def _set_arrival(self, hour: int, minute: int) -> None:
        """시·분만 쓰는 입력이므로 날짜는 고정 기준일로 채운다."""
        moment = datetime(2001, 1, 1, hour, minute, tzinfo=SEOUL)
        self.arrival.setDateValue_(NSDate.dateWithTimeIntervalSince1970_(moment.timestamp()))

    def _arrival(self) -> str:
        """입력의 서울 시각을 저장 형식의 시:분으로 읽는다."""
        seconds = self.arrival.dateValue().timeIntervalSince1970()
        return datetime.fromtimestamp(seconds, SEOUL).strftime("%H:%M")

    def run(self) -> None:
        """가벼운 메인 타이머로 자동 저장 결과만 반영한다."""
        self._timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.2, self._callbacks, "tick:", None, True
        )
        try:
            if self._app_updates:
                self._app_updates.start()
            self._application.run()
        finally:
            self.close()

    def toggle(self) -> None:
        """한 화면 팝오버를 같은 위치에서 열고 닫는다."""
        if self._panel.is_visible():
            self._panel.hide()
        else:
            self.show_panel()

    def show_panel(self) -> None:
        """반복 열기 요청에서도 이미 열린 패널을 유지한다."""
        if not self._panel.is_visible():
            self._panel.show(self._status_item.button())
            if self._panel.is_visible():
                self.show_active_tab()
            self._next_refresh = 0

    def _selection(self) -> DayUpdate | None:
        """처음 읽은 날짜·버전과 현재 선택값을 결합한다."""
        if self._base is None:
            return None
        selected = self.leave.indexOfSelectedItem()
        if not 0 <= selected < len(SELECTABLE_LEAVES):
            return None
        return replace(self._base, attendance=self._arrival(), leave=SELECTABLE_LEAVES[selected])

    def _forecast(self) -> None:
        """선택 즉시 예상시간을 표시하고 저장 결과를 기다리지 않는다."""
        update = self._selection()
        snapshot = self._controller.snapshot
        if update is None or snapshot is None:
            return
        actual = snapshot.actual_departure
        displayed: datetime | None
        if actual is not None:
            displayed = actual
        elif not self._dirty and snapshot.update.attendance is not None:
            # 서버가 오늘 규칙으로 갱신한 예정 시각을 표시한다.
            displayed = snapshot.departure
        else:
            displayed = self._preview(update, snapshot.rules).departure
        departure = clock_label(displayed) if displayed else "--:--"
        title = "퇴근" if actual is not None else "퇴근 예정"
        if displayed and displayed.astimezone(SEOUL).date().isoformat() != update.day:
            departure = displayed.astimezone(SEOUL).strftime("%m/%d %H:%M")
        # 남은 시간 표시는 실제 퇴근 전, 예정 시각이 아직 남았을 때만 쓴다. 지나면 시각으로 돌아간다.
        remaining = (
            remaining_label(displayed, datetime.now(SEOUL))
            if self._preferences.departure_display == "remaining"
            and actual is None
            and displayed is not None
            else None
        )
        if remaining is not None:
            departure, title = remaining, "퇴근까지"
        self._countdown_minute = int(time.time() // 60)
        self._departure_title.setStringValue_(title)
        self._departure.setFont_(NSFont.boldSystemFontOfSize_(18 if "/" in departure else 30))
        (x, y), (width, height) = self._departure.frame()
        place_label(self._departure, x, y + height / 2 - 18.5, width, 37)
        self._departure.setStringValue_(departure)
        self._place_departure_title()
        overnight = (
            actual is None
            and displayed is not None
            and displayed.astimezone(SEOUL).date().isoformat() != update.day
        )
        # 아직 기록하지 않은 날의 예상은 흐리게 두어 별도 문구 없이 확정값과 구분한다.
        recorded = actual is not None or self._dirty or snapshot.update.attendance is not None
        self._departure.setTextColor_(
            NSColor.labelColor() if recorded else NSColor.tertiaryLabelColor()
        )
        self._departure_warning.setStringValue_("익일 확정 불가, 알림 없음" if overnight else "")
        self._departure_warning.setToolTip_(OVERNIGHT_DEPARTURE_REASON if overnight else None)
        self._departure.setToolTip_(OVERNIGHT_DEPARTURE_REASON if overnight else None)

    def toggle_departure_display(self) -> None:
        """메뉴바에서 바꾼 표시 방식을 설정에 저장하고 바로 다시 그린다."""
        value = self._preferences_controller.value
        if value is None:
            return
        display: DepartureDisplay = (
            "time" if self._preferences.departure_display == "remaining" else "remaining"
        )
        self._preferences_controller.change(replace(value, departure_display=display))
        # 불러오는 중·오류로 저장 초안이 바뀌지 않았으면 화면도 그대로 둔다.
        value = self._preferences_controller.value
        if value is None or value.departure_display != display:
            return
        self._preferences = replace(self._preferences, departure_display=display)
        self._forecast()

    def _place_departure_title(self) -> None:
        """글자 폭에 맞춰 붙는 요소를 다시 맞춘다. 카드 배치가 바뀐 뒤에도 호출한다."""
        # 퇴근 제목은 시각의 실제 글자 폭 바로 뒤에 붙여 한 덩어리로 읽히게 한다.
        (x, _), _ = self._departure.frame()
        (_, y), (width, height) = self._departure_title.frame()
        title_x = x + self._departure.fittingSize()[0] + 6
        place_label(self._departure_title, title_x, y, width, height)
        # 누르는 영역은 큰 시각부터 제목 끝까지만 덮어 오른쪽 경고 도움말을 가리지 않는다.
        (_, departure_y), (_, departure_height) = self._departure.frame()
        self._departure_toggle.setFrame_(
            frame(
                x,
                departure_y,
                title_x + self._departure_title.fittingSize()[0] - x,
                departure_height,
            )
        )
        # 테두리 없는 메뉴는 선택한 이름 폭에 맞춰야 화살표가 글자 옆에 붙는다.
        (leave_x, leave_y), (_, leave_height) = self.leave.frame()
        self.leave.setFrame_(frame(leave_x, leave_y, self.leave.fittingSize()[0] + 4, leave_height))

    def _set_message(self, value: str) -> None:
        """조치가 필요한 안내만 제목 옆에 표시하고 빈 값은 이전 안내를 지운다."""
        self._work_message.setStringValue_(value)
        self._work_message.setToolTip_(value or None)

    def mark_dirty(self) -> None:
        """빠른 연속 선택은 마지막 값으로 모으고 계산은 즉시 갱신한다."""
        if self._base is None:
            return
        # 저장 중에는 응답이 도착할 때 최신 선택을 다시 비교한다.
        self._dirty = (
            self._selection() != self._base
            or self._controller.operation == "save"
            and self._controller.busy
        )
        self._last_edit = time.monotonic()
        self._forecast()
        self._set_message("")
        self._render_activity()

    def _reset_workday(self, day: str) -> None:
        """날짜가 바뀌면 전날 입력 초안과 예상만 비우고 저장 기록은 보존한다."""
        self._display_day = day
        self.todos.advance_today(date.fromisoformat(day))
        self._dirty = self._save_blocked = False
        self._base = None
        self._controller.draft = None
        self._controller.connected = False
        self._controller.error = None
        self._controller.conflict = False
        if not self._controller.busy:
            self._controller.snapshot = None
        self._set_arrival(9, 0)
        self.leave.selectItemAtIndex_(0)
        self.arrival.setEnabled_(False)
        self.leave.setEnabled_(False)
        self._departure.setStringValue_("--:--")
        self._departure.setTextColor_(NSColor.tertiaryLabelColor())
        self._departure_warning.setStringValue_("")
        self._departure_warning.setToolTip_(None)
        self._departure.setToolTip_(None)
        self._departure_title.setStringValue_("퇴근 예정")
        current = datetime.fromisoformat(day)
        self._date.setStringValue_(
            f"{current.month}월 {current.day}일 {('월', '화', '수', '목', '금', '토', '일')[current.weekday()]}요일"
        )
        self._set_message("")
        self._next_refresh = 0

    def tick(self) -> None:
        """저장 중 바뀐 선택은 이전 응답으로 되돌리지 않고 다음 버전으로 저장한다."""
        # 남은 시간 표시는 분이 바뀔 때마다 다시 계산한다.
        if (
            self._preferences.departure_display == "remaining"
            and int(time.time() // 60) != self._countdown_minute
        ):
            self._forecast()
        visible = self._panel.is_visible()
        self.todos.tick()
        self.panel_inbox.tick(visible and self.tabs.selectedSegment() == 0)
        if visible:
            self._update_interval()
            self._update_read_all()
            self._layout_panel()
        if self._panel_requested and self._panel_requested():
            self.open_main()
        if self._records_controller is not None:
            self._records_controller.tick()
            if self._records_window is not None and self._records_window.is_visible():
                month = self._records_controller.month
                if (
                    month is not None
                    and month.today.isoformat() != self._today()
                    and not self._records_controller.busy
                    and not self._records_controller.dirty
                ):
                    self._records_controller.load(month.month)
                detail = self._records_controller.detail
                snapshot = self._controller.snapshot
                # 열린 기록 창도 오늘 버전이 바뀌면 다시 읽되, 편집 중인 입력은 보존한다.
                if (
                    detail is not None
                    and snapshot is not None
                    and detail.item.day.isoformat() == snapshot.update.day
                    and detail.item.revision < snapshot.update.revision
                    and not self._records_controller.blocked
                ):
                    self._records_controller.select(detail.item.day)
                self._records_window.render()
        rules_editor = self._work_rules_controller
        previous_rules = rules_editor.state if rules_editor else None
        for controller in self._settings_controllers:
            controller.tick()
        if rules_editor and previous_rules is not None and previous_rules != rules_editor.state:
            # 규칙 저장 직후 메뉴바는 다음 주기를 기다리지 않고 서버의 확정 기록을 읽는다.
            self._next_refresh = 0
        if self._preferences_controller.tick():
            confirmed = self._preferences_controller.confirmed
            if confirmed is not None:
                self._preferences = confirmed
                self._layout_panel()
                self.panel_inbox.set_inbox_fields(confirmed.inbox_fields)
                self._render()
        if self._identity_controller is not None:
            self._identity_controller.tick()
        if self._app_updates:
            self._app_updates.tick()
        if self._settings_window is not None:
            self._settings_window.tick()
        today = self._today()
        if today != self._display_day:
            self._reset_workday(today)
        operation = self._controller.operation
        if self._controller.poll():
            snapshot = self._controller.snapshot
            if snapshot is not None and snapshot.update.day != today:
                # 자정 전에 시작한 요청의 늦은 응답으로 전날 근무를 다시 표시하지 않는다.
                self._reset_workday(today)
                self.refresh()
                return
            if operation == "save":
                snapshot = self._controller.snapshot
                if self._controller.error is None and snapshot is not None:
                    self._base = snapshot.update
                    selected = self._selection()
                    self._dirty = selected is not None and (
                        selected.attendance != self._base.attendance
                        or selected.leave != self._base.leave
                    )
                    self._set_message("")
                else:
                    self._save_blocked = True
            elif self._controller.error is None and not self._dirty:
                snapshot = self._controller.snapshot
                if snapshot is not None:
                    self._set_message("")
            self._render()
        if (
            self._dirty
            and not self._save_blocked
            and time.monotonic() - self._last_edit >= 0.35
            and self._controller.can_edit
        ):
            update = self._selection()
            if update is not None and self._controller.save(update):
                self._render_activity()
        if time.monotonic() >= self._next_refresh and not self._controller.busy and not self._dirty:
            self.refresh()
        if (
            self._notification_status is not None
            and not self._dirty
            and self._controller.error is None
        ):
            error = self._notification_status()
            if error != self._notification_error:
                self._notification_error = error
                self._set_message(error or "")

        if self._shutdown_requested is not None and self._shutdown_requested():
            self.quit()

    def refresh(self, *, manual: bool = False) -> None:
        """명시적 새로고침만 실패한 입력을 확정 기록으로 되돌린다."""
        if self._controller.busy:
            return
        if manual and self._save_blocked:
            self._dirty = False
            self._base = None
            self._save_blocked = False
            self._controller.draft = None
        if self._controller.refresh():
            self._next_refresh = time.monotonic() + 15
            self._render_activity()

    def _render_activity(self) -> None:
        """작업 중에는 새로고침 요청이 겹치지 않게 한다."""
        self._refresh_button.setEnabled_(not self._controller.busy)

    def _fill_form(self, snapshot: DayView) -> None:
        """조회한 확정 값을 표시하되 새 날짜를 자동 출근 기록하지 않는다."""
        base = snapshot.update
        clock = parse_clock(base.attendance or "09:00")
        self._set_arrival(clock.hour, clock.minute)
        selected = base.leave if base.leave != LeaveType.UNSELECTED else LeaveType.NONE
        self.leave.selectItemAtIndex_(SELECTABLE_LEAVES.index(selected))
        self._base = base
        self._forecast()

    def _set_status_description(self, state: str) -> None:
        """메뉴바 아이콘의 도움말과 VoiceOver에 같은 연결 상태를 제공한다."""
        name = "Catch"
        if self._app_updates and self._app_updates.actions.is_development:
            name += " 개발용"
        description = f"{name}, {state}"
        status_button = self._status_item.button()
        status_button.setToolTip_(description)
        status_button.setAccessibilityLabel_(description)

    def _render(self) -> None:
        """오늘의 근무 기록을 갱신하며 미저장 선택은 그대로 둔다."""
        controller = self._controller
        snapshot = controller.snapshot
        if snapshot is None:
            title = "연결 확인 필요" if controller.error else "연결 중"
            self._set_status_description(title)
            self._render_activity()
            return
        if not self._dirty:
            self._fill_form(snapshot)
        else:
            self._forecast()
        day = datetime.fromisoformat(snapshot.update.day)
        weekdays = ("월", "화", "수", "목", "금", "토", "일")
        self._date.setStringValue_(f"{day.month}월 {day.day}일 {weekdays[day.weekday()]}요일")
        self._render_activity()
        self._set_status_description("연결됨" if controller.connected else "로컬 앱 연결 끊김")
        if controller.error:
            self._set_message(
                "기록 변경, 새로고침"
                if controller.conflict
                else "저장 실패, 입력 유지"
                if controller.draft
                else "연결 확인 필요"
            )
        if (
            snapshot.state in {"weekend_manual", "non_workday"}
            and snapshot.update.attendance is None
            and not self._dirty
            and not controller.error
        ):
            self._set_message("휴무")
        enabled = controller.connected and not controller.conflict
        self.arrival.setEnabled_(enabled)
        self.leave.setEnabled_(enabled)

    def open_main(self) -> None:
        """Finder와 메뉴바 버튼에서 같은 알림함을 연다."""
        if self._panel.is_visible():
            self.show_active_tab()
        else:
            self.show_panel()

    def _records_saved(self, day: date) -> None:
        """오늘 정정은 다음 조회로 반영하고 메뉴바의 미저장 입력은 보존한다."""
        if day.isoformat() == self._today():
            self._next_refresh = 0

    def open_records(self) -> None:
        """설정과 분리한 기록 창을 열고 선택·초안을 재사용한다."""
        if self._records_controller is None:
            return
        self._panel.hide()
        if self._records_window is None:
            self._records_window = WorkRecordsWindow(self._records_controller)
        self._records_window.show()

    def open_settings(self, *, screen: bool = False, page: SettingsPage | None = None) -> None:
        """메뉴바를 닫고 재사용 가능한 설정 창을 표시한다."""
        self._panel.hide()
        if self._settings_window is None:
            self._settings_window = PreferencesWindow(
                self._preferences_controller,
                self._notification_channels,
                self._runtime_settings_controller,
                self._notion_credentials_controller,
                self._mcp_settings_controller,
                identity_controller=self._identity_controller,
                slack_controller=self._slack_settings_controller,
                work_rules=self._work_rules_controller,
                pending_work_edits=self._pending_work_edits,
                data_backup=self._data_backup,
                app_updates=self._app_updates,
                watch_client=self._watch_client,
                open_url=self._open_url,
                notion_people=self._notion_people,
            )
        self._settings_window.show(page=SettingsPage.SCREEN if screen else page)

    def _update_pending(self) -> bool:
        """설정 창을 열기 전에도 메뉴바와 기록 창의 편집·저장을 보호한다."""
        # 메뉴바·캘린더에서도 설정 창을 열지 않고 표시 설정을 바꿀 수 있다.
        preferences = self._preferences_controller
        if preferences.dirty or (preferences.busy and not preferences.loading):
            return True
        if (
            self.panel_inbox.update_pending
            or self.todos.pending_write
            or self.todos.has_draft
            or self.todos.delete_alert is not None
        ):
            return True
        if self._settings_window is not None:
            return self._settings_window.update_pending()
        return self._pending_work_edits()

    def _pending_work_edits(self) -> bool:
        """근무 카드나 기록 창에서 저장할 내용이 남았는지 확인한다."""
        records = self._records_controller
        return (
            self._dirty
            or (self._controller.busy and self._controller.operation == "save")
            or bool(records and (records.dirty or records.saving))
        )

    def _slack_member_saved(self) -> None:
        """Notion 미저장 초안은 유지하고 깨끗한 설정 버전만 갱신한다."""
        controller = self._runtime_settings_controller
        if controller is not None and not controller.dirty and not controller.busy:
            controller.reload()

    def close(self) -> None:
        """타이머·작업자·상태 아이템을 정리한다."""
        self._panel.close()
        self.todos.close()
        self.panel_inbox.close()
        if self._timer:
            self._timer.invalidate()
            self._timer = None
        self._controller.close()
        if self._records_window is not None:
            self._records_window.close()
        if self._records_controller is not None:
            self._records_controller.close()
        if self._settings_window is not None:
            self._settings_window.dispose()
        if self._app_updates:
            self._app_updates.close()
        self._preferences_controller.close()
        if self._identity_controller is not None:
            self._identity_controller.close()
        for controller in self._settings_controllers:
            controller.close()
        NSStatusBar.systemStatusBar().removeStatusItem_(self._status_item)

    def termination_pending(self) -> bool:
        """저장 작업 또는 미적용 입력이 있으면 종료를 보류한다."""
        if any(controller.busy for controller in self._settings_controllers):
            return True
        if self._records_controller is not None and self._records_controller.saving:
            return True
        if self._identity_controller is not None and self._identity_controller.busy:
            return True
        if self._preferences_controller.busy or (
            self._preferences_controller.dirty and self._preferences_controller.error is None
        ):
            return True
        if self._dirty or (self._controller.busy and self._controller.operation == "save"):
            self._set_message("저장 확인 후 종료")
            return True
        return self._update_pending()

    def quit(self) -> None:
        """메뉴바 종료도 Dock과 동일한 앱 종료 요청으로 처리한다."""
        if not self.termination_pending():
            self._application.terminate_(None)
