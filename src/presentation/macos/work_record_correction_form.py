"""선택한 근무일의 정정 입력과 확정 상태를 표시한다."""

from datetime import date

from AppKit import NSBox, NSBoxSeparator, NSButton, NSColor, NSFont, NSPopUpButton, NSView
from Foundation import NSObject

from src.application.work_records import WorkRecordDetail
from src.application.workday import LEAVE_LABELS, SELECTABLE_LEAVES, extra_work_label
from src.domain.work_dates import SEOUL
from src.presentation.macos.design_system.controls import button, label
from src.presentation.macos.design_system.status_badge import StatusBadge
from src.presentation.macos.utils.layout import frame
from src.presentation.macos.work_records_controller import WorkRecordInput, WorkRecordsController
from src.presentation.macos.work_records_fields import RecordClockPicker
from src.presentation.macos.work_records_table import WEEKDAYS


class WorkRecordCorrectionForm:
    """일별 입력 컨트롤과 마지막으로 반영한 상세 응답 세대를 관리한다."""

    def __init__(self, content: NSView, height: float, actions: NSObject) -> None:
        """입력과 저장 버튼을 창의 동작에 연결한다."""
        self._generation = -1
        self._day = label(content, "", 548, height - 144, 210, size=16, bold=True)
        self._badge = StatusBadge(content, 786, height - 145, 82)
        label(content, "퇴근 예정", 548, height - 188, 88, size=12, secondary=True)
        self._expected = label(content, "—", 640, height - 191, 112, size=18, bold=True)
        self._confirm = button(content, "확정", 788, height - 194, 80, actions, "confirm:")
        divider = NSBox.alloc().initWithFrame_(frame(548, height - 210, 320, 1))
        divider.setBoxType_(NSBoxSeparator)
        content.addSubview_(divider)
        label(content, "출근", 548, height - 246, 56, size=12, secondary=True)
        self._arrival = RecordClockPicker(content, 618, height - 252, actions)
        label(content, "퇴근", 548, height - 286, 56, size=12, secondary=True)
        self._departure = RecordClockPicker(content, 618, height - 292, actions)
        label(content, "휴가", 548, height - 326, 56, size=12, secondary=True)
        self._leave = NSPopUpButton.alloc().initWithFrame_pullsDown_(
            frame(618, height - 332, 144, 28), False
        )
        self._leave.addItemsWithTitles_([LEAVE_LABELS[value] for value in SELECTABLE_LEAVES])
        self._leave.setTarget_(actions)
        self._leave.setAction_("changed:")
        content.addSubview_(self._leave)
        self._overtime = NSButton.checkboxWithTitle_target_action_("", actions, "changed:")
        self._overtime.setFrame_(frame(774, height - 332, 94, 28))
        content.addSubview_(self._overtime)
        # 저장·취소는 오른쪽 입력 폼의 동작이며 창 전체나 수정 이력의 동작이 아니다.
        self._cancel = button(content, "취소", 700, height - 370, 80, actions, "cancel:")
        self._save = button(content, "저장", 788, height - 370, 80, actions, "save:")

    def read_input(self) -> WorkRecordInput:
        """컨트롤에서 실제 입력을 읽고 유효한 휴가 선택만 값으로 변환한다."""
        index = self._leave.indexOfSelectedItem()
        return WorkRecordInput(
            self._arrival.value(),
            self._departure.value(),
            SELECTABLE_LEAVES[index] if 0 <= index < len(SELECTABLE_LEAVES) else None,
            self._overtime.state() == 1,
        )

    def render(self, controller: WorkRecordsController) -> None:
        """확정 응답이 바뀔 때만 입력을 채워 편집 중인 초안을 보존한다."""
        detail = controller.detail
        if self._generation != controller.generation:
            self._generation = controller.generation
            if detail is not None:
                item = detail.item
                self._arrival.set_value(item.arrival)
                self._departure.set_value(item.departure)
                self._overtime.setState_(int(item.overtime))
                self._leave.selectItemAtIndex_(
                    SELECTABLE_LEAVES.index(item.leave) if item.leave in SELECTABLE_LEAVES else 0
                )
            else:
                self._arrival.set_value(None)
                self._departure.set_value(None)
                self._overtime.setState_(0)
                self._leave.selectItemAtIndex_(0)
        editable = controller.editable
        self._arrival.set_enabled(editable)
        self._departure.set_enabled(editable)
        self._leave.setEnabled_(editable)
        self._overtime.setEnabled_(editable)
        self._show_day(controller.selected)
        self._show_expected(detail if detail and detail.item.day == controller.selected else None)
        reason = controller.confirmation_blocked_reason
        self._confirm.setEnabled_(reason is None)
        self._confirm.setToolTip_(reason or "퇴근 예정 시각을 실제 퇴근 시간으로 기록합니다.")
        self._save.setEnabled_(controller.can_save)
        self._cancel.setEnabled_(controller.can_cancel)
        self._badge.update(*controller.status_badge)

    def _show_day(self, day: date | None) -> None:
        """상세 응답을 기다리는 동안에도 선택한 날짜의 요일과 근무 유형을 표시한다."""
        title = "날짜를 선택하세요."
        color = NSColor.labelColor()
        work_label = "야근"
        if day is not None:
            weekday = day.weekday()
            title = f"{day.month}월 {day.day}일 {WEEKDAYS[weekday]}요일"
            if weekday == 5:
                color = NSColor.systemBlueColor()
            elif weekday == 6:
                color = NSColor.systemRedColor()
            work_label = extra_work_label(day)

        self._day.setStringValue_(title)
        self._day.setTextColor_(color)
        self._overtime.setTitle_(work_label)
        self._overtime.setToolTip_(
            f"{work_label} 여부를 기록합니다. 퇴근 예정 계산은 바뀌지 않습니다."
        )

    def _show_expected(self, detail: WorkRecordDetail | None) -> None:
        """당일 확정 범위를 벗어난 예정 시각에는 월·일도 표시한다."""
        text, size = "—", 18
        if detail is not None and detail.expected_departure is not None:
            expected = detail.expected_departure.astimezone(SEOUL)
            if detail.confirmation_blocked_reason:
                text, size = expected.strftime("%m/%d %H:%M"), 14
            else:
                text = expected.strftime("%H:%M")

        self._expected.setStringValue_(text)
        self._expected.setFont_(NSFont.boldSystemFontOfSize_(size))
