"""차시별 표 편집에서 부모 정렬 메뉴에 표시할 항목과 선택 상태를 구성한다."""

from dataclasses import dataclass

type ParentOrder = tuple[str, str | None]


@dataclass(frozen=True)
class ParentSortOptions:
    """메뉴 문구와 저장값을 같은 순서로 보관한다."""

    entries: tuple[tuple[str, ParentOrder], ...]
    selected_index: int
    show_parent_label: bool


def parent_sort_options(
    saved: dict[str, object],
    schema_numbers: tuple[str, ...] | None,
    current: ParentOrder | None,
) -> ParentSortOptions:
    """편집 중인 선택을 우선하고, 사라진 칼럼도 기존 연결로 표시한다."""
    raw_number = saved.get("parentNumberProperty")
    number = raw_number if isinstance(raw_number, str) else None
    legacy = "roundTitleProperty" in saved
    order = str(saved.get("parentOrder", "legacy" if legacy else "none"))
    selected = current if current is not None else (order, number)
    show_label = saved.get("parentLabel", legacy) is True

    entries: list[tuple[str, ParentOrder]] = [
        ("부모 정렬 없음", ("none", None)),
        ("제목에서 ‘차’ 앞 숫자 읽기", ("suffix", None)),
    ]
    if order == "legacy":
        entries.append(("제목의 첫 숫자 (기존 설정)", ("legacy", None)))

    # 조회 전에는 저장된 칼럼을 후보로 쓰고, 조회 후에는 빈 스키마도 그대로 반영한다.
    numbers = (
        schema_numbers if schema_numbers is not None else ((number,) if number is not None else ())
    )
    entries.extend((f"숫자 칼럼 · {name}", ("column", name)) for name in numbers)

    for index, (_, value) in enumerate(entries):
        if value == selected:
            return ParentSortOptions(tuple(entries), index, show_label)

    if selected[0] != "column" or selected[1] is None:
        return ParentSortOptions(tuple(entries), 0, show_label)

    entries.append((f"누락된 숫자 칼럼 · {selected[1]}", selected))
    return ParentSortOptions(tuple(entries), len(entries) - 1, show_label)
