"""카테고리 칼럼과 원본 속성 사이의 연결을 편집한다."""

from collections.abc import Mapping

from AppKit import NSPopUpButton, NSView

from src.application.settings.category_column_types import accepts_column_type
from src.application.settings.source_mapping import matches_property
from src.application.settings.source_settings_contracts import SourceColumn
from src.domain.category_configuration import CategoryColumn, ColumnBinding
from src.presentation.macos.design_system.controls import label
from src.presentation.macos.design_system.form_controls import popup, scroll
from src.presentation.macos.settings.column_labels import TYPE_LABELS
from src.presentation.macos.utils.layout import frame


class ColumnBindingsEditor:
    """칼럼에 맞는 후보를 표시하고 적용 시점에 선택한 연결만 반환한다."""

    def __init__(
        self,
        parent: NSView,
        columns: tuple[CategoryColumn, ...],
        available: tuple[SourceColumn, ...],
        links: Mapping[str, ColumnBinding],
        *,
        rounds: bool,
    ) -> None:
        """등록된 칼럼 값으로 읽을 수 있는 Notion 속성만 보여 준다."""
        self._links = links
        self._rounds = rounds
        self._connections: dict[str, tuple[NSPopUpButton, tuple[SourceColumn, ...]]] = {}

        if not columns:
            label(
                parent,
                "이 카테고리에 저장 칼럼이 없습니다. 카테고리 설정에서 먼저 추가하세요.",
                8,
                302,
                622,
                secondary=True,
            )
            return

        label(parent, "카테고리 저장 칼럼", 10, 312, 210, bold=True)
        label(parent, "Notion 원본 속성", 255, 312, 374, bold=True)
        listing = scroll(parent, 0, 0, 642, 297)
        height = max(297, 16 + 38 * len(columns))
        rows = NSView.alloc().initWithFrame_(frame(0, 0, 628, height))
        for index, column in enumerate(columns):
            y = height - 36 - index * 38
            name = label(rows, column.name, 10, y + 5, 151)
            name.setToolTip_(column.name)
            label(rows, TYPE_LABELS[column.kind], 164, y + 5, 80, secondary=True)
            options = tuple(
                item for item in available if accepts_column_type("notion", column.kind, item.kind)
            )
            picker = popup(rows, 255, y, 365, ["연결 안 함", *(item.name for item in options)])
            previous = links.get(column.id)
            selected = next(
                (
                    i
                    for i, item in enumerate(options, 1)
                    if previous is not None
                    and matches_property(item.id, previous.property_id, rounds)
                ),
                0,
            )
            picker.selectItemAtIndex_(selected)
            picker.setEnabled_(bool(options))
            if not options:
                picker.setToolTip_("이 표에는 값 종류가 맞는 속성이 없습니다.")
            self._connections[column.id] = (picker, options)
        listing.setDocumentView_(rows)
        rows.scrollPoint_((0, max(0, height - 297)))

    def draft(self) -> dict[str, ColumnBinding]:
        """같은 속성을 다시 선택하면 저장돼 있던 ID 표기를 보존한다."""
        links: dict[str, ColumnBinding] = {}
        for key, (control, candidates) in self._connections.items():
            index = control.indexOfSelectedItem() - 1
            if not 0 <= index < len(candidates):
                continue

            selected = candidates[index]
            property_id = selected.id
            previous = self._links.get(key)
            if previous is not None and matches_property(
                property_id, previous.property_id, self._rounds
            ):
                property_id = previous.property_id

            links[key] = ColumnBinding(property_id, selected.kind)

        return links
