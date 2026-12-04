---
name: maeng-mate
description: Catch MCP로 앱 연결 상태와 오늘의 개인 근무 기록을 조회한다.
---

# Catch

연결된 Catch MCP에서 제공하는 도구 이름을 먼저 확인한다. 서버 접두어는 AI 환경마다 다를 수 있다.

## 개인 조회

| 요청 | 도구 |
| --- | --- |
| 앱 연결 상태 확인 | `get_my_system_status` |
| 서울 기준 오늘의 출근, 휴가, 퇴근 예정 확인 | `get_my_workday` |

- `recorded=false`는 출근 기록이 없다는 뜻이다. `actualDepartureAt`은 사용자가 입력한 실제 퇴근 시각이다. 값이 비어 있으면 퇴근 기록이 없다. `expectedDepartureAt`은 예상 퇴근 시각으로만 안내한다. `calculationState`가 계산 불가이거나 근무 규칙상 휴무일인 `weekend_manual`, `non_workday`이면 퇴근 시각을 추정하지 않는다.
- `overtime`은 사용자가 직접 표시한 추가근무 여부다. `extraWorkLabel`은 평일에는 야근, 주말에는 주말근무로 표시하는 이름이다.

Catch MCP는 조회 전용이다. 근무 기록, Notion, 앱 설정을 바꿔 달라는 요청에는 앱에서 변경하는 방법을 안내한다. 다른 HTTP 경로나 로컬 파일로 쓰기 권한을 우회하지 않는다.

도구가 없거나 인증에 실패하면 앱의 **연동 → MCP**에서 사용 상태와 주소를 확인하고 토큰이 만료되거나 폐기됐는지 살펴보도록 안내한다. 스킬을 설치해도 토큰 발급과 MCP 연결 등록은 별도로 해야 한다. 연결에는 앱에 표시된 HTTP 주소와 발급받은 토큰을 사용한다. 채팅에 토큰을 붙여 넣으라고 요청하거나 `.env`, Keychain, 내부 관리 키를 읽지 않는다.
