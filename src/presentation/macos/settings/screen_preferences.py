"""메뉴바 근무 카드 표시 설정의 네이티브 입력을 관리한다."""

from AppKit import NSButton, NSPopUpButton, NSScrollView, NSView
from Foundation import NSObject

from src.domain.preferences import DEPARTURE_DISPLAYS, DepartureDisplay, Preferences
from src.presentation.macos.design_system.cards import (
    card_height,
    form_control_y,
    form_row_y,
    row_label,
    settings_card,
)
from src.presentation.macos.design_system.tokens import CARD_PADDING, FORM_CONTROL_X, PAGE_WIDTH
from src.presentation.macos.utils.layout import frame


class ScreenPreferences:
    """화면 설정 페이지의 근무 카드 표시와 퇴근 표시 방식을 연결한다."""

    def __init__(self, page: NSScrollView, viewport: float, actions: NSObject) -> None:
        """메뉴바 근무 카드의 퇴근 표시 방식을 설정한다."""
        height = max(2 * card_height(2) + 3 * CARD_PADDING, viewport)
        document = NSView.alloc().initWithFrame_(frame(0, 0, PAGE_WIDTH, height))
        page.setDocumentView_(document)
        work_card = settings_card(document, "근무 카드", 2, top=height - CARD_PADDING)
        row = form_row_y(card_height(2), 0)
        self.work_card_toggle = NSButton.checkboxWithTitle_target_action_(
            "메뉴바에 근무 카드 표시", actions, "workCardVisibility:"
        )
        self.work_card_toggle.setFrame_(frame(FORM_CONTROL_X, form_control_y(row, 24), 220, 24))
        work_card.addSubview_(self.work_card_toggle)
        row = form_row_y(card_height(2), 1)
        row_label(work_card, "퇴근 표시", row)
        self._departure_display = NSPopUpButton.alloc().initWithFrame_pullsDown_(
            frame(FORM_CONTROL_X - 3, form_control_y(row, 26), 160, 26), False
        )
        self._departure_display.addItemsWithTitles_(["퇴근 시각", "남은 시간"])
        self._departure_display.setTarget_(actions)
        self._departure_display.setAction_("departureDisplay:")
        work_card.addSubview_(self._departure_display)
        list_card = settings_card(
            document,
            "메뉴바에 표시할 목록",
            2,
            top=height - 2 * CARD_PADDING - card_height(2),
        )
        self.list_toggles: dict[str, NSButton] = {}
        for index, (key, title) in enumerate((("inbox", "알림함"), ("todos", "할 일"))):
            toggle = NSButton.checkboxWithTitle_target_action_(title, actions, "panelLists:")
            row = form_row_y(card_height(2), index)
            # 별도 행 이름이 없는 체크박스는 카드 제목의 왼쪽 여백을 따른다.
            toggle.setFrame_(frame(CARD_PADDING, form_control_y(row, 24), 220, 24))
            list_card.addSubview_(toggle)
            self.list_toggles[key] = toggle
        document.scrollPoint_((0, max(0, height - viewport)))

    def selected_departure_display(self) -> DepartureDisplay | None:
        """팝업 선택이 유효할 때만 저장할 표시 방식을 반환한다."""
        index = self._departure_display.indexOfSelectedItem()
        if not 0 <= index < len(DEPARTURE_DISPLAYS):
            return None

        return DEPARTURE_DISPLAYS[index]

    def render(self, value: Preferences | None, *, editable: bool) -> None:
        """편집 가능 여부와 근무 카드 선택에 맞춰 컨트롤 상태를 반영한다."""
        for key, toggle in self.list_toggles.items():
            toggle.setEnabled_(editable)
            toggle.setState_(bool(value and key in value.panel_lists))
        self.work_card_toggle.setEnabled_(editable)
        self.work_card_toggle.setState_(bool(value and value.show_work_card))
        self._departure_display.setEnabled_(editable and bool(value and value.show_work_card))
        if value is None:
            return

        self._departure_display.selectItemAtIndex_(
            DEPARTURE_DISPLAYS.index(value.departure_display)
        )
