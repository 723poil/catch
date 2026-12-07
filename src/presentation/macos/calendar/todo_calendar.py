"""할 일의 작업일을 한 번의 날짜 클릭으로 고르는 월간 달력이다."""

from calendar import monthrange
from collections.abc import Callable
from datetime import date

from AppKit import (
    NSButton,
    NSColor,
    NSFocusRingTypeNone,
    NSFont,
    NSMinYEdge,
    NSPopover,
    NSPopoverBehaviorTransient,
    NSTextAlignmentCenter,
    NSView,
    NSViewController,
)
from Foundation import NSObject

from src.presentation.macos.calendar.calendar_style import box
from src.presentation.macos.components.native_views import button, icon_button, label
from src.presentation.macos.utils.layout import frame


class DayActions(NSObject):
    """월 이동은 화면만 바꾸고 날짜 클릭은 초안에 선택값을 전달한다."""

    owner: "TodoCalendar"

    def month_(self, sender: NSButton) -> None:
        """선택한 이전 또는 다음 달을 표시한다."""
        month = self.owner.month
        year, index = divmod(month.year * 12 + month.month - 1 + sender.tag(), 12)
        self.owner.render(date(year, index + 1, 1))

    def choose_(self, sender: NSButton) -> None:
        """같은 날짜를 다시 눌러도 선택을 확정하고 닫는다."""
        self.owner.choose(date.fromordinal(sender.tag()))


class TodoCalendar:
    """배경판 없이 팝오버 위에 요일과 날짜를 직접 배치한다."""

    def __init__(self, selected: Callable[[date], None]) -> None:
        """저장 동작과 독립된 날짜 선택 콜백을 받는다."""
        self.selected = selected
        self.actions = DayActions.alloc().init()
        self.actions.owner = self
        self.content = NSView.alloc().initWithFrame_(frame(0, 0, 248, 224))
        controller = NSViewController.alloc().init()
        controller.setView_(self.content)
        self.popover = NSPopover.alloc().init()
        self.popover.setAnimates_(False)
        self.popover.setContentViewController_(controller)
        self.popover.setContentSize_((248, 224))
        self.popover.setBehavior_(NSPopoverBehaviorTransient)

    def show(self, anchor: NSButton, day: date) -> None:
        """행에 표시된 작업일에서 시작하고 자동 키보드 초점은 해제한다."""
        if self.popover.isShown():
            self.close()
            return
        self.day = day
        self.render(day.replace(day=1))
        self.popover.showRelativeToRect_ofView_preferredEdge_(anchor.bounds(), anchor, NSMinYEdge)
        window = self.content.window()
        if window is not None:
            window.makeFirstResponder_(None)

    def render(self, month: date) -> None:
        """월 이동만으로 작업일을 바꾸지 않고 선택일 하나만 강조한다."""
        self.month = month
        for view in tuple(self.content.subviews()):
            view.removeFromSuperview()
        label(self.content, f"{month.year}년 {month.month}월", 14, 192, 142, size=14, bold=True)
        for offset, name, title, x in (
            (-1, "chevron.left", "이전 달", 174),
            (1, "chevron.right", "다음 달", 204),
        ):
            arrow = icon_button(self.content, name, title, x, 190, self.actions, "month:")
            arrow.setTag_(offset)
            arrow.setEnabled_(month != (date.min if offset == -1 else date.max.replace(day=1)))
        for column, weekday in enumerate("일월화수목금토"):
            heading = label(self.content, weekday, 12 + column * 32, 166, 32, secondary=True)
            heading.setAlignment_(NSTextAlignmentCenter)
        start = month.toordinal() - (monthrange(month.year, month.month)[0] + 1) % 7
        for index in range(42):
            ordinal = start + index
            if not 1 <= ordinal <= date.max.toordinal():
                continue
            day = date.fromordinal(ordinal)
            x, y = 12 + index % 7 * 32, 138 - index // 7 * 26
            if day == self.day:
                box(self.content, x + 4, y + 1, 24, 24, NSColor.controlAccentColor(), 12)
            control = button(
                self.content, str(day.day), x, y, 32, self.actions, "choose:", bordered=False
            )
            control.setTag_(ordinal)
            control.setFocusRingType_(NSFocusRingTypeNone)
            control.setAccessibilityLabel_(day.isoformat())
            control.setFont_(NSFont.systemFontOfSize_(13))
            control.setContentTintColor_(
                NSColor.whiteColor()
                if day == self.day
                else NSColor.labelColor()
                if day.month == month.month
                else NSColor.secondaryLabelColor()
            )

    def choose(self, day: date) -> None:
        """선택한 날짜만 행에 넘기고 팝오버를 닫는다."""
        self.selected(day)
        self.close()

    def close(self) -> None:
        """선택, 취소 또는 패널 종료 시 열린 달력을 정리한다."""
        self.popover.performClose_(None)
