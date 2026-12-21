지적 있음

# T14a 듀얼 리뷰 (claude-review) · 2026-12-22

- 대상: `feat/T14a-extraction-recovery` `57bad4e`, 기준 `0ff049a` (`git diff 0ff049a 57bad4e`, 23파일)
- 유형: 듀얼 리뷰(WORKFLOW 8.8). codex-main 결과는 읽지 않고 작성했다
- 방법: migration·`extraction/`(service·repository·budget·provider·router)·`db/connection.py`·계약 5.8·스키마 5.4 정독, `.codex-out/T14-test-plan.md` T14a P0 대조. claude-2 worktree(`57bad4e`, clean)에서 읽기 전용으로 `uv run pytest -q tests/test_extraction_budget.py tests/test_extraction_provider.py tests/test_extraction_output.py` → 223 passed
- DB 테스트는 다시 돌리지 않았고 요청서의 CI(run 50738132022, api-db 2210 passed, skip 0)를 따랐다. 실제 OpenAI 호출 없음
- 요청서의 claude-main 전제(usage 없는 4xx·5xx 예약액 사용, 결과 불명·만료 예약 유지, current_attempt_id nullable, 백필 없음, 503 우선, 목록 GET 만료 없음)는 리뷰 대상에서 뺐다

## 판정

**반영 보류 없음.** S0~S2 없음, S3 2건.

## 중점 항목 확인

| # | 항목 | 결과 |
|---|---|---|
| ① | 늦은 결과·대체 호출·실패 기록의 시도 식별자 차단 | 확인. 저장(`_save`→`lock_current` FOR UPDATE + `mark_pending_review` 조건), 실패(`mark_failed`), 호출 표시(`lock_current`+`mark_called`)가 모두 `status='PROCESSING' and current_attempt_id = 이 시도`로 막힌다. 대체 호출 전 `may_fallback`이 새 연결로 만료를 판정하고 `is_current`를 본다. 만료(`expire`)와 저장이 겹치면 행 잠금 + READ COMMITTED 재평가로 한쪽만 커밋된다. 만료 뒤 새 시도 B가 있어도 A는 덮어쓰지 못한다 |
| ② | 3회 한도·되돌리기·키 지문·동시 재시도 | 확인. 앱(`begin_attempt`: 수집 `FOR UPDATE` 안에서 `called` 시도 수 ≥ 3 거부)과 트리거(`new.status='PROCESSING'`일 때 같은 count ≥ 3 거부)가 같은 조건이다. 재시도 가능 사유 목록(`RETRYABLE` + `auth_error`)과 되돌리기 사유(`BlockReason` 14종)가 트리거 목록과 일치한다. auth_error는 현재 시도의 `key_fingerprint`(호출 때 기록)와 현재 키 지문 비교. 동시 재시도는 행 잠금으로 1승자, 패자는 PROCESSING을 보고 409 |
| ③ | 예약·정산·해제 원자성, 한도, 올림·내림, KST 월 | 확인. 예약은 전이와 같은 트랜잭션에서 월 원장 `FOR UPDATE` 뒤 `used + reserved + 기본·대체 최대액 ≤ 한도`, 넘으면 전체 롤백. 정산·해제는 호출 기록 `status='RESERVED' FOR UPDATE` → 원장 잠금 → 함께 갱신이라 같은 호출을 두 번 정산하지 않는다. 비용 `ROUND_CEILING`, 한도 `ROUND_FLOOR`. 귀속 월은 `timestamptz at time zone 'Asia/Seoul'`로 세션 시간대 무관, 정산은 예약의 월로 |
| ④ | 외부 호출 중 DB 연결 미보유, 연결 실패·커밋 불명 | 확인. `Connector`로 전이 커밋 → 연결 닫기 → 호출 → 정산·판정·저장마다 새 연결. 커밋 불명은 `Connector`가 503으로 바꾸고 관문·호출 없음(테스트 `test_reservation_commit_unknown_never_sends`) |
| ⑤ | T13 회귀 | 문제 없음. 관문 경로(`load_ai_inputs(..., {PROCESSING})`)·`store: False`·키는 헤더만·구조/검수 분리·조회 일관성 그대로. usage는 `type(t) is int and t >= 0`만 믿는다(불리언 제외). 로그에 키·원문 추가 없음 |
| ⑥ | migration·권한·RLS·문서 일치 | 확인. 순환 FK(`collections (current_attempt_id, id)` → `extraction_attempts (id, collection_id)`)는 deferrable이라 시도 INSERT → 수집 UPDATE 순서와 맞고, 다른 수집의 시도를 끼울 수 없다. 새 FK 모두 선행 인덱스 있음. `app_api`는 세 표에 SELECT + 열 단위 INSERT/UPDATE, DELETE 없음, RLS 켜짐. 잠금 순서(수집 → 시도, 호출 기록 → 월 원장)에 순환 없음. 계약 5.8과 코드는 일치(상태 메모만 S3-2) |

T14a P0(테스트 전략)도 테스트 이름 기준으로 대응 항목이 있다: 사유 전수 재시도 판정, 3회+이력, 동시 재시도, 되돌리기 후 재시작, 9:59/10:00/10:01 만료, 진입점별 만료, 만료 뒤 늦은 결과, 한도 경계·마지막 잔액 경합, 호출별 정산, 결과 불명 예약 유지, 호출 중 DB 연결 없음, KST 월 경계·세션 시간대, 커밋 불명 무송신. (기존 cancel 삭제 위험은 PR #31로 이미 고쳐져 이번 범위 밖)

## 지적

### S3-1 외부로 보내지 않은 시도의 예약이 영원히 RESERVED로 남을 수 있다
- 파일: `apps/api/app/modules/extraction/service.py:286-301`(관문·`mark_called` 단계), `repository.py:147-163`(`expire`)
- 재현 조건: 전이·예약을 커밋한 뒤 `called = true` 전에 예상 밖 예외가 난다 — 예: 관문 안의 차단 밖 예외(Storage 클라이언트 오류 등), 관문 뒤 `lock_current` 트랜잭션의 DB 연결 끊김, 프로세스 종료. 수집은 10분 뒤 `expired`가 되지만 `expire`는 예약을 건드리지 않아 그 시도의 기본·대체 예약이 그 달 `reserved_micro`에 계속 남는다
- 영향: 이 시도는 **외부로 보내지 않았다는 것이 DB에 남아 있다**(`called = false`). 계약 5.8.4 "결과 불명·만료 → 해제하지 않음" 전제는 보냈을 수 있는 경우의 보수성인데, 이 경우는 결과 불명이 아니다. 1건당 최대 약 $0.136(10장, luna+terra 예약 합) → 월 $5 한도에서 약 37건이면 그 달 새 추출이 전부 `budget_exceeded`. 되돌릴 운영 수단이 없다(다음 달까지). DB 장애가 잦은 날 실제로 생길 수 있는 경로다
- 제안: `expire`에서 만료시킨 시도가 `called = false`면 그 시도의 `RESERVED` 예약을 `RELEASED`로 바꾸고 원장 `reserved_micro`를 같이 빼기(같은 트랜잭션, 원장 잠금). `called = true`인 시도는 지금처럼 유지. DB 테스트 1건(관문 단계 예외 → 10분 뒤 만료 → 예약 해제, `called = true`면 유지). 전제를 바꾸는 것이라 claude-main 판단 사항이다 — 유지하겠다면 계약 5.8.4 표에 "보내지 않은 것이 확실해도 예외로 끝나면 해제하지 않음"을 명시

### S3-2 계약·스키마 상태 메모가 CI 결과와 맞지 않는다
- 파일: `docs/api/contract.md` 5.8 상단 상태 줄, `docs/db/schema.md:562`("리뷰 전. DB 테스트는 CI api-db에서 확인 필요(이 PC에 DB 없음)"). 덧붙여 `docs/db/schema.md:514`(T13 5.3)의 "듀얼 리뷰 1차 수정 중"도 T13 병합 뒤 그대로다
- 제안: 반영 시 CI run 50738132022 통과로 갱신(T13 재리뷰 S3-4와 같은 종류)

## 참고(지적 아님, 확인 필요)

- **최대 예상 토큰**: 이미지당 4,000 입력 토큰은 T13 스모크 1장(2,287) 근거다. `detail: high`·긴 변 4096 이미지에서 `gpt-6-luna`의 실제 이미지 토큰이 이보다 클 수 있는지는 확인 필요. 커지면 한도가 절대 상한이 아니게 될 뿐(계약에 명시됨) 무결성 문제는 아니다 — T20
- **요청 시간**: 호출 중 DB 연결은 안 쥐지만 HTTP 요청 자체는 최대 약 2×125초 걸린다. 배포 프록시 제한은 R01(계약 5.8.6과 같음)
- **전체 만료(`expire_stale(conn, None)`)**: 여러 행을 임의 순서로 잠그므로 T14b에서 동시 요청과 교착 가능성을 한 번 볼 것(이번 범위에선 호출처 없음)

## 반영 보류

없음. S3-1은 claude-main 판단(고치거나 계약에 명시)으로 처리하면 된다.

## 재리뷰 1

통과

- 대상: `73ade28`, 수정 범위 `git diff 57bad4e 73ade28`(10파일). codex-main 결과는 읽지 않고 작성했다
- 실행: claude-2 worktree(`73ade28`, clean)에서 읽기 전용으로 단위 테스트(budget·provider·output) 223 passed. DB 테스트는 CI(run 50741855365, api-db 2220 passed)를 근거로 했다. 실제 OpenAI 호출 없음

| 1차 지적 | 결과 |
|---|---|
| S3-1 보내지 않은 시도의 예약 | **해결.** `repository.release_on_expiry`: 만료 UPDATE와 같은 트랜잭션(수집 행 잠금 안)에서 `called = false`면 RESERVED 전부, `called = true`면 call 2의 RESERVED만 해제하고 원장에서 뺀다. 진행 중일 수 있는 기본 호출과 승인된 대체(APPROVED)는 남긴다. 테스트 `test_expiry_releases_reservations_of_attempt_never_sent` 추가 |
| S3-2 상태 메모 | contract 5.8·schema 5.4(562행)가 CI 통과 + "1차 수정 중"으로 갱신. schema 514행(T13)도 "main 병합"으로 갱신 |

이번에 새로 들어간 수정(codex 지적분)도 확인했다. 지적 없음:
- **재시도·되돌리기 `attempt_id`**: `lock_collection`(FOR UPDATE) 직후 다른 판정·예약보다 먼저 대조하고, 다르면 409 `attempt_mismatch`. 같은 실패에 대한 중복 요청은 잠금 순서상 두 번째가 새 시도 ID를 보고 거부된다. 시도 기록 전 행·되돌린 뒤(null)는 null로 맞춘다. `expire_stale`는 `current_attempt_id`를 바꾸지 않아 만료 뒤 재시도도 클라이언트의 ID와 맞는다. 본문 필수 필드 추가는 관리자 API breaking이며 웹 사용 전이라(T16) 계약 7.1 기준 claude-main 승인 범위다
- **조회 스냅샷**: `_read`가 `conn.transaction()` 첫 문장으로 `set transaction isolation level repeatable read`를 실행한 뒤 수집·횟수·이력·후보를 한 스냅샷으로 읽는다. 호출처(get·start·retry·revert·_process)는 모두 열린 트랜잭션 밖에서 부르므로 세이브포인트 안에서 SET이 실패하는 경로가 없다
- **대체 송신 승인**: `may_fallback`이 한 트랜잭션에서 `expire` → `lock_current`(FOR UPDATE) → call 2 `RESERVED→APPROVED`. 만료가 먼저면 승인 0건이고 대체 예약은 만료가 해제한다. 승인이 먼저면 APPROVED라 만료가 해제하지 않는다. 정산·해제(`lock_reservation`·`settle_reservation`)는 APPROVED도 받는다. 잠금 순서(수집 → 호출 기록 → 월 원장, 정산은 호출 기록 → 월 원장)에 순환이 없다. 승인 트랜잭션이 503으로 실패하면 call 2는 RESERVED로 남지만 만료 때 위 규칙으로 해제된다
- migration: `status` CHECK에 APPROVED 추가, `settled_at` 일관성 CHECK도 같이 고쳐졌다

## 반영 보류 (재리뷰 1)

없음(1차에도 없었음). claude-review 쪽 남은 지적 없음. 1차 "참고"(이미지당 예상 토큰 T20, 배포 프록시 시간 제한 R01, 전체 만료의 교착 점검 T14b)는 그대로 남는다.
