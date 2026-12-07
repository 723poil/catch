"""Notion 계정과 조회 옵션을 편집하는 기본 macOS 폼이다."""

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

from AppKit import NSMenuItem, NSPopUpButton, NSScrollView, NSTextField, NSView
from Foundation import NSObject

from src.application.notion_people import NotionPeople
from src.application.settings.runtime_settings import parse_runtime_settings
from src.domain.runtime_settings import RuntimeSettings
from src.presentation.macos.design_system.cards import (
    card_height,
    form_control_y,
    form_row_y,
    row_label,
    settings_card,
)
from src.presentation.macos.design_system.controls import label
from src.presentation.macos.design_system.tokens import (
    CARD_PADDING,
    CARD_WIDTH,
    FIELD_HEIGHT,
    FORM_CONTROL_X,
    FORM_ROW,
    PAGE_TOP,
)
from src.presentation.macos.settings.runtime_settings_controller import RuntimeSettingsController
from src.presentation.macos.utils.layout import frame, place_label

# 계정 카드는 ID·목록 범위 두 줄이다.
ACCOUNT_HEIGHT = card_height(1)
POLICY_WIDTH = 240.0


def row_caption(parent: NSView, text: str, row_y: float) -> NSTextField:
    """카드 아래쪽 보조 설명은 한 줄 전체 폭에 흐린 글자로 둔다."""
    caption = label(parent, text, CARD_PADDING, 0, CARD_WIDTH - 2 * CARD_PADDING, secondary=True)
    place_label(caption, CARD_PADDING, row_y, CARD_WIDTH - 2 * CARD_PADDING, FORM_ROW)
    return caption


def form_field(parent: NSView, row_y: float, width: float, hint: str) -> NSTextField:
    """입력칸은 공통 입력 시작선에서 기본 높이로 줄 가운데에 둔다."""
    field = NSTextField.textFieldWithString_("")
    field.setFrame_(frame(FORM_CONTROL_X, form_control_y(row_y, FIELD_HEIGHT), width, FIELD_HEIGHT))
    field.setPlaceholderString_(hint)
    parent.addSubview_(field)
    return field


class RuntimeSettingsForm:
    """페이지 전환·재열기에서 입력 초안을 유지하는 계정 카드다."""

    def __init__(
        self,
        notion_page: NSScrollView,
        viewport: float,
        controller: RuntimeSettingsController,
        actions: NSObject,
        people: Callable[[], NotionPeople] | None = None,
    ) -> None:
        """Notion 페이지 문서를 만들고 맨 위에 계정 카드를 놓는다."""
        self.controller = controller
        self._generation = 0
        # 사람 목록은 토큰이 있을 때 한 번 읽고, 못 읽으면 ID 직접 입력으로 대신한다.
        self._people_source = people
        self._people: NotionPeople | None = None
        self._people_future: Future[NotionPeople] | None = None
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="notion-people")
        self._person_ids: list[str | None] = []
        self._person_titles: list[str] = []
        self._manual = False
        # 계정 카드 아래의 연동 설정과 같은 스크롤 문서를 사용한다.
        notion = NSView.alloc().initWithFrame_(frame(0, 0, 584, viewport))
        notion_page.setDocumentView_(notion)
        height = ACCOUNT_HEIGHT
        section = settings_card(notion, "내 계정", 1, top=viewport - PAGE_TOP)

        row = form_row_y(height, 0)
        row_label(section, "사용자", row)
        # 저장값은 ID 입력칸이 가진다. 사람 목록을 읽으면 이름 메뉴로 보여 주고 고른 ID를 칸에 쓴다.
        self.user_id = form_field(
            section, row, CARD_WIDTH - CARD_PADDING - FORM_CONTROL_X, "Notion 사용자 ID"
        )
        self.user_id.setDelegate_(actions)
        self.user_id.setToolTip_("내 담당자 지정과 멘션을 확인할 때 씁니다.")
        self.person = NSPopUpButton.alloc().initWithFrame_pullsDown_(
            frame(FORM_CONTROL_X - 3, form_control_y(row, 26), POLICY_WIDTH, 26), False
        )
        self.person.setToolTip_("내 담당자 지정과 멘션을 확인할 때 씁니다.")
        self.person.setTarget_(actions)
        self.person.setAction_("personChosen:")
        self.person.setHidden_(True)
        section.addSubview_(self.person)

        self.render()

    def mark_edited(self) -> None:
        """현재 저장 후보를 확정값과 비교하고 불완전한 입력도 보호한다."""
        state = self.controller.state
        if state is None or not self.controller.editable:
            return
        try:
            changed = self.draft() != state.settings
        except ValueError:
            # 입력 도중 검증에 실패한 초안도 종료 전에 보호한다.
            changed = True
        self.controller.edited(changed)

    def draft(self) -> RuntimeSettings:
        """입력 범위와 버전을 검증한 뒤 저장 후보를 만든다."""
        state = self.controller.state
        if state is None:
            raise ValueError("먼저 설정을 불러오세요.")
        return parse_runtime_settings(
            {
                "revision": state.settings.revision,
                "general": {
                    "relevancePolicy": state.settings.general.relevance_policy,
                    # 예약이 없는 자료의 내부 기본값은 화면 편집 없이 보존한다.
                    "snapshotMaxAgeSeconds": state.settings.general.snapshot_max_age_seconds,
                },
                "providers": {
                    "notion": {"userId": self.user_id.stringValue().strip() or None},
                    "slack": {"userId": state.settings.slack.user_id},
                },
            }
        )

    def load_people(self) -> None:
        """토큰이 등록된 뒤 사람 목록을 한 번만 백그라운드에서 읽는다."""
        if self._people_source is None or self._people is not None or self._people_future:
            return
        self._people_future = self._executor.submit(self._people_source)

    def forget_people(self) -> None:
        """토큰이 바뀌면 다른 워크스페이스일 수 있으므로 목록을 다시 읽게 한다."""
        self._people = None
        self._manual = False

    def choose_person(self) -> None:
        """이름을 고르면 그 ID를 저장 초안에 쓰고, 마지막 항목이면 ID 입력칸을 연다."""
        index = self.person.indexOfSelectedItem()
        if 0 <= index < len(self._person_ids):
            self.user_id.setStringValue_(self._person_ids[index] or "")
            self.mark_edited()
            return
        self._manual = True
        self._sync_person()
        window = self.user_id.window()
        if window is not None:
            window.makeFirstResponder_(self.user_id)

    def _collect_people(self) -> None:
        """끝난 조회만 반영한다. 실패하면 목록 없이 ID 입력칸을 그대로 쓴다."""
        future = self._people_future
        if future is None or not future.done():
            return
        self._people_future = None
        try:
            self._people = future.result()
        except Exception:
            self._people = NotionPeople()

    def _sync_person(self) -> None:
        """현재 ID를 이름으로 보여 주고, 목록에 없는 ID는 맨 위 항목으로 남긴다."""
        people = self._people.people if self._people is not None else ()
        picker = bool(people) and not self._manual
        self.person.setHidden_(not picker)
        self.user_id.setHidden_(picker)
        if not picker:
            return
        current = self.user_id.stringValue().strip()
        ids: list[str | None] = [person.id for person in people]
        titles = [person.name for person in people]
        if current and current not in ids:
            ids.insert(0, current)
            titles.insert(0, f"ID {current[:8]}…")
        elif not current:
            ids.insert(0, None)
            titles.insert(0, "선택 안 함")
        if ids != self._person_ids or titles != self._person_titles:
            # 같은 이름이 둘이어도 항목 수가 줄지 않도록 메뉴 항목을 직접 만든다.
            self.person.removeAllItems()
            for title in titles:
                item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, None, "")
                self.person.menu().addItem_(item)
            self.person.menu().addItem_(NSMenuItem.separatorItem())
            manual = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("ID로 입력…", None, "")
            self.person.menu().addItem_(manual)
            self._person_ids, self._person_titles = ids, titles
        self.person.selectItemAtIndex_(ids.index(current or None))

    def render(self) -> None:
        """새 조회·저장 성공에서만 값을 채워 입력 중인 초안을 덮지 않는다."""
        controller = self.controller
        if controller.state is not None and self._generation != controller.generation:
            value = controller.state.settings
            self.user_id.setStringValue_(value.notion.user_id or "")
            self._generation = controller.generation
        self._collect_people()
        self._sync_person()
        for control in (self.user_id, self.person):
            control.setEnabled_(controller.editable)
