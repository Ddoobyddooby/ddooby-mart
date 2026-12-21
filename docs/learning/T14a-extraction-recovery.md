# T14a · 실패한 AI 추출을 다시 돌려도 돈과 결과가 꼬이지 않으려면?

[회고 목록](README.md) · [TASKS](../TASKS.md) · [ADR-0005](../adr/0005-ai-extraction.md) · [ADR-0006](../adr/0006-ai-budget-reservation.md)

- 2026-12-21 · claude-main 작성 · 구현 claude-2 · [PR #32](https://github.com/Ddoobyddooby/ddooby-mart/pull/32)(브랜치 `feat/T14a-extraction-recovery`, 48e08fa → ebd3b9b)
- 관련: [SPEC](../../SPEC.md) F-09 · TASKS T14 사용자 결정·claude-main 확정 메모 · [계약 5.8절](../api/contract.md) · [스키마 5.4절](../db/schema.md) · [사전 테스트 전략](../../.codex-out/T14-test-plan.md) · QA 원문 [codex-main](../../.codex-out/T14a-review.md) · [claude-review](../../.claude-out/T14a-review.md)
- 이제 관리자는 실패한 추출을 수동으로 다시 돌리거나(수집당 외부 호출 시도 총 3회), 가림 문제로 막힌 수집을 `UPLOADED`로 되돌릴 수 있다. 10분 넘게 `PROCESSING`에 멈춘 수집은 다음 요청 때 `FAILED expired`가 된다. 실호출은 KST 월 $5 한도 안에서 호출 전에 예약하고 실제 토큰으로 정산한다. 아직 안 되는 것: 저장소 청소(T14b), 웹 화면(T16), 실제 OpenAI 재시도·대체 호출 확인, 배포 프록시 시간 제한 확인.
- 코드 링크는 `aa90b95` 기준이다.

## 1. 목적과 동작 흐름

T13은 한 번 실패하면 되돌릴 길이 없었고, 처리 중 서버가 죽으면 `PROCESSING`에 영원히 남았으며, 실호출 비용에 상한이 없었다. 완료 기준은 재시도·되돌리기·만료·비용 한도를 동시 요청까지 포함해 DB 테스트로 검증하는 것이다.

대표 입력: `timeout`으로 `FAILED`가 된 수집에 관리자가 `POST …/extraction/retry {attempt_id}`를 보낸다.

1. **검증** — AI 설정·예산 설정이 없으면 상태를 바꾸기 전에 503. 만료 판정(`expire_stale`) 뒤 수집 행을 잠그고, 보낸 `attempt_id`가 현재 시도와 다르면 409 `attempt_mismatch`(`_check_attempt`). 재시도 가능 사유·남은 횟수를 확인한다(`_check_retry`).
2. **예약** — 같은 트랜잭션에서 그 달 원장 행을 `FOR UPDATE`로 잠그고 기본+대체 호출의 최대 예상액을 예약한다(`_reserve`). 넘으면 409 `budget_exceeded`. 새 시도 행을 만들고 `PROCESSING`으로 커밋한다.
3. **호출** — DB 연결을 반납한 뒤 모델을 부른다(`_run`). 대체 호출 전에는 새 연결에서 시도가 아직 현재인지 확인하고 대체 예약을 승인한다.
4. **저장** — 새 연결로 현재 시도를 잠가 확인한 뒤 호출마다 정산하고(`_settle`) 결과를 저장한다(`_save`). 시도가 바뀌었으면(만료 뒤 새 시도) 결과를 버린다.

읽을 코드:
- [`service.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/aa90b9529c31ceca48c7e13389cb40c7c373e042/apps/api/app/modules/extraction/service.py#L155) — `expire_stale`·`_reserve`·`begin_attempt`·`_run`·`_settle`·`_read_snapshot`
- [`repository.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/aa90b9529c31ceca48c7e13389cb40c7c373e042/apps/api/app/modules/extraction/repository.py#L148) — `expire`·`release_on_expiry`·`approve_fallback`·`lock_month`
- [`budget.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/aa90b9529c31ceca48c7e13389cb40c7c373e042/apps/api/app/modules/extraction/budget.py#L40) — micro-USD 올림 계산, 최대 예상액, 키 지문
- [migration](https://github.com/Ddoobyddooby/ddooby-mart/blob/aa90b9529c31ceca48c7e13389cb40c7c373e042/supabase/migrations/20261222090000_t14a_extraction_recovery.sql) — `extraction_attempts`·`ai_budget_months`·`ai_usage_logs`, `collections.current_attempt_id` 복합 지연 FK

## 2. 실제로 막힌 지점과 해결 과정

모두 실제 발생한 결함이다(CI 실패 또는 독립 리뷰 지적).

| 증상 | 원인·증거 | 수정 | 회귀 테스트 |
|---|---|---|---|
| CI api-db 3건 실패(48e08fa) | 새 테이블에 `created_at` 기본값 없음. 재시도 404 기대 테스트가 503을 받음 — 테스트가 틀림(시작과 같이 AI 설정 확인이 존재 확인보다 먼저). 선언한 오류 상태 미관측 | 57bad4e | CI run 50738132022, 2210 passed |
| **S1** 같은 실패에 대한 동시 재시도가 두 번 송신(codex-main 반영 보류) | 두 요청이 같은 `FAILED`를 보고 각자 새 시도를 시작할 수 있었다 | d54a535 — 본문 `attempt_id` 필수, 잠금 직후 현재 시도와 대조 | [`test_duplicate_retry_of_same_failure_is_refused`](https://github.com/Ddoobyddooby/ddooby-mart/blob/aa90b9529c31ceca48c7e13389cb40c7c373e042/apps/api/tests/db/test_extraction_recovery_api.py#L875) · [`test_concurrent_retry_has_one_winner`](https://github.com/Ddoobyddooby/ddooby-mart/blob/aa90b9529c31ceca48c7e13389cb40c7c373e042/apps/api/tests/db/test_extraction_recovery_api.py#L277) |
| **S2** 조회의 상태·사용 횟수와 시도 이력이 다른 시점 | 여러 SELECT가 READ COMMITTED로 각각 읽음 | d54a535 — REPEATABLE READ 한 스냅샷 | [`test_read_is_one_snapshot`](https://github.com/Ddoobyddooby/ddooby-mart/blob/aa90b9529c31ceca48c7e13389cb40c7c373e042/apps/api/tests/db/test_extraction_recovery_api.py#L981) |
| **S2** 대체 호출 승인과 만료 경합 | 만료가 대체 예약을 해제한 직후 승인이 송신할 수 있었다 | d54a535 — 승인을 수집 행 잠금 아래에서 만료와 직렬화 | [`test_fallback_approval_and_expiry_are_serialized`](https://github.com/Ddoobyddooby/ddooby-mart/blob/aa90b9529c31ceca48c7e13389cb40c7c373e042/apps/api/tests/db/test_extraction_recovery_api.py#L1039) |
| **S3-1** 외부로 안 보낸 시도의 예약이 영원히 `RESERVED`(claude-review) | 만료가 `called=false` 시도 예약을 해제하지 않음 | d54a535 — 만료와 같은 트랜잭션에서 해제(claude-main 결정) | [`test_expiry_releases_reservations_of_attempt_never_sent`](https://github.com/Ddoobyddooby/ddooby-mart/blob/aa90b9529c31ceca48c7e13389cb40c7c373e042/apps/api/tests/db/test_extraction_recovery_api.py#L1129) |
| CI 2건 실패(d54a535): 사용 기록 4행 기대, 2행 | 테스트 기대값 오류 — 그 테스트 설정에 대체 모델이 없음 | 73ade28 — 진 요청 전후 행 비교로 변경 | CI run 50741855365, 2220 passed |
| **재리뷰 1 S2** 되돌리기 응답에 직후 새 시도가 섞임 | 커밋 뒤 별도 조회로 응답을 만듦 | ebd3b9b — 응답을 같은 잠금 트랜잭션에서 생성 | [`test_revert_response_is_built_under_its_own_lock`](https://github.com/Ddoobyddooby/ddooby-mart/blob/aa90b9529c31ceca48c7e13389cb40c7c373e042/apps/api/tests/db/test_extraction_recovery_api.py#L1153) |

공통점: 상태를 "읽고 → 판단하고 → 쓰는" 사이에 다른 요청이 끼어드는 경합이었다. 단위 테스트로는 안 보였고 두 연결을 쓰는 DB 테스트에서 재현했다.

## 3. 결정이 필요했던 순간

**사용자 확정(2026-12-21)** — 두 PR로 분리(T14a/T14b), 재시도는 관리자 수동만·수집당 3회, `PROCESSING` 10분 초과 만료, KST 월 `AI_MONTHLY_BUDGET_USD`($5) 호출 전 예약 → 실제 토큰 정산, 관리자 우회 없음.

**claude-main 기술 판단** (근거: TASKS T14 확정 메모)
- 시도 횟수는 외부 호출까지 간 시도만 센다. 관문 차단 실패는 재시도가 아니라 되돌리기(`FAILED→UPLOADED`, 차감 없음)로 가림을 고친 뒤 다시 시작한다.
- `auth_error`는 실패 때 키 지문(sha256 앞부분)과 현재 키 지문이 다를 때만 재시도한다. 키 자체는 저장하지 않는다.
- 만료는 워커 없이 그 수집의 상세 조회·시작·재시도·되돌리기 요청과 T14b 정리 실행에서 조건부 UPDATE로 판정한다. 수집 목록 GET은 판정하지 않는다. 별도 워커 안을 비교한 기록은 없다(`확인 필요`). 사후 해석으로는 백그라운드 실행 기반이 아직 없고, 조건부 UPDATE만으로 중복 반영이 막힌다.
- 외부 호출 중에는 DB 연결을 쥐지 않는다(최대 약 2×125초 동안 연결·잠금을 점유하지 않기 위해).
- 결과 불명·만료 시도의 예약과, 송신 후 사용량 없는 4xx·5xx는 예약액을 사용으로 본다(보수적). 실제 과금 여부는 `확인 필요`.
- 비용 장부 구조(예약 원장)는 여러 태스크(T19 사용량 화면, T20 실측)에 영향을 주어 [ADR-0006](../adr/0006-ai-budget-reservation.md)으로 기록했다.

**미결** — 배포 프록시 요청 시간 제한(배포 단계), 예상 토큰 상수(기본 4,000+이미지당 4,000/출력 16,000) 조정(T20 실측).

## 4. 검증과 남은 위험

- 최종 커밋 ebd3b9b: CI 수동 실행 run 50743990513 4잡 성공, api-db **2221 passed**·skip 0. 로컬(Windows) ruff·pyright·pytest 684 passed, 웹 typecheck·lint·test 523·contract:check. PR #32 체크 4개 통과.
- QA: DB 변경·비용 계산이라 독립 리뷰에서 **듀얼 리뷰**로 상향. 1차 codex-main 반영 보류(S1, S2 2건), claude-review S3 2건 → 수정 → 재리뷰 1 claude-review 통과, codex-main 보류 해제·새 S2 1건 → 재리뷰 2 codex-main 통과.
- 미확인: 실제 OpenAI 재시도·대체 호출, 4xx·5xx 실제 과금, 배포 프록시 시간 제한, 로컬 DB 테스트(이 PC는 Docker 없음, CI로만), macOS. 기존 Windows 전용 `test_export_ignores_machine_settings` 4건 실패는 T14a와 무관.
- 넘김: T14b(codex-main 조율) 정리 실행은 `expire_stale(conn, None)` 사용. T16 웹은 재시도·되돌리기 때 `current_attempt_id`를 보내야 한다. T19 사용량 화면은 `GET /admin/ai-usage`를 쓴다.

## 5. 다음에 활용할 지식

- **시도 식별자로 하는 낙관적 확인** — 클라이언트가 "내가 본 시도"(`attempt_id`)를 보내고, 서버는 행을 잠근 직후 현재 값과 비교한다(`_check_attempt`). 늦게 도착한 결과도 같은 방식으로 버린다. Spring/JPA의 `@Version` 낙관적 잠금과 같은 생각이지만, 여기서는 버전 번호 대신 시도 행의 UUID를 쓰고 `SELECT … FOR UPDATE`(JPA `PESSIMISTIC_WRITE`)와 함께 쓴다.
- **예약 원장** — 카드 승인(가승인 → 매입)처럼 호출 전에 최대액을 잡고 끝나면 실제액으로 바꾼다. 월 원장 한 행을 잠그므로 마지막 잔액을 두 요청이 함께 쓰지 못한다([`test_reservations_for_the_last_balance_are_serialized`](https://github.com/Ddoobyddooby/ddooby-mart/blob/aa90b9529c31ceca48c7e13389cb40c7c373e042/apps/api/tests/db/test_extraction_recovery_api.py#L605)).
- **조회 스냅샷** — 여러 SELECT로 한 응답을 만들면 REPEATABLE READ로 묶어야 서로 맞는다. Spring이라면 `@Transactional(isolation = REPEATABLE_READ, readOnly = true)`.
- 유지할 점: 경합 지적마다 두 연결 DB 테스트를 먼저 만들고 고쳤다. 바꿀 점: 설계 단계에서 "읽기 → 판단 → 쓰기" 지점마다 잠금 대상을 표로 적어 두면 리뷰 왕복을 줄일 수 있었다.
- 실습: `test_concurrent_retry_has_one_winner`에서 `_check_attempt` 호출을 지우고 실행해 본다. 예상 결과: 두 요청이 모두 200을 받거나 사용 기록이 두 배가 되어 실패한다(직접 실행 전 예상이며 `확인 필요`).
