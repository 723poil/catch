"""설정 창에서 연결한 페이지와 변경 알림을 표시한다."""

import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from typing import Literal

from AppKit import (
    NSButton,
    NSNoBorder,
    NSScrollView,
    NSTextAlignmentCenter,
    NSTextField,
    NSView,
)
from Foundation import NSObject

from src.application.notion_links import notion_link
from src.application.notion_watch_desktop import InboxRow, PageRow, WatchClient
from src.presentation.macos.design_system.cards import card
from src.presentation.macos.design_system.controls import button, label, symbol
from src.presentation.macos.design_system.tokens import CARD_PADDING, CARD_WIDTH
from src.presentation.macos.settings.watch_rows import draw_watch_rows
from src.presentation.macos.utils.layout import frame

type Tab = Literal["inbox", "pages"]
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
        progress_label: NSTextField | None = None,
    ) -> None:
        """설정 창의 본문과 아래쪽 조작 영역을 사용한다."""
        self.client, self.open_url = client, open_url
        self.height = viewport + 42
        self.content_height = 0.0
        self.inbox_fields: tuple[str, ...] = ("title", "body", "time")
        self.panel = panel
        self.progress_label = progress_label
        self.width = (
            parent.frame()[1][0] - 2 * CARD_PADDING if panel else CARD_WIDTH + 2 * CARD_PADDING
        )
        self.scroll_width = self.width if panel else self.width - 2 * CARD_PADDING
        self.list_width = self.scroll_width
        self.root = NSView.alloc().initWithFrame_(
            frame(CARD_PADDING if panel else 160, 8, self.width, self.height)
        )
        parent.addSubview_(self.root)
        self.root.setHidden_(True)
        self.actions = WatchActions.alloc().init()
        self.actions.owner = self
        self.reload_button = button(
            self.root, "다시 불러오기", self.width - 120, 10, 110, self.actions, "reload:"
        )
        self.reload_button.setHidden_(panel)
        self.connection = card(self.root, CARD_PADDING, self.height - 66, CARD_WIDTH, 58)
        self.input = NSTextField.alloc().initWithFrame_(frame(16, 16, 426, 26))
        self.input.setPlaceholderString_("Notion 페이지 URL")
        self.connection.addSubview_(self.input)
        self.add_button = button(self.connection, "연결", 450, 16, 86, self.actions, "add:")
        self.scroll = NSScrollView.alloc().initWithFrame_(
            frame(CARD_PADDING, 48, CARD_WIDTH, viewport - 12)
        )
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
        self._mutating = False
        self.interval_seconds: int | None = None
        self.future: Future[tuple[Rows, str | None, int | None]] | None = None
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
        self.interval_seconds = None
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

    @property
    def update_pending(self) -> bool:
        """입력한 페이지 주소와 확인 전 쓰기만 앱 종료에서 보호한다."""
        return self._mutating or bool(self.input.stringValue().strip())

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

        def fetch() -> tuple[Rows, str | None, int | None]:
            """변경 요청을 완료한 뒤 현재 목록을 다시 읽는다."""
            if mutation:
                mutation()
            if tab == "pages":
                return self.client.pages(), None, None
            page = self.client.inbox(False, before)
            return page.items, page.next_cursor, page.interval_seconds

        self.future = self.executor.submit(fetch)
        self._mutating = mutation is not None
        if not background:
            message = "저장 중…" if mutation else "불러오는 중…"
            if self.progress_label is None:
                self.status.setStringValue_(message)
            else:
                # 메뉴바 목록 위에 진행 문구를 겹쳐 그리지 않는다.
                self.status.setStringValue_("")
                self.progress_label.setStringValue_(message)
            self.status.setAlignment_(0)
            self.status.setFrame_(frame(20, 14, 238, 20))
        self.older_button.setEnabled_(False)
        self.newer_button.setEnabled_(False)
        self.reload_button.setEnabled_(False)
        self.add_button.setEnabled_(False)
        self.input.setEnabled_(False)
        if self.pages_empty_icon is not None:
            self.pages_empty_icon.setHidden_(True)

    def tick(self, visible: bool) -> None:
        """완료 결과를 메인 스레드에 반영하고 열린 알림함만 다시 조회한다."""
        if self.future is None:
            if visible and self.tab != "pages" and time.monotonic() >= self.next_refresh:
                self.load(background=True)
            return
        if not self.future.done():
            return
        if self.progress_label is not None:
            self.progress_label.setStringValue_("")
        previous = self.rows
        try:
            rows, next_cursor, interval = self.future.result()
            if self.loaded_tab == self.tab:
                # 이동 실패 시 화면과 이동 이력을 함께 직전 성공 상태로 유지한다.
                self.rows, self.next_cursor = rows, next_cursor
                self.interval_seconds = interval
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
        self._mutating = False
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

    def draw(self) -> None:
        """현재 표시 설정과 행을 네이티브 목록에 반영한다."""
        self.content_height = draw_watch_rows(
            self.scroll,
            self.list_width,
            self.rows,
            self.inbox_fields,
            self.actions,
            self.input,
            self.add_button,
            panel=self.panel,
        )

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
        if not isinstance(row, InboxRow) or self.future is not None:
            return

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
