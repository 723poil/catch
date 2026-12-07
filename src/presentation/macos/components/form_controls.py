"""설정 화면에서 공유하는 네이티브 입력과 스크롤 영역을 만든다."""

from AppKit import (
    NSComboBox,
    NSMenuItem,
    NSNoBorder,
    NSPopUpButton,
    NSScrollView,
    NSTextField,
    NSView,
)

from src.presentation.macos.components.native_views import frame


def field(
    parent: NSView, value: str, x: float, y: float, width: float, placeholder: str
) -> NSTextField:
    """짧은 값을 읽기 쉬운 같은 너비의 입력으로 배치한다."""
    control = NSTextField.textFieldWithString_(value)
    control.setFrame_(frame(x, y, width, 24))
    control.setPlaceholderString_(placeholder)
    parent.addSubview_(control)
    return control


def observed_field(
    parent: NSView, value: str, x: float, y: float, width: float, choices: tuple[str, ...]
) -> NSComboBox:
    """현재 수집값에서 고르거나 다음에 나타날 값을 직접 입력한다."""
    control = NSComboBox.alloc().initWithFrame_(frame(x, y, width, 26))
    control.addItemsWithObjectValues_(list(choices))
    control.setStringValue_(value)
    control.setPlaceholderString_("수집값 선택 또는 직접 입력")
    parent.addSubview_(control)
    return control


def set_observed_choices(control: NSComboBox, choices: tuple[str, ...]) -> None:
    """후보가 늦게 도착해도 현재 편집 중인 텍스트를 덮어쓰지 않는다."""
    current = control.stringValue()
    control.removeAllItems()
    control.addItemsWithObjectValues_(list(choices))
    if control.stringValue() != current:
        control.setStringValue_(current)


def set_entries(control: NSPopUpButton, values: list[str]) -> None:
    """같은 제목도 개별 메뉴 항목으로 유지하고 첫 행을 선택한다."""
    control.removeAllItems()
    for value in values:
        control.menu().addItem_(
            NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(value, None, "")
        )
    control.selectItemAtIndex_(0)


def popup(
    parent: NSView, x: float, y: float, width: float, values: list[str] | None = None
) -> NSPopUpButton:
    """카테고리의 유형이나 표시 기준을 선택하는 기본 macOS 입력이다."""
    control = NSPopUpButton.alloc().initWithFrame_pullsDown_(frame(x, y, width, 26), False)
    if values is not None:
        set_entries(control, values)
    parent.addSubview_(control)
    return control


def scroll(parent: NSView, x: float, y: float, width: float, height: float) -> NSScrollView:
    """카테고리와 원본 연결에 같은 투명 스크롤 스타일을 적용한다."""
    view = NSScrollView.alloc().initWithFrame_(frame(x, y, width, height))
    view.setBorderType_(NSNoBorder)
    view.setDrawsBackground_(False)
    view.setHasVerticalScroller_(True)
    view.setAutohidesScrollers_(True)
    parent.addSubview_(view)
    return view
