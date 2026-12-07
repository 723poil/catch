"""수집 소스의 원본 속성을 이미 등록된 카테고리 칼럼에 연결한다."""

from collections.abc import Callable, Mapping
from functools import partial
from weakref import proxy

from AppKit import (
    NSBackingStoreBuffered,
    NSPanel,
    NSSegmentedControl,
    NSSegmentSwitchTrackingSelectOne,
    NSView,
    NSWindow,
    NSWindowStyleMaskTitled,
)
from Foundation import NSObject

from src.application.settings.source_mapping import matches_property
from src.application.settings.source_settings_contracts import SourceColumn, SourceSettingsError
from src.domain.category_configuration import CategoryColumn, ColumnBinding
from src.presentation.macos.design_system.controls import button, label
from src.presentation.macos.design_system.form_controls import scroll
from src.presentation.macos.settings.column_bindings_editor import ColumnBindingsEditor
from src.presentation.macos.settings.source_classification_editor import SourceClassificationEditor
from src.presentation.macos.utils.layout import frame


class ColumnSheetActions(NSObject):
    """수집 연결 시트의 탭과 완료 조작이다."""

    owner: "ColumnSetupSheet"

    def tab_(self, sender: NSSegmentedControl) -> None:
        """현재 작업을 유지하고 다른 연결 화면을 보여 준다."""
        self.owner.select_tab(sender.selectedSegment())

    def apply_(self, sender: object) -> None:
        """현재 소스가 연결한 원본 속성을 저장 초안으로 전달한다."""
        self.owner.apply()

    def cancel_(self, sender: object) -> None:
        """연결을 바꾸지 않고 설정으로 돌아간다."""
        self.owner.finish(False)


class ColumnSetupSheet:
    """카테고리 정의를 그대로 읽고 원본 속성만 선택하게 한다."""

    def __init__(
        self,
        parent: NSWindow,
        source_name: str,
        category_name: str,
        columns: tuple[CategoryColumn, ...],
        available: tuple[SourceColumn, ...],
        links: Mapping[str, ColumnBinding],
        apply: Callable[[dict[str, ColumnBinding], dict[str, object]], str | None],
        closed: Callable[[bool], None],
        *,
        rounds: bool = False,
        classification: dict[str, object] | None = None,
    ) -> None:
        """현재 카테고리와 소스 조회기의 결과로 수집 속성·분류·저장 칼럼 연결을 구성한다."""
        self.parent, self._apply, self._closed = parent, apply, closed
        self._actions = ColumnSheetActions.alloc().init()
        self._actions.owner = proxy(self)
        self.window = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            frame(0, 0, 686, 524), NSWindowStyleMaskTitled, NSBackingStoreBuffered, False
        )
        self.window.setTitle_("원본 칼럼 연결")
        self.window.setReleasedWhenClosed_(False)
        content = NSView.alloc().initWithFrame_(frame(0, 0, 686, 524))
        self.window.setContentView_(content)
        label(content, source_name, 22, 485, 642, size=17, bold=True)
        label(content, f"카테고리 · {category_name}", 22, 457, 642, secondary=True)
        titles = ("수집에 사용할 속성", "분류 기준", "카테고리 칼럼 연결")
        self._tabs = NSSegmentedControl.alloc().initWithFrame_(frame(22, 411, 454, 32))
        self._tabs.setSegmentCount_(len(titles))
        self._tabs.setTrackingMode_(NSSegmentSwitchTrackingSelectOne)
        self._tabs.setTarget_(self._actions)
        self._tabs.setAction_("tab:")
        content.addSubview_(self._tabs)
        self._pages = []
        for index, title in enumerate(titles):
            self._tabs.setLabel_forSegment_(title, index)
            self._tabs.setWidth_forSegment_(148, index)
            page = NSView.alloc().initWithFrame_(frame(22, 54, 642, 342))
            content.addSubview_(page)
            self._pages.append(page)
        roles, classification_page, category_columns = self._pages
        self._bindings = ColumnBindingsEditor(
            category_columns, columns, available, links, rounds=rounds
        )
        label(
            roles,
            "항목 제목과 날짜·필터에 사용할 원본 속성을 고르세요.",
            9,
            310,
            605,
            secondary=True,
        )
        self._classification = SourceClassificationEditor(
            classification_page,
            scroll(classification_page, 0, 39, 642, 210),
            available,
            classification or {},
            partial(matches_property, rounds=rounds),
        )
        self._roles = scroll(roles, 0, 0, 642, 290)
        self._status = label(content, "", 22, 18, 413, size=12, secondary=True)
        button(content, "취소", 465, 15, 90, self._actions, "cancel:").setKeyEquivalent_("\x1b")
        button(content, "적용", 568, 15, 96, self._actions, "apply:").setKeyEquivalent_("\r")
        self.select_tab(0)

    def show(self) -> None:
        """설정 창에 연결 시트를 연다."""
        self.parent.beginSheet_completionHandler_(self.window, self._complete)

    def select_tab(self, index: int) -> None:
        """연결 정보별 탭을 바꾼다."""
        self._tabs.setSelectedSegment_(index)
        for position, page in enumerate(self._pages):
            page.setHidden_(position != index)

    def update_behavior(self, view: NSView, height: float) -> None:
        """이전부터 쓰던 원본 속성 목록을 한 페이지에 보인다."""
        canvas = max(290, height)
        container = NSView.alloc().initWithFrame_(frame(0, 0, 628, canvas))
        container.addSubview_(view)
        view.setFrame_(frame(0, canvas - height, 628, height))
        self._roles.setDocumentView_(container)
        container.scrollPoint_((0, canvas - 290))

    def apply(self) -> None:
        """카테고리마다 같은 칸에 현재 소스의 원본 속성을 연결한다."""
        links = self._bindings.draft()
        try:
            classification = self._classification.draft()
        except SourceSettingsError as error:
            self.select_tab(1)
            self._status.setStringValue_(str(error))
            return

        message = self._apply(links, classification)
        if message:
            self._status.setStringValue_(message)
            self.select_tab(0)
            return

        self.finish(True)

    def finish(self, applied: bool) -> None:
        """시트를 닫고 변경 여부를 전달한다."""
        self.parent.endSheet_returnCode_(self.window, int(applied))

    def _complete(self, result: int) -> None:
        """시트가 사라지면 부모 화면을 갱신한다."""
        self.window.orderOut_(None)
        self._closed(result == 1)
