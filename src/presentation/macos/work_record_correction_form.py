"""선택한 근무일의 정정 입력과 확정 상태를 표시한다."""

from AppKit import NSBox, NSBoxSeparator, NSButton, NSColor, NSFont, NSPopUpButton, NSView
from Foundation import NSObject

from src.application.work_records import WorkRecordCorrection, WorkRecordItem
from src.application.workday import LEAVE_LABELS, SELECTABLE_LEAVES, extra_work_label
from src.domain.work_dates import SEOUL
from src.presentation.macos.design_system.controls import button, label
from src.presentation.macos.design_system.status_badge import StatusBadge
from src.presentation.macos.utils.layout import frame
from src.presentation.macos.work_records_controller import WorkRecordsController
from src.presentation.macos.work_records_fields import RecordClockPicker
from src.presentation.macos.work_records_table import WEEKDAYS


class WorkRecordCorrectionForm:
    """일별 입력 컨트롤과 마지막으로 반영한 상세 응답 세대를 관리한다."""

    def __init__(self, content: NSView, height: float, actions: NSObject) -> None:
        """입력과 저장 버튼을 창의 동작에 연결한다."""
        self._generation = -1
        self._day = label(content, "날짜를 선택하세요.", 548, height - 144, 210, size=16, bold=True)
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
        self._overtime = NSButton.checkboxWithTitle_target_action_("야근", actions, "changed:")
        self._overtime.setFrame_(frame(774, height - 332, 94, 28))
        content.addSubview_(self._overtime)
        # 저장·취소는 오른쪽 입력 폼의 동작이며 창 전체나 수정 이력의 동작이 아니다.
        self._cancel = button(content, "취소", 700, height - 370, 80, actions, "cancel:")
        self._save = button(content, "저장", 788, height - 370, 80, actions, "save:")

    def is_changed(self, item: WorkRecordItem) -> bool:
        """화면에 표시한 휴가 선택을 기준으로 확정값과 초안을 비교한다."""
        leave = item.leave if item.leave in SELECTABLE_LEAVES else SELECTABLE_LEAVES[0]
        return (
            self._arrival.value() != item.arrival
            or self._departure.value() != item.departure
            or self._leave.indexOfSelectedItem() != SELECTABLE_LEAVES.index(leave)
            or (self._overtime.state() == 1) != item.overtime
        )

    def correction(self, item: WorkRecordItem) -> WorkRecordCorrection | None:
        """빈 실제 시각은 그대로 두고 조회한 리비전으로 정정 요청을 만든다."""
        selected = self._leave.indexOfSelectedItem()
        if not 0 <= selected < len(SELECTABLE_LEAVES):
            return None

        return WorkRecordCorrection(
            item.day,
            item.revision,
            self._arrival.value(),
            self._departure.value(),
            SELECTABLE_LEAVES[selected],
            self._overtime.state() == 1,
        )

    def render(self, controller: WorkRecordsController) -> None:
        """확정 응답이 바뀔 때만 입력을 채워 편집 중인 초안을 보존한다."""
        detail = controller.detail
        if self._generation != controller.generation:
            self._generation = controller.generation
            if detail is not None:
                item = detail.item
                self._day.setStringValue_(
                    f"{item.day.month}월 {item.day.day}일 {WEEKDAYS[item.day.weekday()]}요일"
                )
                self._arrival.set_value(item.arrival)
                self._departure.set_value(item.departure)
                self._overtime.setState_(int(item.overtime))
                self._leave.selectItemAtIndex_(
                    SELECTABLE_LEAVES.index(item.leave) if item.leave in SELECTABLE_LEAVES else 0
                )
            else:
                selected = controller.selected
                self._day.setStringValue_(
                    f"{selected.month}월 {selected.day}일 {WEEKDAYS[selected.weekday()]}요일"
                    if selected
                    else "날짜를 선택하세요."
                )
                self._arrival.set_value(None)
                self._departure.set_value(None)
                self._overtime.setState_(0)
                self._leave.selectItemAtIndex_(0)
        editable = controller.editable
        self._arrival.set_enabled(editable)
        self._departure.set_enabled(editable)
        self._leave.setEnabled_(editable)
        self._overtime.setEnabled_(editable)
        selected = controller.selected
        work_label = extra_work_label(selected) if selected else "야근"
        self._overtime.setTitle_(work_label)
        self._overtime.setToolTip_(
            f"{work_label} 여부를 기록합니다. 퇴근 예정 계산은 바뀌지 않습니다."
        )
        self._day.setTextColor_(
            NSColor.systemRedColor()
            if selected and selected.weekday() == 6
            else NSColor.systemBlueColor()
            if selected and selected.weekday() == 5
            else NSColor.labelColor()
        )
        expected = (
            detail.expected_departure
            if detail is not None and detail.item.day == controller.selected
            else None
        )
        self._expected.setFont_(
            NSFont.boldSystemFontOfSize_(
                14 if detail and detail.confirmation_blocked_reason else 18
            )
        )
        self._expected.setStringValue_(
            expected.astimezone(SEOUL).strftime(
                "%m/%d %H:%M" if detail and detail.confirmation_blocked_reason else "%H:%M"
            )
            if expected
            else "—"
        )
        self._confirm.setEnabled_(controller.can_confirm)
        self._confirm.setToolTip_(
            "바꾼 내용을 남기려면 ‘저장’을 누르세요."
            if controller.dirty
            else detail.confirmation_blocked_reason
            if detail and detail.confirmation_blocked_reason
            else "휴무"
            if detail and detail.item.day.weekday() >= 5 and detail.item.revision == 0
            else "이미 퇴근을 확정했습니다. 시간을 바꾸려면 수정한 뒤 ‘저장’을 누르세요."
            if detail and detail.item.departure
            else "주말 근무는 실제 퇴근시간을 입력하고 저장하세요."
            if detail and detail.item.day.weekday() >= 5
            else "퇴근 예정 시각부터 ‘확정’을 눌러 그 시각을 실제 퇴근 시간으로 기록할 수 있습니다."
        )
        self._save.setEnabled_(editable and controller.dirty)
        self._cancel.setEnabled_(not controller.busy and (controller.dirty or controller.blocked))
        self._badge.update(
            "확인 필요"
            if controller.error
            else "확정 중"
            if controller.confirming
            else "저장 중"
            if controller.saving
            else "조회 중"
            if controller.busy
            else "수정 중"
            if controller.dirty
            else "확정됨"
            if detail and detail.item.departure is not None
            else "미확정"
            if expected is not None
            else "저장됨"
            if detail and detail.item.revision
            else "미기록",
            "orange"
            if controller.error
            else "blue"
            if controller.busy or controller.dirty
            else "green"
            if detail and detail.item.departure is not None
            else "neutral",
        )
