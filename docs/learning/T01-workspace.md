# T01 · 앱 키가 왜 로컬 DB 관리 화면에 전달됐을까?

[회고 목록](README.md) · [TASKS](../TASKS.md) · [ADR-0001](../adr/0001-nextjs-fastapi.md)

- [당시 결정·검증 메모](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/docs/TASKS.md#L12) · [기반 작업의 검증 기준](../DEVELOPMENT.md) 3절
- 당시 작업 기록 2026-12-10 · claude-main
- [PR #2](https://github.com/Ddoobyddooby/ddooby-mart/pull/2) · [QA 원문](../../.codex-out/T01-review.md)
- 2026-12-21 codex-main 소급 정리. 아래 수치와 판정은 당시 기록이다. 코드 링크는 후속 변경을 포함한 `e148952` 기준이다.

## 1. 동작 흐름과 읽을 코드

한 저장소에서 웹과 API를 따로 실행할 수 있게 했다. 루트 명령 → workspace별 스크립트 → 로컬 Supabase 순으로 환경을 확인한다. `db:reset`은 로컬 전용이지만 데이터를 지우므로 실습에 쓰지 않는다.

- [`package.json`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/package.json)
- [`supabase/config.jsonc`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/supabase/config.jsonc)
- [`pnpm-workspace.yaml`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/pnpm-workspace.yaml)

## 2. 무엇이 문제였나

개발 셸에 앱 키가 있으면 로컬 Studio도 읽을 수 있었다. QA가 S2로 지적했다. `4d37f00`에서 Studio의 키 설정을 제거했다. 담당자가 더미 값을 넣어 실행한 후 컨테이너의 해당 값이 비었음을 확인했고 재리뷰를 통과했다.

## 3. 어떤 기준으로 선택했나

사용자는 우선 로컬 DB 하나를 공유하기로 했다. 독립 배포를 유지하면서 계약을 함께 바꾸는 선택은 ADR-0001에 남아 있다. DB까지 작업 트리별로 나눌지는 T04로 넘겼다.

**사후 해설** — 작업 트리가 달라도 DB와 환경변수는 공유될 수 있다. 설정을 지웠어도 다른 탭의 reset이 내 테스트 데이터를 지울 수 있으므로 작업자와 실행 시점을 정해야 한다.

## 4. 검증 결과와 남은 위험

로컬 시작·초기화·중지와 포트 확인 성공. 최초 루트 검사 종료 값은 0이었으나 실행할 앱이 없었다. Windows 동작은 당시 미확인.

**설정 읽기** — [`studio`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/supabase/config.jsonc#L110). Studio 설정과 앱 설정의 경계를 확인한다. 실제 키는 출력하지 않는다.

## 5. 직접 확인하기

`pnpm -r list --depth -1` 결과와 루트 `test`·`api:test`를 비교한다. Python 테스트는 JS 재귀 실행 대상에 없고 uv 명령으로 따로 실행한다. Spring의 멀티모듈 빌드처럼 어느 모듈이 검사 대상인지 먼저 확인한다.
