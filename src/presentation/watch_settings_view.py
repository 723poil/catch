"""설정 창에서 연결한 페이지와 변경 알림을 표시한다."""

import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from functools import partial
from typing import Literal

from AppKit import (
    NSBox,
    NSBoxSeparator,
    NSButton,
    NSColor,
    NSFont,
    NSNoBorder,
    NSScrollView,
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

type Tab = Literal["inbox", "archive", "pages"]
type Rows = tuple[PageRow | InboxRow, ...]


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
        self.panel = panel
        self.width = parent.frame()[1][0] - 32 if panel else 584.0
        self.scroll_width = self.width if panel else self.width - 32
        self.list_width = self.scroll_width if panel else self.scroll_width - 20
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
        self.empty_icon = symbol(self.root, "tray", 272, self.height / 2)
        self.empty_icon.setFrame_(frame(self.width / 2 - 20, self.height / 2, 40, 40))
        self.empty_icon.setHidden_(True)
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
            self.scroll.setFrame_(frame(0, 38, self.width, max(1, self.height - 38)))
        self.root.setHidden_(False)
        self.load()

    def resize_panel(self, height: float) -> None:
        """알림 수에 맞춰 목록 높이를 바꾸고 위쪽 카드의 정렬을 유지한다."""
        if height == self.height:
            return
        self.height = height
        self.root.setFrameSize_((self.width, height))
        self.scroll.setFrame_(frame(0, 38, self.width, max(1, height - 38)))
        self.empty_icon.setFrame_(frame(14, height / 2 - 9, 18, 18))
        if not self.empty_icon.isHidden():
            self.status.setAlignment_(0)
            self.status.setFrame_(frame(42, height / 2 - 10, self.width - 58, 20))
        self.draw()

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
            page = self.client.inbox(tab == "archive", before)
            return page.items, page.next_cursor

        self.future = self.executor.submit(fetch)
        self.status.setStringValue_("저장 중…" if mutation else "불러오는 중…")
        self.older_button.setEnabled_(False)
        self.newer_button.setEnabled_(False)
        self.reload_button.setEnabled_(False)
        self.add_button.setEnabled_(False)
        self.input.setEnabled_(False)
        self.empty_icon.setHidden_(True)
        self.status.setAlignment_(0)
        self.status.setFrame_(frame(20, 14, 238, 20))

    def tick(self, visible: bool) -> None:
        """완료 결과를 메인 스레드에 반영하고 열린 알림함만 다시 조회한다."""
        if self.future is None:
            if visible and self.tab != "pages" and time.monotonic() >= self.next_refresh:
                self.load()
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
            self.empty_icon.setHidden_(False)
            self.status.setAlignment_(1)
            self.status.setFrame_(frame(0, self.height / 2 - 27, self.width, 23))
            if self.panel:
                self.empty_icon.setFrame_(frame(14, self.height / 2 - 9, 18, 18))
                self.status.setAlignment_(0)
                self.status.setFrame_(frame(42, self.height / 2 - 10, self.width - 58, 20))
            if self.tab == "archive":
                self.status.setStringValue_("보관한 알림이 없습니다.")
        if self.loaded_tab != self.tab:
            self.rows = ()
            if visible:
                self.load()
        if previous != self.rows:
            self.draw()

    def draw(self) -> None:
        """알림 원본과 상태 변경 버튼을 각 행의 실제 식별자에 연결한다."""
        layout: list[tuple[PageRow | InboxRow, NSTextField | None, float]] = []
        for row in self.rows:
            detail: NSTextField | None = None
            height = 46.0
            if isinstance(row, InboxRow):
                context = row.body.partition("\n")[2]
                height = 62.0
                if context:
                    detail = NSTextField.wrappingLabelWithString_(context)
                    detail.setFont_(NSFont.systemFontOfSize_(12))
                    # 현재 너비로 실제 줄바꿈 높이를 측정해 모든 변경 내용을 본문에 표시한다.
                    measured = detail.cell().cellSizeForBounds_(
                        frame(0, 0, self.list_width - 116, 10000)
                    )[1]
                    detail.setFrame_(frame(0, 0, self.list_width - 116, measured))
                    height += measured + 4
            layout.append((row, detail, height))
        self.content_height = sum(item[2] for item in layout)
        height = max(self.scroll.frame()[1][1], self.content_height)
        doc = NSView.alloc().initWithFrame_(frame(0, 0, self.list_width, height))
        self.scroll.setDocumentView_(doc)
        top = height
        if self.panel and layout:
            card(
                doc,
                0,
                height - self.content_height,
                self.list_width,
                self.content_height,
                glass=True,
            )
        for index, (row, detail, row_height) in enumerate(layout):
            if isinstance(row, PageRow):
                card(doc, 0, top - row_height + 3, self.list_width - 4, row_height - 6)
                label(doc, row.url, 8, top - 30, 407).setToolTip_(row.url)
                name = "연결 해제"
            else:
                if index:
                    divider = NSBox.alloc().initWithFrame_(
                        frame(44, top - 1, self.list_width - 58, 1)
                    )
                    divider.setBoxType_(NSBoxSeparator)
                    doc.addSubview_(divider)
                image = symbol(doc, "at" if "멘션" in row.title else "doc.text", 14, top - 31)
                if not row.read:
                    image.setContentTintColor_(NSColor.controlAccentColor())
                page = row.body.partition("\n")[0]
                label(
                    doc, page, 43, top - 30, self.list_width - 170, size=14, bold=not row.read
                ).setToolTip_(page)
                label(
                    doc, row.title, 43, top - 52, self.list_width - 122, size=12, secondary=True
                ).setToolTip_(row.title)
                stamp = datetime.fromisoformat(row.occurred_at).astimezone(SEOUL)
                date_format = (
                    "%H:%M" if stamp.date() == datetime.now(SEOUL).date() else "%m.%d %H:%M"
                )
                clock = label(
                    doc,
                    stamp.strftime(date_format),
                    self.list_width - 116,
                    top - 29,
                    101,
                    size=11,
                    secondary=True,
                )
                clock.setAlignment_(2)
                clock.setToolTip_(stamp.strftime("%Y.%m.%d %H:%M"))
                if detail is not None:
                    detail_height = detail.frame()[1][1]
                    detail.setFrame_(
                        frame(43, top - 52 - detail_height, self.list_width - 116, detail_height)
                    )
                    doc.addSubview_(detail)
                # 본문 전체를 하나의 원본 링크로 두고 상태 버튼을 그 위에 배치한다.
                link = button(
                    doc,
                    "",
                    0,
                    top - row_height,
                    self.list_width - 4,
                    self.actions,
                    "open:",
                    bordered=False,
                )
                link.setFrame_(frame(0, top - row_height, self.list_width - 4, row_height))
                link.setTransparent_(True)
                link.setTag_(index)
                link.setAccessibilityLabel_(f"{row.title}, {page} 원본 열기")
                link.setToolTip_(row.body)
                icon_button(
                    doc,
                    "envelope" if row.read else "envelope.open",
                    "안 읽음으로" if row.read else "읽음으로",
                    self.list_width - 73,
                    top - row_height + 5,
                    self.actions,
                    "toggle:",
                ).setTag_(index)
                name = "복원" if row.archived else "보관"
            if isinstance(row, PageRow):
                button(doc, name, 423, top - 30, 104, self.actions, "move:").setTag_(index)
            else:
                icon_button(
                    doc,
                    "arrow.uturn.backward" if row.archived else "archivebox",
                    name,
                    self.list_width - 40,
                    top - row_height + 5,
                    self.actions,
                    "move:",
                ).setTag_(index)
            top -= row_height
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
        else:
            self.load(partial(self.client.update, row.id, archived=not row.archived))

    def close(self) -> None:
        """이미 시작한 변경을 마치고 작업자를 정리한다."""
        self.executor.shutdown(wait=True)
