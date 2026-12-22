# T16 · 체크해 둔 품목이 남이 고친 값으로 승인되지 않으려면?

[회고 목록](README.md) · [TASKS](../TASKS.md) · [ADR-0010](../adr/0010-review-confirmation.md)

- 2026-12-22 · claude-main 작성 · 구현 claude-2 · 브랜치 `feat/T16-review-screen`(868d4a1 → 2d670d5 → 3e28649 → 026db08 → bba8954 → 2f221f2)
- 관련: [SPEC](../../SPEC.md) F-09·BR-001·BR-005·BR-017 · TASKS T16 사용자 결정·claude-main 범위 확정 · [계약 5.12절](../api/contract.md) · 시안 [T16-image.md](../../.codex-out/T16-image.md) · QA 원문 [codex-review](../../.codex-out/T16-review.md)·[claude-review](../../.codex-out/T16-review-claude.md)(듀얼)
- 이제 관리자는 `/admin/collections/[id]`에서 왼쪽에 가린 본 근거 이미지를, 오른쪽에 품목 표를 두고(A안) 값을 고치고, 상품을 확정하고, 품목을 보류·반려·되돌리고, 고른 품목만 한 번에 승인(=검수 확정)하거나 수집 전체를 반려할 수 있다. 추출 시작·다시 추출·가림 수정으로 되돌리기도 이 화면에서 한다. 아직 안 되는 것: 승인 품목의 공개와 학습(T17), 반려 수집의 보관 기한(T17), 이미지 위 품목 위치 강조(추출 결과에 좌표 없음).

## 1. 목적과 동작 흐름

완료 기준은 "원본 대조·수정·보류·반려·부분 승인"을 SPEC F-09대로 만들고 성공·실패 검증과 미확인 항목을 남기는 것이다.

대표 흐름(승인 한 번):

1. 화면이 추출 결과(품목·`version`)와 T15 추천(`item_version` 포함)을 따로 읽는다. [review.ts](../../apps/web/src/lib/admin/review.ts)의 `matchOf`는 두 버전이 같을 때만 추천을 붙인다.
2. 관리자가 행을 체크하면 `{item_id, version, product_id}`를 보관한다. 다시 읽은 값의 버전이나 상품이 달라지면 `keepChecks`가 체크를 푼다. "모두 선택"(`canBulkSelect`)은 검수 대기이고 AI 불확실 칸이 없는 품목만 고른다.
3. 승인 요청 하나에 체크한 품목들을 싣는다. [review/service.py](../../apps/api/app/modules/review/service.py)의 `approve`가 수집 `FOR UPDATE` → 품목 → [locks.py](../../apps/api/app/db/locks.py) `lock_products`(카테고리 → 상품군 → 상품 `FOR SHARE`) 순서로 잠그고, 버전·상품 활성·필수값을 검사한다.
4. 하나라도 막히면 409와 품목별 이유를 돌려주고 아무것도 바꾸지 않는다. 모두 통과하면 같은 트랜잭션에서 상품 확정(`SELECT_PRODUCT`) → 승인(`APPROVE`)을 하고 버전이 2 오른다.
5. DB 트리거([migration](../../supabase/migrations/20261225090000_t16_review.sql))가 전이 규칙(`collection_items_review_rules`), 활성 상품(`collection_items_product_active`), 이력(`collection_items_write_log` → `review_logs`)을 다시 강제한다. 승인은 공개 가격을 만들지 않는다(BR-005, 두 리뷰어 확인).

## 2. 실제로 막힌 지점과 해결 과정

**오류 변환표의 이름이 DB에 없음 (실제 결함, CI)**
- 증상: 첫 CI(run 50976330854) api-db 1 failed — `test_integrity_rules_name_real_constraints`가 `collection_items_product_active`를 DB에서 찾지 못했다.
- 원인: 그 이름을 다른 트리거 안의 `RAISE ... USING CONSTRAINT`로만 붙였다. 다른 규칙들은 트리거 이름 = 제약 이름이다(claude-2 확인).
- 수정: 검사를 같은 이름의 트리거로 분리(2d670d5), 테스트는 그대로. 부작용: BEFORE 트리거가 이름순이라 복합 위반 때 상품 오류가 먼저 나온다. API는 상태·버전을 먼저 보므로 응답은 같다(두 리뷰어 확인).

**옛 추천·옛 체크가 새 값으로 승인됨 (리뷰 S1, 정적 분석으로 찾은 위험)**
- 증상: 추천을 읽은 뒤 다른 관리자가 품목을 고치면 화면이 옛 추천 상품을 새 버전으로 확정·승인할 수 있었다(S1-1). 체크해 둔 숨은 행의 가격·상품이 바뀌어도 체크가 남아 승인됐다(S1-2, claude-review S3-1도 같은 문제).
- 원인: 추천에 품목 버전이 없었고, 화면이 ID만으로 묶었다. 승인 직전 `PATCH`가 새 버전을 받아 보내 버전 검사를 통과했다.
- 수정(bba8954): 추천에 `item_version`, 체크에 버전·상품 보관, 승인 요청이 본 상품·버전을 싣고 한 트랜잭션에서 확정·승인([ADR-0010](../adr/0010-review-confirmation.md)). 회귀 테스트: `review.test.ts`의 늦게 도착한 v1 추천, 숨은 행·409 뒤·같은 버전에서 추천 상품만 바뀐 경우, `test_approve_selects_seen_product_in_one_transaction`.

**승인 도중 비활성화되면 409 대신 422 (리뷰 S2)**
- 원인: 사전 조회가 상품을 잠그지 않아, 트리거가 막은 뒤 공용 오류 변환이 422를 냈다.
- 수정(bba8954): 승인에서만 상품·부모를 잠그고 활성을 다시 읽어 409 + 품목 상세. 테스트 `test_deactivation_during_approval_reports_items`(두 연결, 상품·상품군·카테고리 3가지).

**한 트랜잭션의 이력 순서가 정해지지 않음 (실제 결함, CI)**
- 증상: run 50986856198 api-db 1 failed — 이력이 `APPROVE, SELECT_PRODUCT`로 나왔다.
- 원인: `created_at`이 트랜잭션 시각이라 같고 id는 무작위다. 테스트만이 아니라 데이터에 순서가 남지 않았다(T19 이력 조회도 같은 문제를 겪을 것).
- 수정(2f221f2): `review_logs.seq` identity로 정렬. 기각: `clock_timestamp()`(값이 겹칠 수 있고 다른 표와 `created_at` 뜻이 달라짐), 품목 버전(수집 반려 이력에는 없음). 순서 단언은 약하게 바꾸지 않았다.

**그 밖**
- claude-review 지적: 접힌 행에 불확실 표시가 없고 "모두 선택"이 불확실·보류 품목까지 골랐다(S2-1), 공백 상품명 승인 통과(S3-2), 추출 시작 대기 중 가림 편집 가능(S3-4) → bba8954에서 수정.
- 웹에 추출 시작 버튼이 없어 되돌린 뒤 다시 시작할 수 없었다(claude-2 발견) → 026db08.
- 첫 이미지가 hydration 전에 실패하면 안내가 안 뜨던 결함을 claude-2가 임시 페이지 브라우저 확인에서 찾아 고쳤다(3e28649).
- CI 한 번은 Docker 네트워크 오류로 DB가 뜨지 않았다. 코드와 무관해 재실행했다.

## 3. 결정이 필요했던 순간

- **검수 화면 형태** — 사용자 확정(2026-12-22): A안 좌우 분할. B안(한 품목씩)은 품목이 많을 때 일괄 승인이 느리다(claude-main 추천 근거).
- **T16과 T17의 경계** — claude-main(2026-12-22): 계약 5.7.6·5.8.6·5.10.5 넘김 표대로 T16 = 검수 확정까지, 공개·학습·`review_completed_at`은 T17. 승인 = 검수 확정이며 공개가 아니다.
- **추출 시작 버튼** — claude-main: 계약 5.8.6이 추출 화면을 T16에 두었으므로 넣는다. 비용은 서버 예약·한도(T14a)가 막고 로컬은 mock, OpenAI 실호출은 사용자 승인 사항이라 위험을 늘리지 않는다.
- **승인 방식** — claude-main이 codex-review 권고를 채택: 품목별 `PATCH` 뒤 승인(기각) 대신 승인 요청이 본 상품·버전을 싣는다. [ADR-0010](../adr/0010-review-confirmation.md).
- **듀얼 리뷰** — 사용자 확정: claude-review가 세트 B 소속이지만 DB 변경·상태 전이라 듀얼 검증.
- **claude-2의 기술 판단**: 정수 버전(트리거가 올림), 같은 상태로의 반복 요청은 버전이 맞으면 200 그대로(이력 없음)·옛 버전이면 409, 일괄 승인 실패는 409 + 전체 이유, 바코드 오류는 승인을 막지 않음(매칭 신호일 뿐), 문서 오류도 품목 승인을 막지 않음(T17).
- **수집 반려는 되돌릴 수 없고 이미지 중복 해시를 푼다** — claude-2 결정, 두 리뷰어 타당 판단. 사용자에게 알렸고 별도 지시는 없었다. 재검토 조건: 반려 취소 요구가 생길 때.

## 4. 검증과 남은 위험

- CI(GitHub Actions, 4잡): 2d670d5 run 50978524318 통과(2569 passed), 3e28649 run 50980350750 통과, 026db08 run 50981339892 통과, 2f221f2 run 50988599784 통과(api-db 2582 passed).
- 로컬(Windows, claude-2): web vitest 558, eslint·tsc·build 0, ruff·pyright 0, pytest 923 통과·1655 건너뜀(DB)·4 제외(Windows 기존 실패 `test_export_ignores_machine_settings`), contract:check 통과. 이 PC는 Docker가 없어 DB 테스트는 CI에서만 돌았다.
- 브라우저: claude-2가 커밋하지 않은 임시 페이지와 가짜 API 응답으로 키보드 이동, 409 뒤 입력 보존·재승인 요청 내용, 상태 화면 5가지, 추출 시작 중 잠금, 가로 넘침을 확인했다.
- QA: codex-review 1차 **반영 보류**(S1×2, S2, S3) → bba8954 → 재리뷰 1 통과, 보류 해제. claude-review 1차 지적 있음(S2 1, S3 4, 보류 없음) → bba8954 → 재리뷰 1 통과.
- 미검증: 실제 로그인·API와 이어진 화면 전체(상품 검색 서버 액션, 실제 가린 본, 수집 반려 뒤 전환), 500건 표 성능, 스크린리더, 동시 부하, 상품군 이동과 겹치는 교착 재현, 두 UPDATE 사이 예외 주입.
- 남은 위험과 후속:
  - 반려 수집은 보관 기한이 없어 개인정보가 담긴 원본이 무기한 남는다 → T17에서 기한을 정하고 기존 반려분까지 소급(두 리뷰어 공통 지적).
  - API와 관리자 웹을 함께 배포해야 한다(품목 `status`가 4값으로 확장).
  - T16 migration은 병합 전 직접 수정했다. 원격 DB 적용 이력은 없다. 다른 PC의 로컬 DB에 옛 판을 적용했다면 `pnpm db:reset`.

## 5. 다음에 활용할 지식

- **낙관적 동시성(버전)**: 읽을 때 받은 `version`을 쓰기 요청에 실어 보내고, 서버는 다르면 409로 거절한다. 이번에 배운 점은 "버전을 보낸다"만으로는 부족하다는 것이다. 화면이 버전을 *언제* 받았는지가 중요하다 — 승인 직전에 새로 받은 버전을 보내면, 관리자가 본 적 없는 값도 검사를 통과한다. 그래서 체크하는 순간의 버전을 보관한다(`keepChecks`). Spring/JPA의 `@Version`과 같은 개념이지만, JPA는 엔티티를 읽은 시점의 버전을 자동으로 들고 다니는 반면 웹 화면은 그 시점을 직접 기억해야 한다.
- **트랜잭션 시각**: Postgres `now()`는 트랜잭션 시작 시각이라 한 트랜잭션 안의 행은 모두 같은 값을 받는다. 순서가 필요하면 identity/sequence를 쓴다(`review_logs.seq`).
- 유지할 점: 리뷰 전에 CI를 먼저 돌려 DB 쪽을 확인한 것, 두 리뷰어가 서로 결과를 보기 전에 리뷰한 것(같은 S1-2를 따로 찾아 핵심 위험임이 분명해졌다). 바꿀 점: 승인처럼 여러 단계를 묶는 요청은 처음 설계에서 "화면이 여러 요청을 이어 보내는" 방식을 피한다.
- 실습: 로컬 Supabase에서 `begin; select now(); select pg_sleep(1); select now(); commit;`을 실행해 보자. 예상: 두 `now()`가 같다. `clock_timestamp()`로 바꾸면 약 1초 차이가 난다.
