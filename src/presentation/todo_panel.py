"""메뉴바의 고정된 목록 공간에서 개인 할 일을 관리한다."""

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from uuid import uuid4

from AppKit import (
    NSAlert,
    NSAlertFirstButtonReturn,
    NSAlertSecondButtonReturn,
    NSButton,
    NSNoBorder,
    NSPopUpButton,
    NSScrollView,
    NSTextField,
    NSView,
)
from Foundation import NSObject

from src.application.todos import Todo, TodoList
from src.presentation.native_views import button, frame, label


class TodoDocument(NSView):
    """첫 항목을 스크롤 영역 상단에 고정한다."""

    def isFlipped(self) -> bool:
        """아래로 갈수록 행 좌표가 커지게 한다."""
        return True


class TodoActions(NSObject):
    """버튼이 가리키는 행과 편집 동작을 연결한다."""

    owner: "TodoPanel"

    def add_(self, sender: object) -> None:
        """빈 제목 입력창을 연다."""
        self.owner.edit(None)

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

    def __init__(self, parent: NSView, client: TodoList, width: float) -> None:
        """목록은 내부에서 스크롤하며 헤더와 필터는 고정한다."""
        self.client = client
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="todos")
        self.future: Future[tuple[Todo, ...]] | None = None
        self.pending_write = False
        self.modal = False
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
        self.filter = NSPopUpButton.alloc().initWithFrame_pullsDown_(frame(4, 2, 88, 26), False)
        self.filter.addItemsWithTitles_(["전체", "미완료", "완료"])
        self.filter.setAccessibilityLabel_("할 일 상태 필터")
        self.filter.setTarget_(self.actions)
        self.filter.setAction_("filter:")
        self.root.addSubview_(self.filter)
        self.status = label(self.root, "", 102, 6, width - 200, secondary=True)
        self.add = button(self.root, "할 일 추가", width - 86, 2, 82, self.actions, "add:")

    def resize(self, height: float) -> None:
        """패널에서 실제로 쓸 수 있는 높이만 목록에 배분한다."""
        self.root.setFrameSize_((self.width, height))
        self.scroll.setFrame_(frame(0, 32, self.width, max(1, height - 32)))
        self.draw()

    def load(self, change: Callable[[], None] | None = None) -> None:
        """쓰기 결과가 불명확할 때는 재전송 없이 새 조회로 확인한다."""
        if self.future is not None:
            return

        def request() -> tuple[Todo, ...]:
            """변경이 성공한 뒤 확정된 전체 목록을 반환한다."""
            if change is not None:
                change()
            return self.client.items()

        self.pending_write = change is not None
        self.future = self.worker.submit(request)
        self.status.setStringValue_("저장 중…" if change else "불러오는 중…")
        self.draw()

    def tick(self) -> None:
        """실패하면 마지막 목록을 보존하고 새로고침을 안내한다."""
        if self.future is None or not self.future.done():
            return
        try:
            self.rows = self.future.result()
            self.failed = False
            self.status.setStringValue_("")
        except Exception:
            self.failed = True
            self.status.setStringValue_("목록을 확인하려면 새로고침하세요.")
        self.future = None
        self.pending_write = False
        self.draw()

    def save(self, item: Todo) -> None:
        """편집을 반영한 후 같은 필터로 목록을 불러온다."""
        self.load(lambda: self.client.save(item))

    def edit(self, item: Todo | None) -> None:
        """제목을 입력하고 확인했을 때만 저장한다."""
        alert = NSAlert.alloc().init()
        alert.setMessageText_("할 일 추가" if item is None else "할 일 수정")
        field = NSTextField.textFieldWithString_(item.title if item else "")
        field.setPlaceholderString_("할 일 제목")
        field.setFrame_(frame(0, 0, 300, 26))
        alert.setAccessoryView_(field)
        alert.addButtonWithTitle_("추가" if item is None else "저장")
        alert.addButtonWithTitle_("취소")
        alert.window().setInitialFirstResponder_(field)
        self.modal = True
        try:
            while alert.runModal() == NSAlertFirstButtonReturn:
                title = field.stringValue().strip()
                try:
                    value = replace(item, title=title) if item else Todo(uuid4(), title, False, 0)
                except ValueError as error:
                    alert.setInformativeText_(str(error))
                    continue
                if item is None and self.filter.indexOfSelectedItem() == 2:
                    self.filter.selectItemAtIndex_(1)
                self.save(value)
                break
        finally:
            self.modal = False

    def delete(self, item: Todo) -> None:
        """제목을 보고 실제 삭제를 확인한다."""
        alert = NSAlert.alloc().init()
        alert.setMessageText_("할 일을 삭제할까요?")
        alert.setInformativeText_(item.title)
        alert.addButtonWithTitle_("취소")
        alert.addButtonWithTitle_("삭제")
        self.modal = True
        try:
            if alert.runModal() == NSAlertSecondButtonReturn:
                self.load(lambda: self.client.remove(item.id, item.revision))
        finally:
            self.modal = False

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
        height = max(self.scroll.contentView().bounds()[1][1], len(rows) * 32)
        width = self.width - 18
        self.document.setFrameSize_((width, height))
        editable = self.future is None and not self.failed
        self.add.setEnabled_(editable)
        if not rows and editable:
            message = ("할 일이 없습니다.", "미완료 할 일이 없습니다.", "완료한 할 일이 없습니다.")[
                selection
            ]
            label(self.document, message, 12, 8, width - 20, secondary=True)
        for position, (index, item) in enumerate(rows):
            y = position * 32
            check = NSButton.checkboxWithTitle_target_action_(item.title, self.actions, "toggle:")
            check.setFrame_(frame(8, y, width - 122, 28))
            check.setState_(item.done)
            check.setToolTip_(item.title)
            self.document.addSubview_(check)
            rename = button(self.document, "수정", width - 112, y, 52, self.actions, "rename:")
            remove = button(self.document, "삭제", width - 56, y, 52, self.actions, "delete:")
            for control in (check, rename, remove):
                control.setTag_(index)
                control.setEnabled_(editable)

    def close(self) -> None:
        """진행 중인 요청이 끝나면 작업 스레드를 정리한다."""
        self.worker.shutdown(wait=False)
