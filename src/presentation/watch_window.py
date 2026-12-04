"""감시 페이지와 변경 알림을 표시하는 macOS 창이다."""

import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from enum import Enum
from functools import partial
from typing import Literal

from AppKit import NSApplication, NSButton, NSFont, NSNoBorder, NSScrollView, NSTextField, NSView
from Foundation import NSObject

from src.application.notion_links import notion_link
from src.application.notion_watch_desktop import InboxRow, PageRow, WatchClient
from src.domain.work_dates import SEOUL
from src.presentation.glass_panel import auxiliary_window
from src.presentation.native_views import (
    button,
    card,
    frame,
    glass_container,
    icon_button,
    label,
    symbol,
)
from src.presentation.preferences_sidebar import NavigationSidebar

type Tab = Literal["inbox", "archive", "pages"]
type Rows = tuple[PageRow | InboxRow, ...]


class WatchPage(Enum):
    """사이드바와 본문 제목에 같은 이름과 시스템 아이콘을 쓴다."""

    INBOX = ("알림함", "tray")
    ARCHIVE = ("보관함", "archivebox")
    PAGES = ("감시 페이지", "doc.on.doc")

    def __init__(self, title: str, icon: str) -> None:
        """공통 탐색 셀에서 읽을 표시 정보를 지정한다."""
        self.title = title
        self.icon = icon


class WatchActions(NSObject):
    """네이티브 선택자에서 현재 창으로 조작을 전달한다."""

    owner: "WatchWindow"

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

    def settings_(self, sender: object) -> None:
        """앱 설정 창을 연다."""
        self.owner.settings()


class WatchWindow:
    """서버 응답만 표시하며 행 변경은 한 번에 하나씩 진행한다."""

    def __init__(
        self, client: WatchClient, open_url: Callable[[str], None], settings: Callable[[], None]
    ) -> None:
        """창과 단일 작업자를 만들고 사용자가 열 때 처음 조회한다."""
        self.client, self.open_url, self.settings = client, open_url, settings
        self.window = auxiliary_window("Catch 알림함", 856, 520)
        shell = NSView.alloc().initWithFrame_(frame(0, 0, 856, 520))
        self.window.setContentView_(glass_container(shell, 856, 520))
        self.root = NSView.alloc().initWithFrame_(frame(152, 0, 704, 520))
        shell.addSubview_(self.root)
        self.actions = WatchActions.alloc().init()
        self.actions.owner = self
        self.navigation = NavigationSidebar(shell, 350, 112, tuple(WatchPage), self._navigate)
        icon_button(shell, "gearshape", "설정 열기", 12, 12, self.actions, "settings:")
        self.heading = label(self.root, "알림함", 20, 466, 400, size=20, bold=True)
        self.heading.setFrame_(frame(20, 466, 400, 30))
        self.reload_button = icon_button(
            self.root, "arrow.clockwise", "새로고침", 650, 466, self.actions, "reload:"
        )
        self.input = NSTextField.alloc().initWithFrame_(frame(20, 410, 568, 26))
        self.input.setPlaceholderString_("Notion 페이지 URL")
        self.root.addSubview_(self.input)
        self.add_button = button(self.root, "추가", 594, 410, 104, self.actions, "add:")
        self.scroll = NSScrollView.alloc().initWithFrame_(frame(16, 40, 672, 360))
        self.scroll.setHasVerticalScroller_(True)
        self.scroll.setDrawsBackground_(False)
        self.scroll.setBorderType_(NSNoBorder)
        self.scroll.setAutohidesScrollers_(True)
        self.root.addSubview_(self.scroll)
        self.status = label(self.root, "", 20, 12, 440, secondary=True)
        self.newer_button = button(self.root, "최근 알림", 470, 8, 110, self.actions, "newer:")
        self.older_button = button(self.root, "이전 알림", 586, 8, 110, self.actions, "older:")
        self.empty_icon = symbol(self.root, "tray", 330, 252)
        self.empty_icon.setFrame_(frame(324, 250, 40, 40))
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

    def _navigate(self, index: int) -> None:
        """키보드와 마우스 선택을 같은 전환 경로로 연결한다."""
        tabs: tuple[Tab, ...] = ("inbox", "archive", "pages")
        if tabs[index] != self.tab:
            self.show(tabs[index])

    def show(self, tab: Tab = "inbox") -> None:
        """열린 창을 재사용하고 다른 목록의 행은 즉시 지운다."""
        if tab != self.tab:
            self.cursors = (None,)
            self.next_cursor = None
        self.tab = tab
        page = WatchPage[tab.upper()]
        self.navigation.select(page)
        self.heading.setStringValue_(page.title)
        pages = tab == "pages"
        self.older_button.setHidden_(pages)
        self.newer_button.setHidden_(pages)
        self.input.setHidden_(not pages)
        self.add_button.setHidden_(not pages)
        self.scroll.setFrame_(frame(16, 40, 672, 360 if pages else 400))
        self.rows = ()
        self.draw()
        self.load()
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self.window.makeKeyAndOrderFront_(None)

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
        self.status.setFrame_(frame(20, 12, 440, 20))

    def tick(self) -> None:
        """완료 결과를 메인 스레드에 반영하고 열린 알림함만 다시 조회한다."""
        if self.future is None:
            if (
                self.window.isVisible()
                and self.tab != "pages"
                and time.monotonic() >= self.next_refresh
            ):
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
                else "등록된 페이지가 없습니다."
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
            "등록된 페이지가 없습니다.",
        }:
            self.empty_icon.setHidden_(False)
            self.status.setAlignment_(1)
            self.status.setFrame_(frame(16, 218, 658, 23))
            if self.tab == "archive":
                self.status.setStringValue_("보관한 알림이 없습니다.")
        if self.loaded_tab != self.tab:
            self.rows = ()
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
                height = 84.0
                if context:
                    detail = NSTextField.wrappingLabelWithString_(context)
                    detail.setFont_(NSFont.systemFontOfSize_(12))
                    # 현재 너비로 실제 줄바꿈 높이를 측정해 모든 변경 내용을 본문에 표시한다.
                    measured = detail.cell().cellSizeForBounds_(frame(0, 0, 635, 10000))[1]
                    detail.setFrame_(frame(0, 0, 635, measured))
                    height += measured + 4
            layout.append((row, detail, height))
        height = max(self.scroll.frame()[1][1], sum(item[2] for item in layout))
        doc = NSView.alloc().initWithFrame_(frame(0, 0, 666, height))
        self.scroll.setDocumentView_(doc)
        top = height
        for index, (row, detail, row_height) in enumerate(layout):
            card(doc, 0, top - row_height + 3, 662, row_height - 6)
            if isinstance(row, PageRow):
                label(doc, row.url, 8, top - 30, 536).setToolTip_(row.url)
                name = "감시 해제"
            else:
                label(doc, row.title, 10, top - 28, 420, bold=not row.read)
                page = row.body.partition("\n")[0]
                label(doc, page, 10, top - 51, 635, bold=True).setToolTip_(page)
                if detail is not None:
                    detail_height = detail.frame()[1][1]
                    detail.setFrame_(frame(10, top - 55 - detail_height, 635, detail_height))
                    doc.addSubview_(detail)
                label(
                    doc,
                    datetime.fromisoformat(row.occurred_at)
                    .astimezone(SEOUL)
                    .strftime("%Y.%m.%d %H:%M"),
                    10,
                    top - row_height + 8,
                    635,
                    size=11,
                    secondary=True,
                )
                # 본문 전체를 하나의 원본 링크로 두고 상태 버튼을 그 위에 배치한다.
                link = button(
                    doc, "", 0, top - row_height, 658, self.actions, "open:", bordered=False
                )
                link.setFrame_(frame(0, top - row_height, 658, row_height))
                link.setTransparent_(True)
                link.setTag_(index)
                link.setAccessibilityLabel_(f"{row.title}, {page} 원본 열기")
                link.setToolTip_(row.body)
                button(
                    doc,
                    "안 읽음으로" if row.read else "읽음으로",
                    442,
                    top - 30,
                    108,
                    self.actions,
                    "toggle:",
                ).setTag_(index)
                name = "복원" if row.archived else "보관"
            button(doc, name, 553, top - 30, 104, self.actions, "move:").setTag_(index)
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
        self.window.close()
