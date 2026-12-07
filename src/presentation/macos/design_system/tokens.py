"""macOS 화면이 공유하는 레이아웃과 글자 크기를 포인트 단위로 정의한다."""

# 설정 화면 간격 체계(pt). 설정 카드는 모두 이 값으로 배치한다.
CARD_PADDING = 16.0  # 카드 안쪽 상하좌우 여백이며 페이지 좌우 여백과 같다.
CARD_GAP = 12.0  # 카드 사이 간격
CARD_WIDTH = 552.0  # 설정 페이지 폭 584에서 좌우 여백을 뺀 카드 폭
CARD_TITLE = 20.0  # 카드 제목 줄 높이
CARD_TITLE_GAP = 0.0  # 카드 제목과 첫 줄 사이. 줄 자체에 위아래 여백이 있어 따로 두지 않는다.
# 시스템 설정의 묶음 목록처럼 한 줄은 44pt이고 줄끼리 맞붙어 경계에 구분선만 긋는다.
FORM_ROW = 44.0  # 입력 한 줄 높이(위아래 여백 포함)
FORM_ROW_GAP = 0.0  # 입력 줄 사이 간격
CARD_BOTTOM = 4.0  # 마지막 줄 아래 여백. 줄 안쪽 여백과 합쳐 위쪽 여백과 비슷하게 보인다.
FORM_LABEL_WIDTH = 112.0  # 왼쪽 항목 이름 칸 폭
FORM_CONTROL_X = CARD_PADDING + FORM_LABEL_WIDTH  # 입력이 시작하는 x
# 테두리 있는 버튼은 프레임 안쪽에 6pt 여백을 두고 그려지므로, 오른쪽 끝을 맞출 때 그만큼 바깥으로 민다.
BUTTON_BEZEL_INSET = 6.0


# 켜고 끄는 선택 칩(요일·알림 시각)의 높이·모서리·글자 크기와 칩 사이 간격이다.
CHIP_HEIGHT = 22.0
CHIP_RADIUS = 6.0
CHIP_FONT = 12.0
CHIP_GAP = 6.0

# 테두리 버튼·선택 메뉴의 기본 프레임 높이다.
BUTTON_HEIGHT = 26.0
ICON_BUTTON_WIDTH = 30.0
# 메뉴바 목록은 상태 아이콘 뒤 같은 위치에서 제목을 시작한다.
LIST_TITLE_X = 40.0
LIST_TITLE_SIZE = 13.0
LIST_METADATA_SIZE = 11.0

# 카드 머리의 아이콘(x=30) 뒤 제목 위치다. 심볼은 19pt 칸보다 작게 그려지므로 칸 끝보다 앞당긴다.
ENTRY_TITLE_X = 50

PAGE_TOP = 8.0
PAGE_WIDTH = CARD_WIDTH + 2 * CARD_PADDING
FIELD_HEIGHT = 22.0
SWITCH_WIDTH = 40.0
BADGE_HEIGHT = 20.0
