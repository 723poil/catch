"""알림 설정을 설정 간격 체계의 카드로 구성한다."""

from collections.abc import Callable

from AppKit import (
    NSButton,
    NSColor,
    NSPopUpButton,
    NSScrollView,
    NSSwitch,
    NSTextField,
    NSView,
)
from Foundation import NSObject

from src.application.notifications import NotificationChannel
from src.domain.preferences import Preferences
from src.presentation.macos.design_system.cards import (
    card,
    card_height,
    form_control_y,
    form_row_y,
    row_label,
    settings_card,
)
from src.presentation.macos.design_system.controls import icon_button, label
from src.presentation.macos.design_system.tokens import (
    CARD_GAP,
    CARD_PADDING,
    CARD_WIDTH,
    FORM_CONTROL_X,
    FORM_ROW,
    PAGE_TOP,
    SWITCH_WIDTH,
)
from src.presentation.macos.utils.layout import frame, place_label

# 퇴근 알림으로 고를 수 있는 기본 시각(분 전)이다. 예전에 저장한 다른 값은 항목으로 덧붙인다.
DEPARTURE_PRESETS = (0, 5, 10, 15, 30, 60)
DEPARTURE_WIDTH = 160.0
SWITCH_HEIGHT = 22.0


def departure_choice_title(offsets: tuple[int, ...]) -> str:
    """선택 메뉴 한 항목의 이름이다. 여러 시각이면 늦은 것부터 이어 쓴다."""
    if not offsets:
        return "받지 않음"
    return ", ".join(departure_title(minutes) for minutes in sorted(offsets, reverse=True))


def departure_title(minutes: int) -> str:
    """퇴근 알림 시각의 짧은 이름이다."""
    if minutes == 0:
        return "정시"
    if minutes % 60 == 0:
        return f"{minutes // 60}시간 전"
    return f"{minutes}분 전"


class DepartureActions(NSObject):
    """퇴근 알림 시각을 고르면 바로 저장을 요청한다."""

    owner: "NotificationPreferences"

    def departure_(self, sender: object) -> None:
        """선택 메뉴 변경을 설정 화면에 전달한다."""
        self.owner.departure_changed()


class InboxDisplayActions(NSObject):
    """표시 여부와 위아래 이동을 선택한 항목에 적용한다."""

    owner: "InboxDisplaySettings"

    def toggle_(self, sender: NSButton) -> None:
        """선택한 항목의 표시 여부를 바꾼다."""
        self.owner.toggle(sender.tag())

    def up_(self, sender: NSButton) -> None:
        """보이는 항목을 한 자리 위로 이동한다."""
        self.owner.move(sender.tag(), -1)

    def down_(self, sender: NSButton) -> None:
        """보이는 항목을 한 자리 아래로 이동한다."""
        self.owner.move(sender.tag(), 1)


class InboxDisplaySettings:
    """알림 한 건의 표시 순서와 같은 순서의 예시를 한 카드 안에서 편집한다."""

    names = {"title": "제목", "body": "본문", "time": "시간"}
    examples = {"title": "문서 검토", "body": "변경된 내용을 확인해 주세요.", "time": "오전 10:30"}

    def __init__(self, parent: NSView, changed: Callable[[tuple[str, ...]], None]) -> None:
        """왼쪽 편집 목록과 오른쪽 미리보기를 한 번 구성한다."""
        self.changed = changed
        self.fields: tuple[str, ...] = ()
        self.actions = InboxDisplayActions.alloc().init()
        self.actions.owner = self
        height = card_height(3)
        self.view = NSView.alloc().initWithFrame_(frame(CARD_PADDING, 0, CARD_WIDTH, height))
        parent.addSubview_(self.view)
        card(self.view, 0, 0, CARD_WIDTH, height)
        label(self.view, "알림함 표시 항목", CARD_PADDING, height - 36, 210, size=13, bold=True)
        label(self.view, "미리보기", 267, height - 36, 220, size=12, secondary=True)
        card(self.view, 253, 12, CARD_WIDTH - 269, height - 57)
        self.checks: dict[str, NSButton] = {}
        self.up: dict[str, NSButton] = {}
        self.down: dict[str, NSButton] = {}
        self.preview: dict[str, NSTextField] = {}
        for index, (key, name) in enumerate(self.names.items()):
            check = NSButton.checkboxWithTitle_target_action_(name, self.actions, "toggle:")
            check.setContentTintColor_(NSColor.labelColor())
            check.setTag_(index)
            self.view.addSubview_(check)
            self.checks[key] = check
            self.up[key] = icon_button(
                self.view, "chevron.up", name + " 위로 이동", 0, 0, self.actions, "up:"
            )
            self.down[key] = icon_button(
                self.view, "chevron.down", name + " 아래로 이동", 0, 0, self.actions, "down:"
            )
            self.up[key].setTag_(index)
            self.down[key].setTag_(index)
            self.preview[key] = label(
                self.view,
                self.examples[key],
                267,
                0,
                245,
                size=13 if key == "title" else 12,
                bold=key == "title",
                secondary=key == "time",
            )
        self.render((), editable=False)

    def render(self, fields: tuple[str, ...], *, editable: bool) -> None:
        """보이는 항목을 먼저 놓고 숨긴 항목도 다시 선택할 수 있게 남긴다."""
        self.fields = fields
        ordered = (*fields, *(key for key in self.names if key not in fields))
        height = self.view.frame()[1][1]
        for index, key in enumerate(ordered):
            visible = key in fields
            y = form_control_y(form_row_y(height, index), 26)
            check = self.checks[key]
            check.setFrame_(frame(CARD_PADDING, y, 100, 26))
            check.setState_(int(visible))
            # 최소 한 항목은 표시해야 하므로 마지막 체크만 해제할 수 없게 한다.
            check.setEnabled_(editable and (not visible or len(fields) > 1))
            self.up[key].setFrame_(frame(163, y, 30, 26))
            self.down[key].setFrame_(frame(198, y, 30, 26))
            self.up[key].setEnabled_(editable and visible and index > 0)
            self.down[key].setEnabled_(editable and visible and index < len(fields) - 1)
            self.preview[key].setHidden_(not visible)
            if visible:
                place_label(self.preview[key], 267, height - 82 - index * 26, 247, 22)

    def toggle(self, tag: int) -> None:
        """숨긴 항목은 현재 목록의 끝에 추가하고 다른 선택의 순서는 유지한다."""
        key = tuple(self.names)[tag]
        fields = (
            tuple(item for item in self.fields if item != key)
            if key in self.fields
            else (*self.fields, key)
        )
        if fields:
            self.changed(fields)

    def move(self, tag: int, offset: int) -> None:
        """보이는 두 항목의 자리만 맞바꾼다."""
        key = tuple(self.names)[tag]
        if key not in self.fields:
            return
        values = list(self.fields)
        index = values.index(key)
        target = index + offset
        if 0 <= target < len(values):
            values[index], values[target] = values[target], values[index]
            self.changed(tuple(values))


class NotificationPreferences:
    """알림함 표시 설정과 전달 채널, 퇴근 알림 설정을 카드로 배치한다."""

    def __init__(
        self,
        page: NSScrollView,
        viewport: float,
        channels: tuple[NotificationChannel, ...],
        actions: NSObject,
        departure_changed: Callable[[], None],
        inbox_changed: Callable[[tuple[str, ...]], None],
        *,
        permission: bool = False,
    ) -> None:
        """고정 카드를 한 번 만들고 설정 변경은 기존 컨트롤에 반영한다."""
        self._actions = actions
        self._departure_changed = departure_changed
        self._departure_actions = DepartureActions.alloc().init()
        self._departure_actions.owner = self
        self.document = NSView.alloc().initWithFrame_(frame(0, 0, 584, viewport))
        page.setDocumentView_(self.document)

        general_rows = 2 if permission else 1
        self._general = settings_card(self.document, "알림", general_rows)
        self.enabled = self._switch_row(self._general, "알림 사용", 0, general_rows)
        # 권한 확인 줄은 알림 설정 화면이 제어기와 함께 채운다.
        self.permission_row: tuple[NSView, float] | None = (
            (self._general, form_row_y(card_height(general_rows), 1)) if permission else None
        )

        self._channels_card = settings_card(self.document, "전달 채널", max(1, len(channels)))
        self.channels = {
            channel.key: self._switch_row(self._channels_card, channel.title, index, len(channels))
            for index, channel in enumerate(channels)
        }

        self._departure = settings_card(self.document, "퇴근 알림", 1)
        departure_row = form_row_y(card_height(1), 0)
        row_label(self._departure, "알림 시각", departure_row)
        self.departure = NSPopUpButton.alloc().initWithFrame_pullsDown_(
            frame(
                FORM_CONTROL_X - 3,
                form_control_y(departure_row, 26),
                DEPARTURE_WIDTH,
                26,
            ),
            False,
        )
        self.departure.setTarget_(self._departure_actions)
        self.departure.setAction_("departure:")
        self.departure.setAccessibilityLabel_("퇴근 알림 시각")
        self._departure.addSubview_(self.departure)
        self._choices: list[tuple[int, ...]] = []
        self._shown_offsets: tuple[int, ...] | None = None
        self.show_offsets(())

        self.inbox_display = InboxDisplaySettings(self.document, inbox_changed)
        fixed = (self.inbox_display.view, self._general, self._channels_card, self._departure)
        height = max(viewport, PAGE_TOP + sum(view.frame()[1][1] + CARD_GAP for view in fixed))
        self.document.setFrameSize_((584, height))
        top = height - PAGE_TOP
        for view in fixed:
            view_height = view.frame()[1][1]
            view.setFrame_(frame(CARD_PADDING, top - view_height, CARD_WIDTH, view_height))
            top -= view_height + CARD_GAP
        self.document.scrollPoint_((0, max(0, height - viewport)))

    @property
    def departure_controls(self) -> tuple[NSPopUpButton, ...]:
        """알림 사용 여부에 따라 함께 켜고 끄는 퇴근 알림 입력이다."""
        return (self.departure,)

    def render(self, value: Preferences | None, *, editable: bool) -> None:
        """알림 초안을 각 입력에 표시하고 사용 여부에 맞춰 편집을 허용한다."""
        self.inbox_display.render(value.inbox_fields if value else (), editable=editable)
        self.enabled.setEnabled_(editable)
        for control in (
            *self.channels.values(),
            *self.departure_controls,
        ):
            control.setEnabled_(editable and value is not None and value.notifications_enabled)

        if value is None:
            return

        self.enabled.setState_(int(value.notifications_enabled))
        for key, control in self.channels.items():
            control.setState_(int(key in value.channels))
        self.show_offsets(value.departure_offsets)

    def _switch_row(self, parent: NSView, title: str, row: int, rows: int) -> NSSwitch:
        """이름은 왼쪽, 기본 스위치는 카드 오른쪽 여백에 맞춘다."""
        y = form_row_y(card_height(rows), row)
        row_label(parent, title, y, width=300)
        control = NSSwitch.alloc().initWithFrame_(
            frame(
                CARD_WIDTH - CARD_PADDING - SWITCH_WIDTH,
                y + (FORM_ROW - SWITCH_HEIGHT) / 2,
                SWITCH_WIDTH,
                SWITCH_HEIGHT,
            )
        )
        control.setTarget_(self._actions)
        control.setAction_("changed:")
        control.setAccessibilityLabel_(title)
        parent.addSubview_(control)
        return control

    def departure_changed(self) -> None:
        """선택 메뉴에서 고른 값을 설정 화면에 저장하게 한다."""
        self._departure_changed()

    def read_offsets(self) -> tuple[int, ...]:
        """선택한 퇴근 알림 시각을 늦은 것부터 반환한다."""
        index = self.departure.indexOfSelectedItem()
        offsets = self._choices[index] if 0 <= index < len(self._choices) else ()
        return tuple(sorted(offsets, reverse=True))

    def show_offsets(self, offsets: tuple[int, ...]) -> None:
        """저장된 값을 선택하고, 기본 항목에 없는 값(여러 시각 포함)은 항목을 덧붙여 보존한다."""
        if offsets == self._shown_offsets:
            return
        self._shown_offsets = offsets
        current = tuple(sorted(offsets, reverse=True))
        self._choices = [(), *((minutes,) for minutes in DEPARTURE_PRESETS)]
        if current not in self._choices:
            self._choices.append(current)
        self.departure.removeAllItems()
        self.departure.addItemsWithTitles_(
            [departure_choice_title(choice) for choice in self._choices]
        )
        self.departure.selectItemAtIndex_(self._choices.index(current))
