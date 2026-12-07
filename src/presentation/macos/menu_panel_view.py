"""메뉴바의 근무 입력과 알림·할 일 탭을 배치한다."""

import math
from collections.abc import Callable
from datetime import date, datetime

from AppKit import (
    NSBezelStyleRounded,
    NSBezierPath,
    NSButton,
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
    NSPopUpButton,
    NSRectFill,
    NSScreen,
    NSSegmentedControl,
    NSTextAlignmentRight,
    NSView,
)
from Foundation import (
    NSDate,
    NSLocale,
    NSObject,
    NSString,
    NSTimeZone,
)

from src.application.notion_watch_desktop import WatchClient
from src.application.todos import TodoList
from src.application.workday import LEAVE_LABELS, SELECTABLE_LEAVES
from src.domain.daily_work import (
    LeaveType,
)
from src.domain.work_dates import SEOUL
from src.presentation.macos.design_system.cards import card, glass_container
from src.presentation.macos.design_system.controls import button, label, symbol
from src.presentation.macos.design_system.tokens import ENTRY_TITLE_X
from src.presentation.macos.glass_panel import GlassPanel
from src.presentation.macos.settings.watch_settings_view import WatchSettingsView
from src.presentation.macos.todo_panel import TodoPanel
from src.presentation.macos.utils.layout import frame, place_label

POPOVER_WIDTH = 480
PANEL_CHROME_HEIGHT = 212.0
INBOX_HEIGHT = 244.0
INBOX_FOOTER_HEIGHT = 42.0
INTERVAL_MINUTES = (1, 5, 10, 15, 30, 60)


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


class MenuPanelView:
    """메뉴바 패널의 컨트롤을 소유하고 화면 크기와 근무 카드 설정에 맞춰 배치한다."""

    def __init__(
        self,
        callbacks: NSObject,
        todos: TodoList,
        watch_client: WatchClient,
        open_url: Callable[[str], None],
        day: date,
        *,
        records_enabled: bool,
    ) -> None:
        """업무 입력과 두 목록을 만들고 상호작용은 앱의 콜백에 연결한다."""
        self._callbacks = callbacks
        self.root = NSView.alloc().initWithFrame_(frame(0, 0, POPOVER_WIDTH, 660))
        self._glass = glass_container(self.root, POPOVER_WIDTH, 660)
        self.window = GlassPanel(self._glass, POPOVER_WIDTH, 660)
        view = self.root
        self.date_label = label(view, "오늘", 22, 615, POPOVER_WIDTH - 202, size=14)
        # 날짜는 패널의 기준 정보일 뿐이라 아래 카드 제목과 비슷한 무게로 둔다.
        self.date_label.setFont_(NSFont.systemFontOfSize_weight_(14, NSFontWeightMedium))
        self.refresh_button = button(
            view, "", POPOVER_WIDTH - 74, 614, 26, self._callbacks, "refresh:", bordered=False
        )
        self.refresh_button.setImage_(
            NSImage.imageWithSystemSymbolName_accessibilityDescription_(
                "arrow.clockwise", "새로고침"
            )
        )
        self.refresh_button.setToolTip_("화면 새로고침")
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
        self.body = NSView.alloc().initWithFrame_(frame(0, 0, POPOVER_WIDTH, 126))
        view.addSubview_(self.body)
        view = self.body
        card(view, 16, 443, POPOVER_WIDTH - 32, 112, glass=True)
        symbol(view, "clock", 30, 525)
        label(view, "근무", ENTRY_TITLE_X, 525, 140, size=13, bold=True)
        self._records_button = button(
            view, "기록 ↗", POPOVER_WIDTH - 92, 520, 66, self._callbacks, "records:", bordered=False
        )
        self._records_button.setEnabled_(records_enabled)
        # 저장 실패·휴무처럼 사용자가 알아야 하는 상태만 제목 옆에 표시한다.
        self.work_message = label(view, "", 96, 525, POPOVER_WIDTH - 196, size=11, secondary=True)
        # 카드의 주인공은 퇴근 시각이다. 제목은 실제 글자 폭 바로 뒤에 붙여 한 덩어리로 읽힌다.
        self.departure_label = label(view, "--:--", 30, 482, 220, size=30, bold=True)
        self.departure_label.setTextColor_(NSColor.tertiaryLabelColor())
        self.departure_title = label(view, "퇴근 예정", 120, 487, 80, size=12, secondary=True)
        self.departure_warning = label(
            view, "", POPOVER_WIDTH - 222, 488, 180, size=10, secondary=True
        )
        self.departure_warning.setAlignment_(NSTextAlignmentRight)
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
        self.set_arrival(9, 0)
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
        header_left = self.date_label.frame()[0][0]
        self.inbox_header = NSView.alloc().initWithFrame_(
            frame(header_left, 0, POPOVER_WIDTH - header_left - 32, 30)
        )
        self.root.addSubview_(self.inbox_header)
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
        self.list_title = label(self.inbox_header, "", 0, 6, 120, size=14, bold=True)
        self.list_title.setHidden_(True)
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
        self.interval_label = label(self.inbox_header, "수집 주기", selector_x - 65, 8, 60, size=12)
        self.interval_label.setAlignment_(NSTextAlignmentRight)
        self.interval = self._selector(
            selector_x,
            0,
            selector_width,
            [f"{minutes}분" for minutes in INTERVAL_MINUTES],
            parent=self.inbox_header,
        )
        self.interval.setAction_("interval:")
        self.interval.setAccessibilityLabel_("알림 수집 주기")
        self.interval.setHidden_(True)
        self.interval_label.setHidden_(True)
        self.panel_inbox = WatchSettingsView(
            self.root,
            INBOX_HEIGHT - INBOX_FOOTER_HEIGHT,
            watch_client,
            open_url,
            panel=True,
            progress_label=self.inbox_progress,
        )
        self.todos = TodoPanel(self.root, todos, self.panel_inbox.width, day)
        self._panel_height = 0.0
        self.arrival.setEnabled_(False)
        self.leave.setEnabled_(False)

    def layout(self, anchor_button: NSButton, *, show_work_card: bool, show_lists: bool) -> None:
        """근무 카드와 알림함을 고정 높이로 배치한다."""
        anchor = anchor_button.window()
        monitor = anchor.screen() if anchor is not None else NSScreen.mainScreen()
        # 카드가 비운 공간만큼 패널을 줄여 알림함 높이를 유지한다.
        hidden_height = 0 if show_work_card else 126
        chrome_height = PANEL_CHROME_HEIGHT - hidden_height
        target_height = chrome_height + INBOX_HEIGHT if show_lists else chrome_height - 36
        # 알림 개수와 읽음 변경은 패널 크기를 바꾸지 않고 작은 화면에서만 줄인다.
        height = min(target_height, monitor.visibleFrame()[1][1] - 22) if monitor else target_height
        hidden = not show_work_card
        if height == self._panel_height and self.body.isHidden() == hidden:
            if show_lists:
                self.panel_inbox.resize_panel(height - chrome_height)
            return
        if show_lists:
            self.todos.resize(height - chrome_height)
        self.body.setHidden_(hidden)
        self._panel_height = height
        self.window.resize(POPOVER_WIDTH, height)
        self.root.setFrameSize_((POPOVER_WIDTH, height))
        for control, original in self._header_frames:
            (x, y), size = original
            control.setFrame_(frame(x, y + height - 651, *size))
        self.body.setFrame_(frame(0, height - 169, POPOVER_WIDTH, 126))
        (left, _), size = self.inbox_header.frame()
        self.inbox_header.setFrame_(frame(left, height - 197 + hidden_height, *size))
        if show_lists:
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
        (parent if parent is not None else self.root).addSubview_(view)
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

    def set_arrival(self, hour: int, minute: int) -> None:
        """시·분만 쓰는 입력이므로 날짜는 고정 기준일로 채운다."""
        moment = datetime(2001, 1, 1, hour, minute, tzinfo=SEOUL)
        self.arrival.setDateValue_(NSDate.dateWithTimeIntervalSince1970_(moment.timestamp()))

    def arrival_text(self) -> str:
        """입력의 서울 시각을 저장 형식의 시:분으로 읽는다."""
        seconds = self.arrival.dateValue().timeIntervalSince1970()
        return datetime.fromtimestamp(seconds, SEOUL).strftime("%H:%M")

    def place_departure_title(self) -> None:
        """글자 폭에 맞춰 붙는 요소를 다시 맞춘다. 카드 배치가 바뀐 뒤에도 호출한다."""
        # 퇴근 제목은 시각의 실제 글자 폭 바로 뒤에 붙여 한 덩어리로 읽히게 한다.
        (x, _), _ = self.departure_label.frame()
        (_, y), (width, height) = self.departure_title.frame()
        title_x = x + self.departure_label.fittingSize()[0] + 6
        place_label(self.departure_title, title_x, y, width, height)
        # 누르는 영역은 큰 시각부터 제목 끝까지만 덮어 오른쪽 경고 도움말을 가리지 않는다.
        (_, departure_y), (_, departure_height) = self.departure_label.frame()
        self._departure_toggle.setFrame_(
            frame(
                x,
                departure_y,
                title_x + self.departure_title.fittingSize()[0] - x,
                departure_height,
            )
        )
        # 테두리 없는 메뉴는 선택한 이름 폭에 맞춰야 화살표가 글자 옆에 붙는다.
        (leave_x, leave_y), (_, leave_height) = self.leave.frame()
        self.leave.setFrame_(frame(leave_x, leave_y, self.leave.fittingSize()[0] + 4, leave_height))
