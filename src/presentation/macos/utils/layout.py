"""Cocoa 좌표와 레이블 배치를 계산한다."""

from AppKit import NSTextField


def frame(
    x: float, y: float, width: float, height: float
) -> tuple[tuple[float, float], tuple[float, float]]:
    """Cocoa 프레임은 화면 배율과 무관한 포인트로 정의한다."""
    return ((x, y), (width, height))


def place_label(view: NSTextField, x: float, y: float, width: float, height: float) -> None:
    """글꼴의 실제 권장 높이를 영역 중앙에 배치해 위쪽 쏠림을 막는다."""
    text_height = min(height, view.fittingSize()[1])
    view.setFrame_(frame(x, y + (height - text_height) / 2, width, text_height))
