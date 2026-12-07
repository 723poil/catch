"""출퇴근 기록 창에서 선택 날짜의 수정 이력을 표시한다."""

from AppKit import NSBox, NSBoxSeparator, NSNoBorder, NSScrollView, NSView

from src.application.work_records import WorkRecordDetail
from src.domain.work_dates import SEOUL
from src.presentation.macos.design_system.controls import label
from src.presentation.macos.utils.layout import frame


class WorkRecordHistoryView:
    """이력의 스크롤 영역과 마지막으로 표시한 상세 응답을 관리한다."""

    def __init__(self, parent: NSView, height: float) -> None:
        """수정 폼 아래에 이력 제목과 스크롤 영역을 배치한다."""
        self._detail: WorkRecordDetail | None = None
        history_divider = NSBox.alloc().initWithFrame_(frame(548, height - 386, 320, 1))
        history_divider.setBoxType_(NSBoxSeparator)
        parent.addSubview_(history_divider)
        label(parent, "수정 이력", 548, height - 414, 200, size=13, bold=True)
        self._scroll = NSScrollView.alloc().initWithFrame_(frame(548, 74, 320, height - 506))
        self._scroll.setHasVerticalScroller_(True)
        self._scroll.setAutohidesScrollers_(True)
        self._scroll.setDrawsBackground_(False)
        self._scroll.setBorderType_(NSNoBorder)
        parent.addSubview_(self._scroll)

    def render(self, detail: WorkRecordDetail | None) -> None:
        """같은 상세 응답이면 현재 읽는 위치를 유지한다."""
        if detail == self._detail:
            return

        self._detail = detail
        versions = detail.history if detail else ()
        viewport = self._scroll.frame()[1][1]
        height = max(
            viewport,
            sum(26 + max(1, len(version.changes)) * 20 + 12 for version in versions)
            + (24 if detail and detail.truncated else 0),
        )
        view = NSView.alloc().initWithFrame_(frame(0, 0, 320, height))
        top = height - 4
        if not versions:
            label(view, "수정 이력 없음", 0, top - 24, 300, size=12, secondary=True)
        for version in versions:
            timestamp = (
                version.updated_at.astimezone(SEOUL).strftime("%m.%d %H:%M")
                if version.updated_at
                else "수정 시각 없음"
            )
            label(view, timestamp, 0, top - 20, 300, size=11, bold=True, secondary=True)
            top -= 26
            for change in version.changes:
                text = label(view, change, 0, top - 18, 300, size=12)
                text.setToolTip_(change)
                top -= 20
            top -= 12
        if detail and detail.truncated:
            label(view, "최근 50회 표시", 0, top - 18, 300, size=11, secondary=True)
        self._scroll.setDocumentView_(view)
        view.scrollPoint_((0, max(0, height - viewport)))
