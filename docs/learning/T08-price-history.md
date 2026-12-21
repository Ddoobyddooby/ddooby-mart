# T08 · 같은 가격을 다시 보냈을 때 새 이력을 남길까?

[회고 목록](README.md) · [TASKS](../TASKS.md) · [ADR-0002](../adr/0002-price-history.md) · [ADR-0003](../adr/0003-price-comparison.md)

- [당시 결정·검증 메모](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/docs/TASKS.md#L69) · [관련 SPEC](../../SPEC.md) F-08 · BR-008 · BR-013
- 당시 작업 기록 2026-12-13 · claude-1·claude-2
- [PR #18](https://github.com/Ddoobyddooby/ddooby-mart/pull/18) · [PR #19](https://github.com/Ddoobyddooby/ddooby-mart/pull/19) · [QA 원문](../../.codex-out/T08-review.md)
- 2026-12-21 codex-main 소급 정리. 아래 수치와 판정은 당시 기록이다. 코드 링크는 후속 변경을 포함한 `e148952` 기준이다.

## 1. 동작 흐름과 읽을 코드

출처와 행사 → 가격 입력 → 정정 또는 철회 → 현재 기록 조회 순으로 읽는다. `_existing_by_key`는 요청 재전송을, `price_records_duplicate_current`는 현재 가격의 업무상 중복을 다룬다.

- [`apps/api/app/modules/price/service.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/modules/price/service.py)
- [`supabase/migrations/20261213090000_t08_price_rules.sql`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/supabase/migrations/20261213090000_t08_price_rules.sql)
- [`apps/api/tests/db/test_price_api.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/db/test_price_api.py)

## 2. 무엇이 문제였나

행사 기간 확정과 재활성화가 경합했다. 정정 화면에서 자정이 아닌 시각이 사라지거나 확인 후 출처가 바뀌는 문제도 있었다. 반복 검증에서 한쪽 기간 경계 누락까지 고쳤다. 특수 시각이 포함된 기존 이력은 별도 이관 점검으로 남겼다.

## 3. 어떤 기준으로 선택했나

사용자는 같은 마트별 상품·같은 KST 관측일·같은 내용의 현재 가격을 중복으로 본다. 출처나 시분만 바꿔도 같다. 개발팀은 정정 연결과 철회 이력을 보존하고 동시 등록은 advisory lock과 DB 검사로 조정했다.

**사후 해설** — 전표 정정처럼 어떤 값이 왜 대체됐는지 추적할 수 있다. 같은 요청의 응답 재생과 별도 요청의 중복 거부를 섞으면 정상적인 재전송까지 오류가 된다.

## 4. 검증 결과와 남은 위험

API 1,368건·웹 319건. 듀얼 재리뷰 3에서 보류 없음. 특수 시각 문제는 `43b6409`에 이관 전 확인 8번으로 남겼다. 대상이 나오면 이관을 멈추고 처리 방식을 정한다.

**회귀 테스트 읽기** — [`test_idempotent_replay`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/db/test_price_api.py#L747). 재전송 결과의 ID가 최초 ID와 같다. 같은 키로 금액만 바꾸면 충돌하는 분기도 확인한다.

## 5. 직접 확인하기

최초 등록 직후 같은 키·같은 본문을 재전송하면 기존 결과 200, 새 키로 같은 날 동일 내용이면 중복 거부, 다음 날 새 관측이면 별도 기록이 가능하다. 테스트에서 세 분기를 찾아본다.
