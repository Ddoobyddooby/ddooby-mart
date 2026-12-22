# ADR-0010 · 검수 확정은 DB가 전이·버전·이력을 강제하고, 승인은 관리자가 본 상품·버전으로 한 번에 한다

- 상태 — 채택
- 2026-12-22 · 제안 claude-2(트리거 기록·정수 버전·이중 강제), codex-review(승인 요청에 본 상품 싣기 권고) · 결정 claude-main(T16 범위, 승인 재설계 채택) · 근거 TASKS T16 범위 확정 메모, [계약 5.12절](../api/contract.md), QA 원문 [codex-review](../../.codex-out/T16-review.md)·[claude-review](../../.codex-out/T16-review-claude.md)
- 관련: [T16 회고](../learning/T16-review-screen.md) · [PLAN](../PLAN.md) 데이터 흐름(검수/승인) · 이전 [ADR-0005](0005-ai-extraction.md)(추출 결과 격리)·[ADR-0008](0008-matching-recommendation.md)(추천은 미리 선택만, 대체하지 않음)

## 배경과 결정할 질문

T16은 AI 추출 후보를 관리자가 고치고 상품을 확정해 승인하는 단계다(SPEC F-09). 승인된 품목은 T17에서 공개 가격이 되므로, 관리자가 확인하지 않은 값이나 상품이 승인으로 넘어가면 잘못된 가격이 공개된다(BR-001·BR-005). 여러 관리자가 같은 수집을 동시에 볼 수 있고, T14a의 재시도·되돌리기·가림 변경도 같은 수집을 바꾼다. 질문은 두 가지다. (1) 상태 전이·버전·처리 이력을 어디서 강제할까? (2) 추천(미리 선택)된 상품을 언제, 어떤 요청으로 확정할까?

## 검토한 선택지

| 선택지 | 기준별 이점과 비용 | 채택 또는 기각 근거 |
|---|---|---|
| A. 전이·버전·이력을 API 서비스에서만 처리 | 규칙이 한곳에 있다. 다른 쓰기 경로(직접 SQL, 이후 태스크)가 빠뜨릴 수 있다 | 기각 — 이력 누락을 막을 수 없다(claude-2 1단계 보고) |
| B. DB 트리거가 전이·버전 증가·이력 기록을 강제, API는 같은 규칙을 먼저 검사해 오류를 알려 준다 | 어떤 경로로 바꿔도 이력이 남는다. 승인 규칙이 API·DB 두 곳에 있어 어긋날 수 있다 → 대조 테스트로 묶는다 | **채택** |
| C. 화면이 승인 직전에 품목마다 `PATCH`로 상품을 확정하고 새 버전으로 승인 | 계약상 가능했다(026db08). 품목마다 요청 1번, 승인이 실패해도 확정만 남아 원자적이지 않다. 체크·추천이 옛 버전이어도 새 버전으로 보내 버전 검사를 통과했다(리뷰 S1-1·S1-2) | 기각(bba8954에서 삭제) |
| D. 승인 요청이 품목마다 `{item_id, version, product_id}`(관리자가 본 상품)를 싣고, 한 트랜잭션에서 상품 확정 → 승인 | 요청 1번, 전부 성공 아니면 전부 실패. 서버는 추천을 스스로 고르지 않는다. 승인 요청 본문이 026db08과 달라진다(main에는 없던 API) | **채택** — codex-review 권고, claude-main 결정 |

## 결정과 결과

- `collection_items`에 정수 `version`을 두고 트리거가 올린다(`updated_at`이 없는 표라 빠뜨릴 수 없는 값이 필요했다). 전이 규칙은 `collection_items_review_rules`, 활성 상품·내용량 검사는 같은 이름의 트리거 `collection_items_product_active`, 이력은 `collection_items_write_log`가 `review_logs`에 남긴다([migration](../../supabase/migrations/20261225090000_t16_review.sql)). `review_logs`는 불변이고 `seq`(identity)로 정렬한다.
- 승인은 [review/service.py](../../apps/api/app/modules/review/service.py)의 `approve`가 수집을 `FOR UPDATE`로 잠그고, [db/locks.py](../../apps/api/app/db/locks.py)의 `lock_products`로 카테고리 → 상품군 → 상품(표 안에서는 id 순)을 `FOR SHARE` 잠근 뒤 활성 여부를 다시 읽는다. 하나라도 막히면 409와 품목별 상세를 돌려주고 아무것도 바꾸지 않는다.
- 웹은 추천에 실린 `item_version`이 지금 품목 버전과 같을 때만 추천을 쓰고(`matchOf`), 체크할 때 버전·상품을 보관해 바뀌면 체크를 푼다(`keepChecks`) — [review.ts](../../apps/web/src/lib/admin/review.ts).
- 감수하는 것: 승인 규칙이 API와 DB 두 곳에 있다(대조 테스트 `tests/db/test_review_api.py`). 상품군이 승인 도중 이동하면 고정 잠금 순서의 예외가 생기며, 교착은 40P01 → 409 retry로 롤백된다(재현하지 않음, codex 재리뷰 1). 품목 `status`가 단일 값에서 4값으로 넓어져 API와 관리자 웹을 함께 배포해야 한다.
- 검증: CI run 50988599784(2f221f2) 4잡 통과, api-db 2582 passed. codex-review·claude-review 재리뷰 1 통과. 미확인: 실제 브라우저·로그인과 이어진 화면, 동시 부하, 배포 DB 이관.
- 재검토 조건: T17이 공개 뒤 잠금을 추가할 때, 또는 T40 부분 자동 승인이 사람의 확인 없는 승인 경로를 만들 때.
- 되돌리기: T16 migration은 main 병합 전 직접 수정했다. 원격 DB에 적용한 곳은 없다(저장소에 원격 적용 단계·연결 설정 없음, 2026-12-22 claude-main 확인). 병합 뒤 변경은 새 migration으로 한다.
