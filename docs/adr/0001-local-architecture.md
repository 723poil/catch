# ADR 0001. 로컬 앱 구조

상태: 채택

## 맥락

한 사용자가 Mac에서 업무를 조회하고 출퇴근을 기록하며 알림을 받는다. 수집기와 외부 연동을 교체할 수 있어야 하고, 앱이 재시작해도 기록과 예약이 이어져야 한다.

## 결정

- Python과 잠금 파일로 실행 환경을 고정한다. `src/` 바로 아래에 `domain`(모델, 순수 정책), `application`(유스케이스, 포트), `infrastructure`(저장소, 외부 어댑터), `presentation`(Cocoa, HTTP, MCP), `bootstrap`(설정, 조립, CLI)을 둔다. 업무 규칙은 전략, 시스템 연결은 어댑터로 주입한다.
- 표현 계층은 전송 방식과 화면 환경에 따라 `src/presentation/http/`, `mcp/`, `macos/`로 나눈다. Cocoa의 캘린더와 설정 화면은 각각 `macos/calendar/`, `macos/settings/`에서 관리한다. 유스케이스와 어댑터의 조립 모듈은 `src/bootstrap/composition/`에 모으고 CLI와 패키지 실행 진입점은 기존 위치에 둔다.
- 알림 판정 규칙은 `domain/alerts/`, 설정 검증과 저장 형식 이전은 `application/settings/`, 백업 실행은 `bootstrap/backup/`에 둔다. 인프라 어댑터는 연결 대상에 따라 `local_api_client/`, `slack/`, `macos/`로 나눈다. 루프백 응답 디코더는 오류 코드를 읽고 호출자가 업무별 오류로 변환한다. 여러 Cocoa 화면에서 쓰는 컨트롤은 `presentation/macos/design_system/`가 소유한다.
- 업무 모델과 SDK에 의존하지 않는 공용 순수 함수는 모든 계층에서 `src/utils/`를 통해 사용한다. JSON 타입 검증과 해시 계산이 여기에 속한다. 특정 환경이나 응답 계약에 묶인 유틸은 소유 패키지 아래의 `utils/`에 둔다. 예를 들어 Cocoa 좌표와 레이블 배치는 `presentation/macos/utils/layout.py`, 로컬 API 오류 및 표시 필드 해석은 `infrastructure/local_api_client/utils/api_decoding.py`에서 관리한다.
- 상주 명령 `run`은 API 서버와 수집기를 관리한다. 메뉴바는 인증된 로컬 API를 사용한다. `api`는 서버만, `sync`는 수동 한 번, `mcp`는 stdio 조회만 실행한다. HTTP MCP의 수명은 상주 API에 묶는다. [ADR 0007](0007-mcp-access.md)
- 단독 `api`와 상주 `run`은 역할 잠금을 얻고 루프백 리스너를 확보한 뒤 설정, 오늘 기록, 알림 예약을 보정한다. 포트 충돌 시 보정이 저장되는 일을 막기 위해 확보한 소켓을 Uvicorn에 직접 전달한다. 조립 실패와 서버 종료 시 리스너를 닫는다.
- HTTP는 루프백에 바인딩하고 Bearer 인증을 요구한다. JSON 입력 경로는 허용 바이트 수와 초과 시 오류를 지정한다. 공통 본문 판독기는 실제로 받은 조각의 누적 크기를 확인한 뒤 버퍼에 추가한다. 데이터는 단일 사용자 SQLite 파일에 저장한다. 쓰기는 WAL, 외래키, 짧은 트랜잭션으로 보호하고 읽기 연결은 파일을 만들지 않는다. 작업 스레드마다 연결을 열고 닫으며 외부 요청 동안 DB 트랜잭션을 유지하지 않는다.
- 메뉴바의 동기 로컬 HTTP 어댑터는 `src/infrastructure/local_api_client/local_http.py`에서 인증 헤더, 프록시, 리다이렉트 정책을 공유한다. 각 경로에서 제한 시간, 응답 크기와 오류 변환을 정한다. 공통 JSON 값과 하루 근무 응답은 메뉴바와 MCP에서 같은 디코더로 검증한다.
- 업무 날짜는 Asia/Seoul, 시각은 UTC로 저장한다. 날짜 전용 값은 날짜 그대로 보존한다. 알림, 수집, 근무 기록의 실행과 조회를 분리한다. 초기 스키마 준비와 개발용 이전은 `migrate`에서 수행한다. 테이블 생성, 이전, 인덱스 생성, 버전 기록을 이 순서로 하나의 트랜잭션에서 확정한다. 설치 앱의 갱신은 [ADR 0010](0010-macos-distribution.md)을 따른다.

- DB 준비 검사는 누적 `schema_versions`의 최고 버전이 현재 `SCHEMA_VERSION`과 같을 때만 업무 실행을 허용한다. 상위 버전은 최신 앱 실행을 안내하고, DB가 없거나 버전 이력이 비었거나 구버전이면 `migrate`를 안내한다. 명시적 마이그레이션도 쓰기 트랜잭션의 잠금을 잡은 뒤 모든 DDL보다 먼저 최고 버전을 확인해 상위 버전을 거부한다. 새 DB와 구버전 DB는 기존 절차로 이전한다. 구현은 `src/bootstrap/storage.py`, `src/infrastructure/sqlite/schema.py`다.

- SQLite v18은 목록 소스의 마지막 정상 수집에서 확인한 원본 상태 선택값을 `source_status_options`에 저장한다. 수집 행과 같은 트랜잭션에서 교체하며, 매핑이 일치할 때만 읽는다. 이전 DB의 업무 행은 그대로 두고 다음 정상 수집에서 선택값을 채운다.

## 결과와 검증

별도 DB 서버와 메시지 브로커가 필요 없다. 앱을 종료했거나 Mac이 꺼져 있거나 잠든 동안 정시 수집과 전달은 보장되지 않는다. Notion 원본 편집, 공식 근태 등록, AI 보고, 보관 기간 자동 정리는 제공하지 않는다.

`mise run check`로 Ruff, 포맷, mypy를 검사하고 필요한 동작은 임시 DB, 가상 원천과 실제 앱에서 확인한다. 버전 경계는 운영 DB와 분리한 임시 SQLite 파일에서 준비 검사와 마이그레이션 거부 전후의 스키마, 버전 이력, 사용자 행 보존과 신규, 구버전 이전을 확인한다. 근거 구현은 `src/bootstrap/cli.py`, `src/bootstrap/resident.py`, `src/infrastructure/sqlite/connection.py`다.

임시 DB에서 포트 충돌 전후의 행 보존, 정상 기동 보정과 재시작은 `mise exec -- uv run python -m tests.fixtures.api_startup_pdd`로 확인한다.
