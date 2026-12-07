"""연결 페이지와 알림을 측정하고 네이티브 스크롤 문서에 배치한다."""

from bisect import bisect_right
from datetime import datetime

from AppKit import (
    NSButton,
    NSColor,
    NSProgressIndicator,
    NSProgressIndicatorStyleSpinning,
    NSScrollView,
    NSTextField,
    NSView,
)
from Foundation import NSObject

from src.application.notion_watch import (
    ASSIGNMENT,
    BODY_MENTION,
    COMMENT_MENTION,
    PAGE_UPDATE,
    PROPERTY_MENTION,
    TABLE_MENTION,
)
from src.application.notion_watch_desktop import InboxRow, PageRow
from src.domain.work_dates import SEOUL
from src.presentation.macos.design_system.cards import card
from src.presentation.macos.design_system.controls import (
    button,
    icon_button,
    label,
    separator,
    symbol,
    wrapped_label,
)
from src.presentation.macos.design_system.tokens import (
    CARD_PADDING,
    LIST_METADATA_SIZE,
    LIST_TITLE_SIZE,
    LIST_TITLE_X,
)
from src.presentation.macos.utils.layout import frame

_LOADING_HEIGHT = 28.0
_LINE_GAP = 4.0
_SYMBOLS = {
    COMMENT_MENTION: "bubble.left",
    BODY_MENTION: "doc.text",
    TABLE_MENTION: "tablecells",
    PROPERTY_MENTION: "tag",
    PAGE_UPDATE: "pencil",
    ASSIGNMENT: "person",
}
_LEGACY_TITLES = {
    "💬 댓글 멘션": COMMENT_MENTION,
    "📄 본문 멘션": BODY_MENTION,
    "▦ 표 멘션": TABLE_MENTION,
    "🏷️ 페이지 속성 멘션": PROPERTY_MENTION,
    "✏️ 페이지 업데이트": PAGE_UPDATE,
    "👤 담당자 지정": ASSIGNMENT,
}


def _inbox_lines(row: InboxRow, fields: tuple[str, ...], list_width: float) -> list[NSTextField]:
    """선택한 항목만 순서대로 만들고 첫 줄 양옆의 조작 공간을 비운다."""
    lines: list[NSTextField] = []
    for key in fields:
        width = list_width - LIST_TITLE_X - (48 if not lines else CARD_PADDING)
        if key == "title" and row.title:
            field = wrapped_label(
                _LEGACY_TITLES.get(row.title, row.title),
                width,
                size=LIST_TITLE_SIZE,
                bold=not row.read,
            )
        elif key == "body" and row.body:
            field = wrapped_label(row.body, width, size=12)
        elif key == "time":
            stamp = datetime.fromisoformat(row.occurred_at).astimezone(SEOUL)
            pattern = "%H:%M" if stamp.date() == datetime.now(SEOUL).date() else "%m.%d %H:%M"
            field = wrapped_label(
                stamp.strftime(pattern), width, size=LIST_METADATA_SIZE, secondary=True
            )
            field.setToolTip_(stamp.strftime("%Y.%m.%d %H:%M"))
        else:
            continue
        lines.append(field)
    return lines


def _draw_page(
    doc: NSView,
    row: PageRow,
    bottom: float,
    index: int,
    actions: NSObject,
    url_input: NSTextField,
    add_button: NSButton,
) -> None:
    """연결 입력란과 같은 축에 페이지 주소와 연결 해제 버튼을 배치한다."""
    # 입력 카드의 실제 좌표를 사용해 안쪽 여백과 버튼 위치까지 일치시킨다.
    field_x = url_input.convertRect_toView_(url_input.bounds(), doc)[0][0]
    (action_x, _), (action_width, _) = add_button.convertRect_toView_(add_button.bounds(), doc)
    label(doc, row.url, field_x, bottom + 13, action_x - field_x - 8).setToolTip_(row.url)
    button(doc, "연결 해제", action_x, bottom + 9, action_width, actions, "move:").setTag_(index)


def _draw_inbox(
    doc: NSView,
    row: InboxRow,
    contents: list[NSTextField],
    fields: tuple[str, ...],
    top: float,
    bottom: float,
    index: int,
    actions: NSObject,
) -> None:
    """측정한 필드와 원본 열기·읽음 동작을 한 알림 행에 배치한다."""
    width = doc.frame()[1][0]
    row_height = top - bottom
    if index:
        separator(doc, top - 1, x=CARD_PADDING, width=width - 2 * CARD_PADDING)
    title = _LEGACY_TITLES.get(row.title, row.title)
    image = symbol(doc, _SYMBOLS.get(title, "bell"), 14, top - 27)
    image.setContentTintColor_(NSColor.secondaryLabelColor() if row.read else NSColor.labelColor())
    cursor = top - 8
    for field in contents:
        fw, fh = field.frame()[1]
        field.setFrame_(frame(LIST_TITLE_X, cursor - fh, fw, fh))
        doc.addSubview_(field)
        cursor -= fh + _LINE_GAP
    # 알림마다 같은 경로로 원문을 열고 읽음 상태를 변경한다.
    link = button(doc, "", 0, bottom, width, actions, "open:", bordered=False)
    link.setFrame_(frame(0, bottom, width, row_height))
    link.setTransparent_(True)
    link.setTag_(index)
    open_label = f"{title} 원본 열기" if "title" in fields and row.title else "알림 원본 열기"
    link.setAccessibilityLabel_(open_label)
    link.setToolTip_(open_label)
    icon_button(
        doc,
        "envelope.open" if row.read else "envelope",
        "안 읽음으로" if row.read else "읽음으로",
        width - 42,
        top - 30,
        actions,
        "toggle:",
    ).setTag_(index)


class WatchRowViewport:
    """행 높이를 기록하고 가시 범위 근처의 네이티브 컨트롤만 유지한다."""

    def __init__(self, scroll: NSScrollView) -> None:
        """첫 배치 전에는 스크롤 알림을 무시한다."""
        self.scroll = scroll
        self.spinner = NSProgressIndicator.alloc().initWithFrame_(frame(0, 0, 16, 16))
        self.spinner.setStyle_(NSProgressIndicatorStyleSpinning)
        self.spinner.setIndeterminate_(True)
        self.spinner.setDisplayedWhenStopped_(False)
        self.rows: tuple[PageRow | InboxRow, ...] = ()
        self.direction = 0
        self.edges = [0.0]
        self.doc: NSView | None = None
        self.visible: tuple[int, int] | None = None

    def top_offset(self) -> float:
        """문서 위쪽부터 화면 상단까지의 거리를 계산한다."""
        if self.doc is None:
            return 0.0
        (_, y), (_, height) = self.scroll.contentView().bounds()
        top = self.doc.frame()[1][1] - (_LOADING_HEIGHT if self.direction < 0 else 0)
        return max(0.0, top - y - height)

    def set_loading(self, direction: int) -> None:
        """읽는 쪽 끝에 회전 표시기을 넣고 완료 시 현재 스크롤 위치를 복원한다."""
        doc = self.doc
        if doc is None or self.direction == direction:
            return
        offset = self.top_offset()
        self.direction = direction
        if not direction:
            self.spinner.stopAnimation_(None)
        viewport = self.scroll.contentView().bounds()[1][1]
        height = max(viewport, self.edges[-1] + (_LOADING_HEIGHT if direction else 0))
        # 크기를 바꾸는 중 전달되는 스크롤 통지는 최종 좌표에서 한 번 처리한다.
        self.doc = None
        doc.setFrameSize_((self.width, height))
        y = max(0.0, height - viewport - offset)
        if direction:
            y = 0.0 if direction > 0 else max(0.0, height - viewport)
        doc.scrollPoint_((0, y))
        self.doc = doc
        self.visible = None
        self.render()

    def draw(
        self,
        width: float,
        rows: tuple[PageRow | InboxRow, ...],
        fields: tuple[str, ...],
        actions: NSObject,
        url_input: NSTextField,
        add_button: NSButton,
        *,
        panel: bool,
    ) -> float:
        """본문 창이 바뀌어도 화면 상단에 있던 행과 그 안의 위치를 보존한다."""
        offset = self.top_offset()
        index = min(len(self.rows) - 1, bisect_right(self.edges, offset) - 1)
        anchor = self.rows[index].id if index >= 0 else None
        inset = offset - self.edges[index] if index >= 0 else 0.0
        self.doc = None
        self.visible = None
        self.rows, self.fields, self.width = rows, fields, width
        self.actions, self.input, self.add_button = actions, url_input, add_button
        self.panel = panel
        self.edges = [0.0]
        offset = 0.0
        for row in rows:
            if row.id == anchor:
                offset = self.edges[-1] + inset
            height = 46.0
            if isinstance(row, InboxRow):
                lines = _inbox_lines(row, fields, width)
                content = sum(line.frame()[1][1] for line in lines)
                height = max(34, CARD_PADDING + content + _LINE_GAP * max(0, len(lines) - 1))
            self.edges.append(self.edges[-1] + height)

        viewport = self.scroll.contentView().bounds()[1][1]
        height = max(viewport, self.edges[-1] + (_LOADING_HEIGHT if self.direction else 0))
        doc = NSView.alloc().initWithFrame_(frame(0, 0, width, height))
        self.scroll.setDocumentView_(doc)
        doc.scrollPoint_((0, max(0, height - viewport - offset)))
        self.doc = doc
        self.render()
        return self.edges[-1]

    def render(self) -> None:
        """화면과 양옆 두 행이 바뀔 때만 가시 컨트롤을 교체한다."""
        doc = self.doc
        if doc is None:
            return
        offset = self.top_offset()
        end = offset + self.scroll.contentView().bounds()[1][1]
        first = max(0, bisect_right(self.edges, offset) - 3)
        last = min(len(self.rows), bisect_right(self.edges, end) + 2)
        if self.visible == (first, last):
            return

        self.visible = first, last
        doc.setSubviews_([])
        height = doc.frame()[1][1]
        if self.direction:
            # 위로 읽을 때는 첫 행 위, 아래로 읽을 때는 마지막 행 바로 밑에 둔다.
            if self.direction < 0:
                height -= _LOADING_HEIGHT
            y = height if self.direction < 0 else height - self.edges[-1] - _LOADING_HEIGHT
            self.spinner.setFrame_(frame((self.width - 16) / 2, y + 6, 16, 16))
            doc.addSubview_(self.spinner)
            self.spinner.startAnimation_(None)
        if first < last:
            card(
                doc,
                0,
                height - self.edges[last],
                self.width,
                self.edges[last] - self.edges[first],
                glass=self.panel,
            )
        for index in range(first, last):
            row = self.rows[index]
            top, bottom = height - self.edges[index], height - self.edges[index + 1]
            if isinstance(row, PageRow):
                _draw_page(doc, row, bottom, index, self.actions, self.input, self.add_button)
            else:
                lines = _inbox_lines(row, self.fields, self.width)
                _draw_inbox(doc, row, lines, self.fields, top, bottom, index, self.actions)
