"""메뉴바의 고정된 목록 공간에서 개인 할 일을 관리한다."""

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, time
from uuid import uuid4

from AppKit import (
    NSBox,
    NSBoxSeparator,
    NSButton,
    NSColor,
    NSControlSizeSmall,
    NSDatePicker,
    NSDatePickerElementFlagYearMonthDay,
    NSDatePickerStyleTextFieldAndStepper,
    NSFocusRingTypeNone,
    NSFont,
    NSNoBorder,
    NSPopUpButton,
    NSScrollView,
    NSTextAlignmentCenter,
    NSTextAlignmentLeft,
    NSTextField,
    NSView,
)
from Foundation import NSDate, NSLocale, NSNotification, NSObject, NSTimeZone

from src.application.todos import Todo, TodoList
from src.domain.work_dates import SEOUL
from src.presentation.native_views import CARD_PADDING, button, frame, icon_button, label, symbol

ROW_HEIGHT = 36
TITLE_X = 40
ICON_WIDTH = 30


class TodoDocument(NSView):
    """첫 항목을 스크롤 영역 상단에 고정한다."""

    def isFlipped(self) -> bool:
        """아래로 갈수록 행 좌표가 커지게 한다."""
        return True


class TodoActions(NSObject):
    """버튼이 가리키는 행과 편집 동작을 연결한다."""

    owner: "TodoPanel"

    def dayChanged_(self, sender: NSDatePicker) -> None:
        """목록에서만 날짜를 즉시 전환하고 편집 중 선택은 저장 전까지 초안으로 둔다."""
        if not self.owner.editor_open:
            self.owner.set_day(self.owner.picked_day())

    def today_(self, sender: object) -> None:
        """날짜 선택을 오늘로 되돌린다."""
        self.owner.show_date(self.owner.today)
        if not self.owner.editor_open:
            self.owner.set_day(self.owner.today)

    def compose_(self, sender: object) -> None:
        """추가를 누르면 새 제목 행을 펼친다."""
        self.owner.edit(None)

    def add_(self, sender: object) -> None:
        """입력 줄에서 Return 또는 확인 버튼으로 저장한다."""
        self.owner.submit()

    def cancel_(self, sender: object) -> None:
        """제목 입력이나 삭제 확인을 취소한다."""
        self.owner.reset_editor()
        self.owner.draw()

    def controlTextDidChange_(self, notification: NSNotification) -> None:
        """제목을 입력한 동안 확인 버튼만 갱신해 편집 초점을 보존한다."""
        self.owner.add.setEnabled_(bool(self.owner.entry.stringValue().strip()))

    def rename_(self, sender: NSButton) -> None:
        """선택한 제목을 수정한다."""
        self.owner.edit(self.owner.rows[sender.tag()])

    def toggle_(self, sender: NSButton) -> None:
        """기존 버전으로 완료 또는 미완료를 저장한다."""
        item = self.owner.rows[sender.tag()]
        self.owner.save(replace(item, done=not item.done))

    def delete_(self, sender: NSButton) -> None:
        """삭제 대상을 확인한 뒤 지운다."""
        self.owner.delete(self.owner.rows[sender.tag()])

    def filter_(self, sender: object) -> None:
        """선택한 상태만 다시 그린다."""
        self.owner.draw()


class TodoPanel:
    """할 일 조회와 쓰기를 직렬화하고 확정 목록을 메인 스레드에서 표시한다."""

    def __init__(self, parent: NSView, client: TodoList, width: float, day: date) -> None:
        """목록은 내부에서 스크롤하며 헤더와 필터는 고정한다."""
        self.today = self.day = self.request_day = day
        self.client = client
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="todos")
        self.future: Future[tuple[Todo, ...]] | None = None
        self.pending_write = False
        self.editing: Todo | None = None
        self.deleting: Todo | None = None
        self.submitted: Todo | None = None
        self.editor_open = False
        self.failed = False
        self.rows: tuple[Todo, ...] = ()
        self.actions = TodoActions.alloc().init()
        self.actions.owner = self
        self.root = NSView.alloc().initWithFrame_(frame(16, 8, width, 200))
        parent.addSubview_(self.root)
        self.root.setHidden_(True)
        self.width = width
        self.scroll = NSScrollView.alloc().initWithFrame_(frame(0, 32, width, 168))
        self.scroll.setBorderType_(NSNoBorder)
        self.scroll.setDrawsBackground_(False)
        self.scroll.setHasVerticalScroller_(True)
        self.scroll.setAutohidesScrollers_(True)
        self.root.addSubview_(self.scroll)
        self.document = TodoDocument.alloc().initWithFrame_(frame(0, 0, width, 168))
        self.scroll.setDocumentView_(self.document)
        self.filter = NSPopUpButton.alloc().initWithFrame_pullsDown_(
            frame(CARD_PADDING - 4, 2, 78, 26), False
        )
        self.filter.setControlSize_(NSControlSizeSmall)
        self.filter.setFont_(NSFont.systemFontOfSize_(12))
        self.filter.addItemsWithTitles_(["전체", "미완료", "완료"])
        self.filter.setAccessibilityLabel_("할 일 상태 필터")
        self.filter.setTarget_(self.actions)
        self.filter.setAction_("filter:")
        self.root.addSubview_(self.filter)
        self.date_label = label(self.root, "목록 날짜", 100, 5, 54, secondary=True)
        self.picker = NSDatePicker.alloc().initWithFrame_(frame(158, 2, 134, 26))
        self.picker.setDatePickerStyle_(NSDatePickerStyleTextFieldAndStepper)
        self.picker.setDatePickerElements_(NSDatePickerElementFlagYearMonthDay)
        self.picker.setLocale_(NSLocale.localeWithLocaleIdentifier_("ko_KR"))
        self.picker.setTimeZone_(NSTimeZone.timeZoneWithName_(SEOUL.key))
        self.picker.setControlSize_(NSControlSizeSmall)
        self.picker.setTarget_(self.actions)
        self.picker.setAction_("dayChanged:")
        self.root.addSubview_(self.picker)
        self.show_date(day)
        self.today_button = button(
            self.root, "오늘", 294, 2, 43, self.actions, "today:", bordered=False
        )
        self.status = label(
            self.root, "", CARD_PADDING, 32, width - 2 * CARD_PADDING, secondary=True
        )
        self.entry = NSTextField.textFieldWithString_("")
        self.entry.setPlaceholderString_("할 일 제목")
        self.entry.setBezeled_(False)
        self.entry.setBordered_(False)
        self.entry.setDrawsBackground_(False)
        self.entry.setFocusRingType_(NSFocusRingTypeNone)
        self.entry.setFont_(NSFont.systemFontOfSize_(13))
        self.entry.setTarget_(self.actions)
        self.entry.setAction_("add:")
        # 탭을 떠나 포커스를 잃는 것만으로는 입력을 저장하지 않는다.
        self.entry.cell().setSendsActionOnEndEditing_(False)
        self.entry.setDelegate_(self.actions)
        self.root.addSubview_(self.entry)
        self.compose = icon_button(
            self.root, "plus.circle", "할 일 추가", width - 38, 2, self.actions, "compose:"
        )
        self.compose.setContentTintColor_(NSColor.labelColor())
        self.marker = symbol(self.root, "circle", 8, 0)
        self.add = icon_button(
            self.root, "checkmark.circle.fill", "제목 저장", 0, 0, self.actions, "add:"
        )
        self.add.setContentTintColor_(NSColor.labelColor())
        self.cancel = icon_button(
            self.root, "xmark.circle", "편집 취소", 0, 0, self.actions, "cancel:"
        )
        self.cancel.setContentTintColor_(NSColor.secondaryLabelColor())
        self.resize(200)

    def resize(self, height: float) -> None:
        """패널에서 실제로 쓸 수 있는 높이만 목록에 배분한다."""
        self.root.setFrameSize_((self.width, height))
        self.draw()

    def picked_day(self) -> date:
        """컨트롤이 표시한 서울 달력 날짜를 읽는다."""
        return datetime.fromtimestamp(self.picker.dateValue().timeIntervalSince1970(), SEOUL).date()

    def show_date(self, day: date) -> None:
        """시간대 차이로 날짜가 밀리지 않도록 서울 정오를 표시한다."""
        stamp = datetime.combine(day, time(12), SEOUL).timestamp()
        self.picker.setDateValue_(NSDate.dateWithTimeIntervalSince1970_(stamp))

    def advance_today(self, day: date) -> None:
        """오늘 목록을 보던 경우만 자정에 이동하고 직접 고른 날짜와 편집값은 보존한다."""
        follow = self.day == self.today
        self.today = day
        if follow:
            self.set_day(day)

    def set_day(self, day: date) -> None:
        """서울 날짜가 바뀌면 전날 행을 접고 진행 중 쓰기의 결과를 먼저 기다린다."""
        if self.day == day:
            return
        self.day = day
        if not self.editor_open:
            self.show_date(day)
        self.rows = ()
        self.deleting = None
        self.draw()
        self.load()

    def load(self, change: Callable[[], None] | None = None) -> None:
        """쓰기 결과가 불명확할 때는 재전송 없이 새 조회로 확인한다."""
        if self.future is not None:
            return

        day = self.request_day = self.submitted.day if self.submitted else self.day

        def request() -> tuple[Todo, ...]:
            """변경이 성공한 뒤 확정된 전체 목록을 반환한다."""
            if change is not None:
                change()
            return self.client.items(day)

        self.pending_write = change is not None
        self.future = self.worker.submit(request)
        self.status.setStringValue_("저장 중…" if change else "불러오는 중…")
        self.draw()

    def tick(self) -> None:
        """실패하면 마지막 목록을 보존하고 새로고침을 안내한다."""
        if self.future is None or not self.future.done():
            return
        try:
            result = self.future.result()
            self.rows = result if self.request_day == self.day else ()
            # 쓰기 응답을 놓친 경우에도 재조회로 같은 항목의 반영을 확인한 뒤 초안을 비운다.
            saved = self.submitted
            if saved and any(
                row.id == saved.id and row.title == saved.title and row.revision > saved.revision
                for row in result
            ):
                if self.editing is None and self.filter.indexOfSelectedItem() == 2:
                    self.filter.selectItemAtIndex_(1)
                self.day = saved.day
                self.rows = result
                self.reset_editor()
            elif saved and self.request_day != self.day:
                # 전날 쓰기가 반영되지 않았으면 초안은 남기고 오늘 목록으로 돌아간다.
                self.submitted = None
            if self.deleting and self.deleting not in self.rows:
                self.deleting = None
            self.failed = False
            self.status.setStringValue_("")
        except Exception:
            self.failed = True
            self.status.setStringValue_("목록을 확인하려면 새로고침하세요.")
        self.future = None
        self.pending_write = False
        if self.request_day != self.day and self.submitted is None:
            self.load()
        else:
            self.draw()

    def save(self, item: Todo) -> None:
        """편집을 반영한 후 같은 필터로 목록을 불러온다."""
        self.load(lambda: self.client.save(item))

    @property
    def has_draft(self) -> bool:
        """탭을 오가도 아직 확정하지 않은 입력을 보존한다."""
        return bool(self.editing or self.entry.stringValue())

    def reset_editor(self) -> None:
        """확정 또는 명시적 취소 뒤 입력 줄을 새 항목 상태로 돌린다."""
        self.editor_open = False
        self.show_date(self.day)
        self.editing = self.deleting = self.submitted = None
        self.entry.setStringValue_("")
        self.status.setStringValue_("")

    def edit(self, item: Todo | None) -> None:
        """목록 위 입력 줄에 선택한 제목을 담고 편집 초점을 옮긴다."""
        self.editor_open = True
        self.editing = item
        self.show_date(item.day if item else self.day)
        self.entry.setStringValue_(item.title if item else "")
        self.draw()
        window = self.root.window()
        if window is not None:
            window.makeFirstResponder_(self.entry)

    def submit(self) -> None:
        """추가·수정은 확인 버튼이나 Return에서만 저장한다."""
        if not self.editor_open or self.future or self.failed or self.deleting:
            return
        title = self.entry.stringValue().strip()
        try:
            if self.editing:
                value = replace(self.editing, title=title, day=self.picked_day())
            else:
                # 결과를 확인하기 전 다시 시도해도 신규 항목을 중복 생성하지 않는다.
                key = self.submitted.id if self.submitted else uuid4()
                value = Todo(key, title, False, 0, self.picked_day())
        except ValueError as error:
            self.status.setStringValue_(str(error))
            return
        self.submitted = value
        self.save(value)

    def delete(self, item: Todo) -> None:
        """선택한 행 안에서 한 번 더 확인해야 삭제한다."""
        if self.deleting == item:
            self.load(lambda: self.client.remove(item.id, item.revision))
        else:
            self.deleting = item
            self.draw()

    def draw(self) -> None:
        """선택한 상태의 항목만 표시하고 목록 변경 중 중복 입력을 막는다."""
        for view in tuple(self.document.subviews()):
            view.removeFromSuperview()
        selection = self.filter.indexOfSelectedItem()
        rows = [
            (index, item)
            for index, item in enumerate(self.rows)
            if selection == 0 or item.done == (selection == 2)
        ]
        # 편집할 때만 제목 한 줄의 높이를 확보해 평소 목록에는 빈자리가 남지 않는다.
        panel_height = self.root.bounds()[1][1]
        footer = 54 if self.status.stringValue() else 32
        self.scroll.setFrame_(
            frame(
                0,
                footer,
                self.width,
                max(1, panel_height - footer - (ROW_HEIGHT if self.editor_open else 0)),
            )
        )
        height = max(self.scroll.contentView().bounds()[1][1], len(rows) * ROW_HEIGHT)
        # 실제 클립 너비로 스크롤바 공간을 반영하고, 목록과 도구 행의 오른쪽 축을 공유한다.
        self.document.setFrameSize_((self.scroll.contentView().bounds()[1][0], height))
        width = self.scroll.contentView().bounds()[1][0]
        self.document.setFrameSize_((width, height))
        action_x = width - CARD_PADDING - ICON_WIDTH + 6
        self.compose.setFrame_(frame(action_x, 2, ICON_WIDTH, 26))
        editable = self.future is None and not self.failed
        self.compose.setHidden_(self.editor_open)
        self.compose.setEnabled_(editable and self.deleting is None)
        self.date_label.setStringValue_("작업일" if self.editor_open else "목록 날짜")
        self.picker.setEnabled_(self.future is None and self.deleting is None)
        self.today_button.setEnabled_(self.future is None and self.deleting is None)
        self.entry.setHidden_(not self.editor_open)
        self.add.setHidden_(not self.editor_open)
        self.entry.setEnabled_(editable and self.deleting is None)
        self.add.setEnabled_(
            editable and bool(self.entry.stringValue().strip()) and self.deleting is None
        )
        self.cancel.setHidden_(not self.editor_open)
        self.cancel.setEnabled_(self.future is None)
        self.filter.setEnabled_(self.deleting is None)
        top = panel_height - ROW_HEIGHT + (ROW_HEIGHT - 26) / 2
        self.marker.setHidden_(not self.editor_open)
        self.marker.setFrame_(frame(16, top + 5, 16, 16))
        self.entry.setFrame_(frame(TITLE_X, top + 3, action_x - ICON_WIDTH - TITLE_X, 20))
        self.cancel.setFrame_(frame(action_x - ICON_WIDTH, top, ICON_WIDTH, 26))
        self.add.setFrame_(frame(action_x, top, ICON_WIDTH, 26))
        if not rows and editable and not self.editor_open:
            message = ("할 일이 없습니다.", "미완료 할 일이 없습니다.", "완료한 할 일이 없습니다.")[
                selection
            ]
            empty = label(
                self.document,
                message,
                CARD_PADDING,
                (height - 19) / 2,
                width - 2 * CARD_PADDING,
                secondary=True,
            )
            empty.setAlignment_(NSTextAlignmentCenter)
        for position, (index, item) in enumerate(rows):
            row_top = position * ROW_HEIGHT
            y = row_top + (ROW_HEIGHT - 26) / 2
            if position:
                divider = NSBox.alloc().initWithFrame_(
                    frame(TITLE_X, row_top, width - TITLE_X - CARD_PADDING, 1)
                )
                divider.setBoxType_(NSBoxSeparator)
                self.document.addSubview_(divider)
            state_action = "미완료로 변경" if item.done else "완료로 표시"
            check = icon_button(
                self.document,
                "checkmark.circle.fill" if item.done else "circle",
                state_action,
                9,
                y,
                self.actions,
                "toggle:",
            )
            check.setAccessibilityLabel_(f"{item.title}, {state_action}")
            check.setContentTintColor_(
                NSColor.secondaryLabelColor() if item.done else NSColor.labelColor()
            )
            confirming = self.deleting == item
            title = button(
                self.document,
                item.title,
                TITLE_X,
                y,
                (width - 134 if confirming else action_x) - TITLE_X,
                self.actions,
                "rename:",
                bordered=False,
            )
            title.setFont_(
                NSFont.systemFontOfSize_(13) if item.done else NSFont.boldSystemFontOfSize_(13)
            )
            title.setAlignment_(NSTextAlignmentLeft)
            title.setToolTip_(item.title)
            title.setAccessibilityLabel_(f"{item.title}, 제목 수정")
            if item.done:
                title.setContentTintColor_(NSColor.secondaryLabelColor())
            title.setTag_(index)
            title.setEnabled_(editable and not self.editor_open and self.deleting is None)
            if confirming:
                cancel = button(
                    self.document,
                    "취소",
                    width - 130,
                    y,
                    49,
                    self.actions,
                    "cancel:",
                    bordered=False,
                )
                remove = button(
                    self.document, "삭제 확인", width - 79, y, 75, self.actions, "delete:"
                )
                cancel.setEnabled_(editable)
            else:
                # 긴 제목을 먼저 읽을 수 있도록 보조 동작은 작은 시스템 아이콘으로 모은다.
                remove = icon_button(
                    self.document, "trash", "삭제", action_x, y, self.actions, "delete:"
                )
                remove.setContentTintColor_(NSColor.secondaryLabelColor())
            for control in (check, remove):
                control.setTag_(index)
                control.setEnabled_(
                    editable and not self.editor_open and (not self.deleting or confirming)
                )
            if confirming:
                check.setEnabled_(False)

    def close(self) -> None:
        """진행 중인 요청이 끝나면 작업 스레드를 정리한다."""
        self.worker.shutdown(wait=False)
