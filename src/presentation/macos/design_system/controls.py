"""시스템 글꼴과 색상으로 레이블, 버튼, 아이콘과 선택 칩을 그린다."""

from math import ceil

from AppKit import (
    NSBox,
    NSBoxSeparator,
    NSButton,
    NSColor,
    NSFont,
    NSFontWeightMedium,
    NSImage,
    NSImageView,
    NSTextField,
    NSView,
)
from Foundation import NSObject

from src.presentation.macos.design_system.tokens import (
    BUTTON_HEIGHT,
    CHIP_FONT,
    CHIP_HEIGHT,
    CHIP_RADIUS,
    FORM_ROW,
    ICON_BUTTON_WIDTH,
)
from src.presentation.macos.utils.layout import frame, place_label


def _style_label(field: NSTextField, size: float, bold: bool, secondary: bool) -> None:
    """한 줄과 여러 줄 레이블에 같은 시스템 글꼴과 의미 색상을 적용한다."""
    field.setFont_(NSFont.boldSystemFontOfSize_(size) if bold else NSFont.systemFontOfSize_(size))
    field.setTextColor_(NSColor.secondaryLabelColor() if secondary else NSColor.labelColor())


def wrapped_label(
    value: str, width: float, *, size: float, bold: bool = False, secondary: bool = False
) -> NSTextField:
    """실제 표시 폭에서 줄바꿈한 높이를 올림해 마지막 줄까지 확보한다."""
    field = NSTextField.wrappingLabelWithString_(value)
    _style_label(field, size, bold, secondary)
    height = ceil(field.cell().cellSizeForBounds_(frame(0, 0, width, 10000))[1])
    field.setFrame_(frame(0, 0, width, height))
    return field


def label(
    parent: NSView,
    value: str,
    x: float,
    y: float,
    width: float,
    *,
    size: float = 12,
    bold: bool = False,
    secondary: bool = False,
) -> NSTextField:
    """기본 시스템 글꼴과 의미 색상을 사용한다."""
    view = NSTextField.labelWithString_(value)
    _style_label(view, size, bold, secondary)
    place_label(view, x, y, width, size + 7)
    parent.addSubview_(view)
    return view


def button(
    parent: NSView,
    value: str,
    x: float,
    y: float,
    width: float,
    target: NSObject,
    action: str,
    *,
    bordered: bool = True,
) -> NSButton:
    """실제 macOS 버튼을 콜백과 연결한다."""
    view = NSButton.buttonWithTitle_target_action_(value, target, action)
    view.setFrame_(frame(x, y, width, BUTTON_HEIGHT))
    view.setFont_(NSFont.systemFontOfSize_(12))
    view.setBordered_(bordered)
    parent.addSubview_(view)
    return view


def icon_button(
    parent: NSView, name: str, title: str, x: float, y: float, target: NSObject, action: str
) -> NSButton:
    """시스템 아이콘 버튼의 도움말과 VoiceOver 이름을 동작에 맞춘다."""
    control = button(parent, "", x, y, ICON_BUTTON_WIDTH, target, action, bordered=False)
    control.setImage_(NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, title))
    control.setToolTip_(title)
    control.setAccessibilityLabel_(title)
    return control


class Chip:
    """둥근 사각형 바탕과 그 위 테두리 없는 버튼으로 된 선택 칩이다."""

    def __init__(
        self,
        parent: NSView,
        title: str,
        x: float,
        row_y: float,
        target: NSObject,
        action: str,
        *,
        width: float | None = None,
    ) -> None:
        """입력 줄 가운데에 놓고 폭을 주지 않으면 글자 폭에 맞춘다."""
        from AppKit import NSBoxCustom, NSNoBorder, NSNoTitle

        self.button = button(parent, title, x, row_y, 40, target, action, bordered=False)
        self.button.setFont_(NSFont.systemFontOfSize_weight_(CHIP_FONT, NSFontWeightMedium))
        self.width = width if width is not None else self.button.fittingSize()[0] + 14
        y = row_y + (FORM_ROW - CHIP_HEIGHT) / 2
        self.background = NSBox.alloc().initWithFrame_(frame(x, y, self.width, CHIP_HEIGHT))
        self.background.setBoxType_(NSBoxCustom)
        self.background.setTitlePosition_(NSNoTitle)
        self.background.setBorderType_(NSNoBorder)
        self.background.setCornerRadius_(CHIP_RADIUS)
        # 바탕을 버튼 아래에 두어 클릭은 버튼이 받는다.
        parent.addSubview_positioned_relativeTo_(self.background, -1, self.button)
        self.button.setFrame_(frame(x, y, self.width, CHIP_HEIGHT))
        self.set_selected(False)

    def set_selected(self, selected: bool) -> None:
        """켜지면 강조색 바탕과 흰 글자, 꺼지면 옅은 회색 바탕과 기본 글자다."""
        self.background.setFillColor_(
            NSColor.controlAccentColor()
            if selected
            else NSColor.secondaryLabelColor().colorWithAlphaComponent_(0.16)
        )
        self.button.setContentTintColor_(NSColor.whiteColor() if selected else NSColor.labelColor())


def symbol(parent: NSView, name: str, x: float, y: float) -> NSImageView:
    """외부 이미지 없이 SF Symbols로 섹션을 구별한다."""
    view = NSImageView.alloc().initWithFrame_(frame(x, y, 19, 19))
    view.setImage_(NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, name))
    view.setContentTintColor_(NSColor.secondaryLabelColor())
    parent.addSubview_(view)
    return view


def separator(parent: NSView, y: float, *, x: float = 20, width: float = 360) -> NSBox:
    """시스템 구분선을 얇게 배치한다."""
    view = NSBox.alloc().initWithFrame_(frame(x, y, width, 1))
    view.setBoxType_(NSBoxSeparator)
    parent.addSubview_(view)
    return view
