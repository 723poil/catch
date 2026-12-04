"""설정 창에서 연결한 페이지와 변경 알림을 표시한다."""

import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from functools import partial
from math import ceil
from typing import Literal

from AppKit import (
    NSBox,
    NSBoxSeparator,
    NSButton,
    NSColor,
    NSFont,
    NSNoBorder,
    NSScrollView,
    NSTextAlignmentCenter,
    NSTextField,
    NSView,
)
from Foundation import NSObject

from src.application.notion_links import notion_link
from src.application.notion_watch_desktop import InboxRow, PageRow, WatchClient
from src.domain.work_dates import SEOUL
from src.presentation.native_views import (
    button,
    card,
    frame,
    icon_button,
    label,
    symbol,
)

type Tab = Literal["inbox", "pages"]
type Rows = tuple[PageRow | InboxRow, ...]


def _wrapped(
    value: str, width: float, *, size: float, bold: bool = False, secondary: bool = False
) -> NSTextField:
    """실제 표시 폭에서 줄바꿈한 높이를 올림해 마지막 줄까지 확보한다."""
    field = NSTextField.wrappingLabelWithString_(value)
    field.setFont_(NSFont.boldSystemFontOfSize_(size) if bold else NSFont.systemFontOfSize_(size))
    field.setTextColor_(NSColor.secondaryLabelColor() if secondary else NSColor.labelColor())
    height = ceil(field.cell().cellSizeForBounds_(frame(0, 0, width, 10000))[1])
    field.setFrame_(frame(0, 0, width, height))
    return field


class WatchActions(NSObject):
    """네이티브 선택자에서 현재 창으로 조작을 전달한다."""

    owner: "WatchSettingsView"

    def reload_(self, sender: object) -> None:
        """저장된 현재 목록을 다시 읽는다."""
        self.owner.load()

    def older_(self, sender: object) -> None:
        """현재 커서보다 이전의 알림을 표시한다."""
        self.owner.older()

    def newer_(self, sender: object) -> None:
        """직전에 본 더 최근 페이지를 다시 읽는다."""
        self.owner.newer()

    def add_(self, sender: object) -> None:
        """입력한 감시 주소를 저장한다."""
        self.owner.add()

    def open_(self, sender: NSButton) -> None:
        """원본을 열고 읽음으로 바꾼다."""
        self.owner.open_row(sender.tag())

    def toggle_(self, sender: NSButton) -> None:
        """선택한 행의 읽음 상태를 전환한다."""
        self.owner.toggle_read(sender.tag())

    def move_(self, sender: NSButton) -> None:
        """감시를 해제하거나 알림 보관 상태를 전환한다."""
        self.owner.move(sender.tag())


class WatchSettingsView:
    """서버 응답만 표시하며 행 변경은 한 번에 하나씩 진행한다."""

    def __init__(
        self,
        parent: NSView,
        viewport: float,
        client: WatchClient,
        open_url: Callable[[str], None],
        *,
        panel: bool = False,
    ) -> None:
        """설정 창의 본문과 아래쪽 조작 영역을 사용한다."""
        self.client, self.open_url = client, open_url
        self.height = viewport + 42
        self.content_height = 0.0
        self.inbox_fields: tuple[str, ...] = ("title", "body", "time")
        self.panel = panel
        self.width = parent.frame()[1][0] - 32 if panel else 584.0
        self.scroll_width = self.width if panel else self.width - 32
        self.list_width = self.scroll_width
        self.root = NSView.alloc().initWithFrame_(
            frame(16 if panel else 160, 8, self.width, self.height)
        )
        parent.addSubview_(self.root)
        self.root.setHidden_(True)
        self.actions = WatchActions.alloc().init()
        self.actions.owner = self
        self.reload_button = button(
            self.root, "다시 불러오기", self.width - 120, 10, 110, self.actions, "reload:"
        )
        self.reload_button.setHidden_(panel)
        self.connection = card(self.root, 16, self.height - 66, 552, 58)
        self.input = NSTextField.alloc().initWithFrame_(frame(16, 16, 426, 26))
        self.input.setPlaceholderString_("Notion 페이지 URL")
        self.connection.addSubview_(self.input)
        self.add_button = button(self.connection, "연결", 450, 16, 86, self.actions, "add:")
        self.scroll = NSScrollView.alloc().initWithFrame_(frame(16, 48, 552, viewport - 12))
        self.scroll.setHasVerticalScroller_(True)
        self.scroll.setDrawsBackground_(False)
        self.scroll.setBorderType_(NSNoBorder)
        self.scroll.setAutohidesScrollers_(True)
        self.root.addSubview_(self.scroll)
        self.status = label(self.root, "", 20, 14, 238, secondary=True)
        self.newer_button = button(
            self.root,
            "최근 알림",
            self.width - (194 if panel else 317),
            10,
            90,
            self.actions,
            "newer:",
        )
        self.older_button = button(
            self.root,
            "이전 알림",
            self.width - (100 if panel else 223),
            10,
            90,
            self.actions,
            "older:",
        )
        self.pages_empty_icon = None if panel else symbol(self.root, "tray", 272, self.height / 2)
        if self.pages_empty_icon is not None:
            self.pages_empty_icon.setFrame_(frame(self.width / 2 - 20, self.height / 2, 40, 40))
            self.pages_empty_icon.setHidden_(True)
        self.cursors: tuple[str | None, ...] = (None,)
        self.requested_cursors: tuple[str | None, ...] = self.cursors
        self.next_cursor: str | None = None
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="watch-ui")
        self.future: Future[tuple[Rows, str | None]] | None = None
        self.tab: Tab = "inbox"
        self.loaded_tab: Tab = self.tab
        self.rows: Rows = ()
        self.next_refresh = 0.0
        self.clear_input = False

    def show(self, tab: Tab = "inbox") -> None:
        """열린 창을 재사용하고 다른 목록의 행은 즉시 지운다."""
        if tab != self.tab:
            self.cursors = (None,)
            self.next_cursor = None
            self.rows = ()
            self.draw()
        self.tab = tab
        pages = tab == "pages"
        self.older_button.setHidden_(pages or self.next_cursor is None)
        self.newer_button.setHidden_(pages or len(self.cursors) == 1)
        self.connection.setHidden_(not pages)
        self.scroll.setFrame_(
            frame(
                0 if self.panel else 16, 50, self.scroll_width, self.height - (124 if pages else 58)
            )
        )
        if self.panel:
            self.scroll.setFrame_(
                frame(0, self.footer_height, self.width, max(1, self.height - self.footer_height))
            )
        self.root.setHidden_(False)
        self.load()

    @property
    def footer_height(self) -> float:
        """이전 목록이나 오류 안내가 있을 때만 조작 영역의 높이를 확보한다."""
        error = self.future is None and self.rows and self.status.stringValue()
        return 38.0 if self.next_cursor or len(self.cursors) > 1 or error else 4.0

    def resize_panel(self, height: float) -> None:
        """알림 수에 맞춰 목록 높이를 바꾸고 위쪽 카드의 정렬을 유지한다."""
        if height == self.height and self.scroll.frame()[0][1] == self.footer_height:
            return
        self.height = height
        self.root.setFrameSize_((self.width, height))
        self.scroll.setFrame_(
            frame(0, self.footer_height, self.width, max(1, height - self.footer_height))
        )
        if self.status.stringValue() == "알림이 없습니다.":
            self._center_empty_message()
        self.draw()

    def _center_empty_message(self) -> None:
        """표시 문장과 레이블을 모두 목록 영역의 중앙에 맞춘다."""
        (x, y), (width, height) = self.scroll.frame()
        line_height = self.status.fittingSize()[1]
        self.status.setAlignment_(NSTextAlignmentCenter)
        self.status.setFrame_(frame(x, y + (height - line_height) / 2, width, line_height))

    def older(self) -> None:
        """서버가 준 커서가 있을 때만 한 페이지 더 읽는다."""
        if self.next_cursor is not None:
            self.load(cursors=(*self.cursors, self.next_cursor))

    def newer(self) -> None:
        """이전 조회의 기준만 보존하여 최근 방향으로 이동한다."""
        if len(self.cursors) > 1:
            self.load(cursors=self.cursors[:-1])

    def load(
        self,
        mutation: Callable[[], None] | None = None,
        *,
        cursors: tuple[str | None, ...] | None = None,
        background: bool = False,
    ) -> None:
        """쓰기와 그 뒤의 조회를 같은 작업자에서 순서대로 실행한다."""
        if self.future is not None:
            return
        tab = self.loaded_tab = self.tab

        self.requested_cursors = self.cursors if cursors is None else cursors
        before = self.requested_cursors[-1]

        def fetch() -> tuple[Rows, str | None]:
            """변경 요청을 완료한 뒤 현재 목록을 다시 읽는다."""
            if mutation:
                mutation()
            if tab == "pages":
                return self.client.pages(), None
            page = self.client.inbox(False, before)
            return page.items, page.next_cursor

        self.future = self.executor.submit(fetch)
        if not background:
            self.status.setStringValue_("저장 중…" if mutation else "불러오는 중…")
        self.older_button.setEnabled_(False)
        self.newer_button.setEnabled_(False)
        self.reload_button.setEnabled_(False)
        self.add_button.setEnabled_(False)
        self.input.setEnabled_(False)
        if self.pages_empty_icon is not None:
            self.pages_empty_icon.setHidden_(True)
        if not background:
            self.status.setAlignment_(0)
            self.status.setFrame_(frame(20, 14, 238, 20))

    def tick(self, visible: bool) -> None:
        """완료 결과를 메인 스레드에 반영하고 열린 알림함만 다시 조회한다."""
        if self.future is None:
            if visible and self.tab != "pages" and time.monotonic() >= self.next_refresh:
                self.load(background=True)
            return
        if not self.future.done():
            return
        previous = self.rows
        try:
            rows, next_cursor = self.future.result()
            if self.loaded_tab == self.tab:
                # 이동 실패 시 화면과 이동 이력을 함께 직전 성공 상태로 유지한다.
                self.rows, self.next_cursor = rows, next_cursor
                self.cursors = self.requested_cursors
            self.status.setStringValue_(
                ""
                if self.rows
                else "연결한 페이지가 없습니다."
                if self.tab == "pages"
                else "알림이 없습니다."
            )
            if self.clear_input:
                self.input.setStringValue_("")
        except (ValueError, RuntimeError, OSError) as error:
            self.status.setStringValue_(str(error))
        self.clear_input = False
        self.future = None
        self.next_refresh = time.monotonic() + 15
        self.input.setEnabled_(True)
        self.add_button.setEnabled_(True)
        self.reload_button.setEnabled_(True)
        self.older_button.setEnabled_(self.next_cursor is not None)
        self.newer_button.setEnabled_(len(self.cursors) > 1)
        self.older_button.setHidden_(self.next_cursor is None)
        self.newer_button.setHidden_(len(self.cursors) == 1)
        if not self.rows and self.status.stringValue() in {
            "알림이 없습니다.",
            "연결한 페이지가 없습니다.",
        }:
            if self.pages_empty_icon is None:
                self._center_empty_message()
            else:
                self.pages_empty_icon.setHidden_(False)
                self.status.setAlignment_(NSTextAlignmentCenter)
                self.status.setFrame_(frame(0, self.height / 2 - 27, self.width, 23))
        if self.loaded_tab != self.tab:
            self.rows = ()
            if visible:
                self.load()
        if previous != self.rows:
            self.draw()

    def set_inbox_fields(self, fields: tuple[str, ...]) -> None:
        """저장된 표시 순서가 바뀌면 이미 받은 자료로 화면만 다시 그린다."""
        if self.inbox_fields != fields:
            self.inbox_fields = fields
            self.draw()

    def _inbox_lines(self, row: InboxRow) -> list[NSTextField]:
        """선택한 항목만 순서대로 만들고 첫 줄 양옆의 조작 공간을 비운다."""
        lines: list[NSTextField] = []
        for key in self.inbox_fields:
            width = self.list_width - (88 if not lines else 56)
            if key == "title" and row.title:
                field = _wrapped(row.title, width, size=13, bold=not row.read)
            elif key == "body" and row.body:
                field = _wrapped(row.body, width, size=12)
            elif key == "time":
                stamp = datetime.fromisoformat(row.occurred_at).astimezone(SEOUL)
                pattern = "%H:%M" if stamp.date() == datetime.now(SEOUL).date() else "%m.%d %H:%M"
                field = _wrapped(stamp.strftime(pattern), width, size=11, secondary=True)
                field.setToolTip_(stamp.strftime("%Y.%m.%d %H:%M"))
            else:
                continue
            lines.append(field)
        return lines

    def draw(self) -> None:
        """알림 원본과 상태 변경 버튼을 각 행의 실제 식별자에 연결한다."""
        width = self.list_width
        layout: list[tuple[PageRow | InboxRow, list[NSTextField], float]] = []
        for row in self.rows:
            if isinstance(row, InboxRow):
                lines = self._inbox_lines(row)
                content = sum(line.frame()[1][1] for line in lines) + 4 * max(0, len(lines) - 1)
                # 표시 항목을 모두 숨겨도 원본 열기와 읽음 전환은 계속 제공한다.
                layout.append((row, lines, max(34, 16 + content)))
            else:
                layout.append((row, [], 46))
        self.content_height = sum(item[2] for item in layout)
        height = max(self.scroll.frame()[1][1], self.content_height)
        doc = NSView.alloc().initWithFrame_(frame(0, 0, width, height))
        self.scroll.setDocumentView_(doc)
        top = height
        if layout:
            card(doc, 0, height - self.content_height, width, self.content_height, glass=self.panel)
        for index, (row, contents, row_height) in enumerate(layout):
            bottom = top - row_height
            if isinstance(row, PageRow):
                # 입력 카드의 실제 좌표를 사용해 안쪽 여백과 버튼 위치까지 일치시킨다.
                field_x = self.input.convertRect_toView_(self.input.bounds(), doc)[0][0]
                (action_x, _), (action_width, _) = self.add_button.convertRect_toView_(
                    self.add_button.bounds(), doc
                )
                label(doc, row.url, field_x, bottom + 13, action_x - field_x - 8).setToolTip_(
                    row.url
                )
                button(
                    doc, "연결 해제", action_x, bottom + 9, action_width, self.actions, "move:"
                ).setTag_(index)
            else:
                if index:
                    divider = NSBox.alloc().initWithFrame_(frame(16, top - 1, width - 32, 1))
                    divider.setBoxType_(NSBoxSeparator)
                    doc.addSubview_(divider)
                image = symbol(doc, "bell", 14, top - 27)
                image.setContentTintColor_(
                    NSColor.secondaryLabelColor() if row.read else NSColor.labelColor()
                )
                cursor = top - 8
                for field in contents:
                    fw, fh = field.frame()[1]
                    field.setFrame_(frame(40, cursor - fh, fw, fh))
                    doc.addSubview_(field)
                    cursor -= fh + 4
                # 알림마다 같은 경로로 원문을 열고 읽음 상태를 변경한다.
                link = button(doc, "", 0, bottom, width, self.actions, "open:", bordered=False)
                link.setFrame_(frame(0, bottom, width, row_height))
                link.setTransparent_(True)
                link.setTag_(index)
                open_label = (
                    f"{row.title} 원본 열기"
                    if "title" in self.inbox_fields and row.title
                    else "알림 원본 열기"
                )
                link.setAccessibilityLabel_(open_label)
                link.setToolTip_(open_label)
                icon_button(
                    doc,
                    "envelope" if row.read else "envelope.open",
                    "안 읽음으로" if row.read else "읽음으로",
                    width - 42,
                    top - 30,
                    self.actions,
                    "toggle:",
                ).setTag_(index)
            top = bottom
        doc.scrollPoint_((0, max(0, height - self.scroll.frame()[1][1])))

    def add(self) -> None:
        """감시할 주소는 사용자가 입력한 원래 주소로 등록한다."""
        url = self.input.stringValue().strip()
        if notion_link(url) is None:
            self.status.setStringValue_("Notion 페이지 URL을 입력하세요.")
            return
        self.clear_input = True
        self.load(partial(self.client.add, url))

    def open_row(self, index: int) -> None:
        """검증된 원본을 연 뒤 읽음 상태를 저장한다."""
        row = self.rows[index]
        if isinstance(row, InboxRow) and self.future is None:
            if (url := notion_link(row.url)) is None:
                self.status.setStringValue_("원본 페이지 주소를 확인하세요.")
                return
            self.open_url(url)
            if not row.read:
                self.load(partial(self.client.update, row.id, read=True))

    def mark_all_read(self) -> None:
        """받은 알림을 일괄 처리하고 현재 페이지에서 확정 결과를 읽는다."""
        if self.tab == "inbox":
            self.load(self.client.mark_all_read)

    def toggle_read(self, index: int) -> None:
        """선택한 알림의 읽음 상태를 전환한다."""
        row = self.rows[index]
        if isinstance(row, InboxRow):
            self.load(partial(self.client.update, row.id, read=not row.read))

    def move(self, index: int) -> None:
        """선택한 페이지 감시를 끄거나 알림을 보관하고 복원한다."""
        row = self.rows[index]
        if isinstance(row, PageRow):
            self.load(partial(self.client.remove, row.id))

    def close(self) -> None:
        """이미 시작한 변경을 마치고 작업자를 정리한다."""
        self.executor.shutdown(wait=True)
