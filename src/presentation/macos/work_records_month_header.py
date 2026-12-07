"""출퇴근 기록 창의 월 탐색과 확정된 월별 요약을 표시한다."""

from AppKit import (
    NSImage,
    NSProgressIndicator,
    NSProgressIndicatorStyleSpinning,
    NSTextAlignmentCenter,
    NSView,
)
from Foundation import NSObject

from src.application.work_records import WorkRecordsMonth
from src.domain.daily_work import LeaveType
from src.presentation.macos.design_system.controls import button, label
from src.presentation.macos.utils.layout import frame
from src.presentation.macos.work_records_controller import WorkRecordsController


class WorkRecordsMonthHeader:
    """월 탐색 버튼과 조회 상태, 월별 근무 일수 표시를 함께 관리한다."""

    def __init__(self, content: NSView, height: float, actions: NSObject) -> None:
        """월 이동 요청을 창의 기존 콜백에 연결한다."""
        self._generation = -1
        label(content, "출퇴근 기록", 82, height - 48, 100, size=18, bold=True)
        self._spinner = NSProgressIndicator.alloc().initWithFrame_(frame(184, height - 44, 16, 16))
        self._spinner.setStyle_(NSProgressIndicatorStyleSpinning)
        self._spinner.setDisplayedWhenStopped_(False)
        content.addSubview_(self._spinner)
        self._current = button(content, "이번 달", 208, height - 50, 68, actions, "current:")
        self._previous = button(content, "‹", 282, height - 50, 30, actions, "previous:")
        self._month = label(content, "", 320, height - 46, 110, size=15, bold=True)
        self._month.setAlignment_(NSTextAlignmentCenter)
        self._next = button(content, "›", 438, height - 50, 30, actions, "next:")
        for control, symbol, title in (
            (self._previous, "chevron.left", "이전 달"),
            (self._next, "chevron.right", "다음 달"),
        ):
            control.setTitle_("")
            control.setImage_(
                NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbol, title)
            )
        self._summary = label(content, "", 24, height - 88, 480, size=12, secondary=True)

    def render(self, controller: WorkRecordsController) -> None:
        """탐색 가능 상태는 매번 반영하고 월 집계는 확정 응답이 바뀔 때 갱신한다."""
        self._previous.setEnabled_(controller.can_shift_month(-1))
        self._current.setEnabled_(controller.can_navigate_months)
        self._next.setEnabled_(controller.can_shift_month(1))

        if controller.busy:
            self._spinner.startAnimation_(None)
        else:
            self._spinner.stopAnimation_(None)

        month = controller.month
        generation = controller.month_generation
        if month is None or generation == self._generation:
            return

        self._show_summary(month)
        self._generation = generation

    def _show_summary(self, month: WorkRecordsMonth) -> None:
        """새 월 조회나 저장으로 확정된 자료에서만 월 제목과 일수를 갱신한다."""
        year, number = map(int, month.month.split("-"))
        self._month.setStringValue_(f"{year}년 {number}월")

        recorded = sum(item.revision > 0 for item in month.items)
        confirmed = sum(item.departure is not None for item in month.items)
        half = sum(
            item.leave in {LeaveType.AM_HALF, LeaveType.PM_HALF} and item.revision > 0
            for item in month.items
        )
        quarter = sum(
            item.leave in {LeaveType.AM_QUARTER, LeaveType.PM_QUARTER} and item.revision > 0
            for item in month.items
        )
        overtime = sum(item.overtime and item.day.weekday() < 5 for item in month.items)
        weekend_work = sum(item.overtime and item.day.weekday() >= 5 for item in month.items)

        self._summary.setStringValue_(
            f"전체 기록 {recorded}일 · 퇴근 기록 {confirmed}일 · 반차 {half}회 · 반반차 {quarter}회 · 야근 {overtime}일 · 주말근무 {weekend_work}일"
        )
