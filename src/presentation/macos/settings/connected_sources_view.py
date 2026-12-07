"""소스 설정에서 연결된 표의 목록과 선택 상태를 표시한다."""

from AppKit import NSButton, NSColor, NSTextAlignmentRight, NSView
from Foundation import NSObject

from src.domain.source_display import SourceCategory
from src.presentation.macos.design_system.cards import (
    card,
    card_height,
    card_title,
    form_dividers,
    form_row_y,
)
from src.presentation.macos.design_system.controls import button, label
from src.presentation.macos.design_system.tokens import (
    BUTTON_BEZEL_INSET,
    CARD_PADDING,
    CARD_TITLE,
    CARD_WIDTH,
    FORM_ROW,
)
from src.presentation.macos.utils.layout import frame, place_label


def source_menu_name(raw: dict[str, object], position: int) -> str:
    """소스명을 표시하고 아직 카테고리가 필요한 연결을 표시한다."""
    name = str(raw.get("name") or f"표 {position}")
    return name if raw.get("categoryId") else f"{name} · 카테고리 선택 필요"


def kind_title(kind: object) -> str:
    """수집 방식을 사용자가 아는 표 종류 이름으로 바꾼다."""
    return "일정" if kind == "meeting" else "휴가 승인" if kind == "leave" else "할 일"


class ConnectedSourcesView:
    """저장된 표를 순서대로 표시하고 선택과 추가 동작을 폼에 전달한다."""

    def __init__(self, parent: NSView, actions: NSObject) -> None:
        """목록 영역을 만들고 첫 조회 전에는 접어 둔다."""
        self._actions = actions
        self.root = NSView.alloc().initWithFrame_(frame(CARD_PADDING, 0, CARD_WIDTH, 0))
        parent.addSubview_(self.root)
        self._buttons: list[NSButton] = []
        self.root.setHidden_(True)

    def render(
        self,
        sources: tuple[dict[str, object], ...],
        categories: tuple[SourceCategory, ...],
        selected_index: int,
    ) -> None:
        """표 이름과 소속 카테고리를 표시하고 선택된 행을 강조한다."""
        names = {category.id: category.name for category in categories}
        rows = [
            (
                source_menu_name(raw, index + 1),
                f"{names.get(str(raw.get('categoryId')), '카테고리 없음')} · {kind_title(raw.get('kind'))}",
            )
            for index, raw in enumerate(sources)
        ]
        # 새 연결은 아래 연결 카드가 보여 주므로 목록에 줄을 만들지 않는다.
        # 저장된 연결이 하나도 없으면 목록 카드 자체를 숨긴다.
        height = card_height(len(rows)) if rows else 0.0
        self.root.setSubviews_([])
        self.root.setFrameSize_((CARD_WIDTH, height))
        self.root.setHidden_(not rows)
        self._buttons.clear()
        if not rows:
            return
        card(self.root, 0, 0, CARD_WIDTH, height)
        form_dividers(self.root, height, len(rows))
        card_title(self.root, "연결한 표", height)
        add_button = button(
            self.root,
            "표 연결",
            CARD_WIDTH - CARD_PADDING - 88 + BUTTON_BEZEL_INSET,
            height - CARD_PADDING - CARD_TITLE - 3,
            88,
            self._actions,
            "newSource:",
        )
        self._buttons.append(add_button)
        for index, (name, detail) in enumerate(rows):
            y = form_row_y(height, index)
            selected = index == selected_index
            if selected:
                # 선택한 줄은 위아래로 여유를 둔 옅은 바탕으로만 표시한다.
                mark = card(
                    self.root,
                    CARD_PADDING / 2,
                    y + 6,
                    CARD_WIDTH - CARD_PADDING,
                    FORM_ROW - 12,
                    input_area=True,
                )
                mark.setFillColor_(NSColor.labelColor().colorWithAlphaComponent_(0.07))
                mark.setBorderWidth_(0)
            caption = label(self.root, name, 0, 0, 260, size=13, bold=selected)
            place_label(caption, CARD_PADDING, y, 260, FORM_ROW)
            sub_caption = label(self.root, detail, 0, 0, 240, size=12, secondary=True)
            place_label(sub_caption, CARD_WIDTH - CARD_PADDING - 240, y, 240, FORM_ROW)
            sub_caption.setAlignment_(NSTextAlignmentRight)
            # 줄 전체를 누를 수 있게 투명 버튼을 맨 위에 둔다.
            hit = button(
                self.root,
                "",
                0,
                y,
                CARD_WIDTH,
                self._actions,
                "pickSource:",
                bordered=False,
            )
            hit.setFrame_(frame(0, y, CARD_WIDTH, FORM_ROW))
            hit.setTransparent_(True)
            hit.setTag_(index)
            self._buttons.append(hit)

    def set_enabled(self, enabled: bool) -> None:
        """편집 중에는 다른 표로 이동하거나 새 연결을 시작하지 못하게 한다."""
        for control in self._buttons:
            control.setEnabled_(enabled)
