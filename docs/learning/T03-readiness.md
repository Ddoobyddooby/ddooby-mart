# T03 · DB가 멈췄는데 서버는 왜 200을 반환할까?

[회고 목록](README.md) · [TASKS](../TASKS.md) · [ADR-0001](../adr/0001-nextjs-fastapi.md)

- [당시 결정·검증 메모](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/docs/TASKS.md#L25) · [기반 작업의 검증 기준](../DEVELOPMENT.md) 3절
- 당시 작업 기록 2026-12-10 · claude-2
- [PR #3](https://github.com/Ddoobyddooby/ddooby-mart/pull/3) · [QA 원문](../../.codex-out/T03-review.md)
- 2026-12-21 codex-main 소급 정리. 아래 수치와 판정은 당시 기록이다. 코드 링크는 후속 변경을 포함한 `e148952` 기준이다.

## 1. 동작 흐름과 읽을 코드

`/health/live`는 프로세스의 응답 여부를, `/health/ready`는 `check_database`를 거쳐 읽기 전용 `SELECT 1`이 가능한지를 알려준다. 연동 장애가 나면 준비 상태만 503이 될 수 있다.

- [`apps/api/app/api/health.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/api/health.py)
- [`apps/api/app/db/health.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/db/health.py)
- [`apps/api/tests/test_health.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/test_health.py)

## 2. 무엇이 문제였나

TCP 연결이 살아 있어도 PostgreSQL 응답이 멎을 수 있었다. 호출자의 대기 종료와 DB 작업 종료를 구분하지 않으면 확인 요청이 누적된다. 두 번의 재리뷰 뒤 사용자 예외 승인으로 `d8d2714`에서 단순화했다. 세 번째 검증에서 통과했다.

## 3. 어떤 기준으로 선택했나

사용자는 프로세스당 확인 작업 한 건이 남을 위험을 수용했다. 해당 작업이 끝나기 전에는 새 확인을 쌓지 않고 준비되지 않은 상태로 응답한다. 강제 종료 기한은 배포 환경에서 정한다.

**사후 해설** — Spring Boot Actuator의 상태 그룹처럼 프로세스 재시작과 트래픽 제외를 구분할 수 있다. 대기 시간을 제한해도 백그라운드 작업이 사라졌다고 가정하면 안 된다.

## 4. 검증 결과와 남은 위험

가짜 DB가 응답하지 않을 때 확인 스레드와 DB 연결은 각각 하나, live는 200이었다. 연결 종료 후 슬롯이 회수됐다. 로컬 DB 포함 160건 통과. Render와 Windows의 TCP 동작은 당시 미검증.

**회귀 테스트 읽기** — [`test_ready_endpoint_503_within_budget_when_query_stalls`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/test_health.py#L175). 호출자는 최대 3초만 기다린다. 작업이 남은 동안 추가 확인이 새 연결을 만들지 않는지도 함께 본다.

## 5. 직접 확인하기

`test_health.py`에서 503 경로와 다음 요청을 읽는다. 응답 시각, 작업 종료 시각, 다음 프로브 성공 시각을 나란히 적어 본다. 세 시각이 모두 같을 필요는 없다.
