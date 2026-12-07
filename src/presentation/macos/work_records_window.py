"""월별 출퇴근 목록과 오른쪽 수정·이력을 한 화면에 배치한다."""

from datetime import date

from AppKit import NSApplication, NSScreen, NSView
from Foundation import NSObject

from src.presentation.macos.design_system.cards import card, glass_container
from src.presentation.macos.design_system.controls import button, label
from src.presentation.macos.glass_panel import auxiliary_window
from src.presentation.macos.utils.layout import frame
from src.presentation.macos.work_record_correction_form import WorkRecordCorrectionForm
from src.presentation.macos.work_record_history_view import WorkRecordHistoryView
from src.presentation.macos.work_records_controller import WorkRecordsController
from src.presentation.macos.work_records_month_header import WorkRecordsMonthHeader
from src.presentation.macos.work_records_table import WorkRecordsTable


class RecordsWindowActions(NSObject):
    """창의 월 이동·입력·저장 동작을 명시적 콜백으로 분리한다."""

    owner: "WorkRecordsWindow"

    def previous_(self, sender: object) -> None:
        """수정 중이 아닐 때 이전 달로 이동한다."""
        self.owner.shift_month(-1)

    def next_(self, sender: object) -> None:
        """현재 월보다 미래로 이동하지 않는다."""
        self.owner.shift_month(1)

    def current_(self, sender: object) -> None:
        """서버 기준 이번 달 목록을 다시 읽는다."""
        self.owner.controller.load()
        self.owner.render()

    def reload_(self, sender: object) -> None:
        """불명확한 저장 결과는 사용자가 다시 읽어 확인한다."""
        self.owner.controller.reload()
        self.owner.render()

    def changed_(self, sender: object) -> None:
        """시·분·휴가 선택은 자동 저장 없이 초안으로 남긴다."""
        self.owner.changed()

    def cancel_(self, sender: object) -> None:
        """수정 초안을 취소하고 확정값으로 되돌린다."""
        self.owner.controller.cancel()
        self.owner.render()

    def save_(self, sender: object) -> None:
        """현재 선택 날짜의 실제 기록만 명시적으로 저장한다."""
        self.owner.save()

    def confirm_(self, sender: object) -> None:
        """수정 입력과 섞지 않고 표시된 예정시간으로 퇴근을 확정한다."""
        self.owner.controller.confirm()
        self.owner.render()


class WorkRecordsWindow:
    """고정된 두 영역에서 날짜 선택과 실제 시간 정정을 함께 처리한다."""

    def __init__(self, controller: WorkRecordsController) -> None:
        """파일·DB 없이 조회·저장 제어기만 주입한다."""
        self.controller = controller
        self._actions = RecordsWindowActions.alloc().init()
        self._actions.owner = self
        screen = NSScreen.mainScreen()
        height = min(660.0, max(600.0, screen.visibleFrame()[1][1] - 80)) if screen else 640.0
        self._window = auxiliary_window("출퇴근 기록", 900, height)
        content = NSView.alloc().initWithFrame_(frame(0, 0, 900, height))
        self._window.setContentView_(glass_container(content, 900, height))
        self._month_header = WorkRecordsMonthHeader(content, height, self._actions)
        card(content, 16, 58, 500, height - 162, glass=True)
        self._table = WorkRecordsTable(content, frame(24, 66, 484, height - 180), self.select)
        self._empty = label(content, "불러오는 중…", 100, height / 2, 320, size=13, secondary=True)
        card(content, 532, 58, 352, height - 162, glass=True)
        self._form = WorkRecordCorrectionForm(content, height, self._actions)
        self._history = WorkRecordHistoryView(content, height)
        self._reload = button(content, "다시 불러오기", 24, 20, 112, self._actions, "reload:")
        self._status = label(content, "", 148, 24, 532, size=12, secondary=True)
        self.render()

    def show(self) -> None:
        """재열기에서 초안·선택을 보존하고 수정 중이 아닐 때 최신 기록을 읽는다."""
        if not self.controller.dirty and not self.controller.busy:
            self.controller.load(self.controller.month.month if self.controller.month else None)
        self.render()
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self._window.makeKeyAndOrderFront_(None)

    def is_visible(self) -> bool:
        """숨은 기록 창의 주기적인 표시 갱신을 건너뛸 수 있게 한다."""
        return self._window.isVisible()

    def close(self) -> None:
        """창을 숨기며 다시 열 때 선택과 미저장 내용을 보존한다."""
        self._window.close()

    def select(self, day: date) -> None:
        """날짜 선택 즉시 진행 상태를 표시한다."""
        self.controller.select(day)
        self.render()

    def shift_month(self, amount: int) -> None:
        """월 끝·연도 경계를 날짜 값으로 안전하게 이동한다."""
        month = self.controller.month
        if month is None:
            return
        year, number = map(int, month.month.split("-"))
        index = year * 12 + number - 1 + amount
        target = f"{index // 12:04d}-{index % 12 + 1:02d}"
        if index // 12 < 1 or target > month.today.strftime("%Y-%m"):
            return
        self.controller.load(target)
        self.render()

    def changed(self) -> None:
        """폼의 초안 상태를 반영하고 월 이동과 버튼을 함께 갱신한다."""
        detail = self.controller.detail
        if detail is not None:
            self.controller.edited(self._form.is_changed(detail.item))
        self.render()

    def save(self) -> None:
        """선택 날짜의 정정 요청을 저장 제어기에 전달한다."""
        detail = self.controller.detail
        if detail is None:
            return

        correction = self._form.correction(detail.item)
        if correction is None:
            return

        self.controller.save(correction)
        self.render()

    def render(self) -> None:
        """확정 응답에서만 입력을 채우고 진행 중에는 위치를 유지한다."""
        controller = self.controller
        month, detail = controller.month, controller.detail
        self._month_header.render(
            month, controller.month_generation, busy=controller.busy, dirty=controller.dirty
        )

        self._table.update(
            month.items if month else (),
            controller.selected,
            month.today if month else None,
            not controller.busy and not controller.dirty,
        )
        self._empty.setHidden_(bool(month and month.items))
        self._empty.setStringValue_(
            "선택한 달에 출퇴근 기록이 없습니다."
            if month
            else "불러오는 중…"
            if controller.busy
            else "기록을 불러오지 못했습니다."
        )
        self._form.render(controller)
        self._reload.setEnabled_(
            not controller.busy and (not controller.dirty or controller.blocked)
        )
        # 익일 예정은 비활성 버튼의 이유를 도움말뿐 아니라 하단에도 표시한다.
        footer = (
            controller.message
            if controller.busy or controller.error
            else detail.confirmation_blocked_reason or ""
            if detail
            else ""
        )
        self._status.setStringValue_(footer)
        self._status.setToolTip_(footer or None)
        detail = controller.detail
        self._history.render(detail if detail and detail.item.day == controller.selected else None)
