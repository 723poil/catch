"""연결 페이지와 알림을 측정하고 네이티브 스크롤 문서에 배치한다."""

from datetime import datetime
from math import ceil

from AppKit import (
    NSButton,
    NSColor,
    NSFont,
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
from src.presentation.native_views import (
    CARD_PADDING,
    LIST_METADATA_SIZE,
    LIST_TITLE_SIZE,
    LIST_TITLE_X,
    button,
    card,
    frame,
    icon_button,
    label,
    separator,
    symbol,
)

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


def _inbox_lines(row: InboxRow, fields: tuple[str, ...], list_width: float) -> list[NSTextField]:
    """선택한 항목만 순서대로 만들고 첫 줄 양옆의 조작 공간을 비운다."""
    lines: list[NSTextField] = []
    for key in fields:
        width = list_width - LIST_TITLE_X - (48 if not lines else CARD_PADDING)
        if key == "title" and row.title:
            field = _wrapped(
                _LEGACY_TITLES.get(row.title, row.title),
                width,
                size=LIST_TITLE_SIZE,
                bold=not row.read,
            )
        elif key == "body" and row.body:
            field = _wrapped(row.body, width, size=12)
        elif key == "time":
            stamp = datetime.fromisoformat(row.occurred_at).astimezone(SEOUL)
            pattern = "%H:%M" if stamp.date() == datetime.now(SEOUL).date() else "%m.%d %H:%M"
            field = _wrapped(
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


def draw_watch_rows(
    scroll: NSScrollView,
    width: float,
    rows: tuple[PageRow | InboxRow, ...],
    fields: tuple[str, ...],
    actions: NSObject,
    url_input: NSTextField,
    add_button: NSButton,
    *,
    panel: bool,
) -> float:
    """문서를 위에서부터 배치하고 패널 크기 계산에 필요한 총 높이를 반환한다."""
    layout: list[tuple[PageRow | InboxRow, list[NSTextField], float]] = []
    for row in rows:
        if isinstance(row, InboxRow):
            lines = _inbox_lines(row, fields, width)
            content = sum(line.frame()[1][1] for line in lines) + _LINE_GAP * max(0, len(lines) - 1)
            # 표시 항목을 모두 숨겨도 원본 열기와 읽음 전환은 계속 제공한다.
            layout.append((row, lines, max(34, CARD_PADDING + content)))
        else:
            layout.append((row, [], 46))
    content_height = sum(item[2] for item in layout)
    height = max(scroll.frame()[1][1], content_height)
    doc = NSView.alloc().initWithFrame_(frame(0, 0, width, height))
    scroll.setDocumentView_(doc)
    top = height
    if layout:
        card(doc, 0, height - content_height, width, content_height, glass=panel)
    for index, (row, contents, row_height) in enumerate(layout):
        bottom = top - row_height
        if isinstance(row, PageRow):
            _draw_page(doc, row, bottom, index, actions, url_input, add_button)
        else:
            _draw_inbox(doc, row, contents, fields, top, bottom, index, actions)
        top = bottom
    doc.scrollPoint_((0, max(0, height - scroll.frame()[1][1])))
    return content_height
