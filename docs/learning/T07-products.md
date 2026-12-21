# T07 · 두 마트가 쓰는 같은 바코드는 같은 상품일까?

[회고 목록](README.md) · [TASKS](../TASKS.md) · [ADR-0002](../adr/0002-price-history.md) · [ADR-0003](../adr/0003-price-comparison.md)

- [당시 결정·검증 메모](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/docs/TASKS.md#L60) · [관련 SPEC](../../SPEC.md) F-08 · BR-001
- 당시 작업 기록 2026-12-12 · claude-1·claude-2
- [PR #15](https://github.com/Ddoobyddooby/ddooby-mart/pull/15) · [PR #16](https://github.com/Ddoobyddooby/ddooby-mart/pull/16) · [QA 원문](../../.codex-out/T07-review.md)
- 2026-12-21 codex-main 소급 정리. 아래 수치와 판정은 당시 기록이다. 코드 링크는 후속 변경을 포함한 `e148952` 기준이다.

## 1. 동작 흐름과 읽을 코드

상품군 아래에 브랜드와 규격이 있는 표준 상품을 등록하고 마트별 상품을 연결한다. `to_gtin`·`is_restricted` 경로와 DB의 `app.product_text_key`가 서로 다른 중복 문제를 다룬다.

- [`apps/api/app/core/barcode.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/core/barcode.py)
- [`supabase/migrations/20261212090000_t07_product_rules.sql`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/supabase/migrations/20261212090000_t07_product_rules.sql)
- [`apps/api/tests/db/test_product_api.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/db/test_product_api.py)

## 2. 무엇이 문제였나

GS1 회사 내부용 RCN-12 일부가 통과했고 띄어쓰기 변형이 중복으로 잡히지 않았다. 첫 수정 뒤에도 분해형 한글과 공백을 결합하면 문제가 남았다. 이관 재실행에서 함수가 남아 발생한 42723도 수정했다.

## 3. 어떤 기준으로 선택했나

사용자는 매장 내부용 바코드를 거부하고 바코드 없는 상품은 상품군·이름·브랜드·규격과 원산지·등급 차이를 반영하기로 했다. 텍스트 키는 NFKC → 공백 제거 → NFKC → 소문자 → NFKC 순서다.

**사후 해설** — 체크 숫자가 맞아도 매장 밖에서 유일하다고 볼 수 없다. 공백 제거로 이전에 떨어져 있던 자모가 붙을 수 있어 변환 뒤 정규화가 필요하다. 원문과 중복 판정용 키의 책임을 구분한다.

## 4. 검증 결과와 남은 위험

API 1,143건·웹 261건. 재리뷰 3에서 통과했다. UPC-E는 T24에서 UPC-A로 펼치며 검색 인덱스는 T22에서 다룬다.

**회귀 테스트 읽기** — [`test_concurrent_duplicate_product_creation_one_wins`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/db/test_product_api.py#L396). 두 요청이 동시에 ‘없음’을 읽어도 한 건만 성공해야 한다. 사전 조회와 고유 제약의 차이를 본다.

## 5. 직접 확인하기

같은 상품군·브랜드·규격의 ‘서울 우유’와 ‘서울우유’를 비교한 뒤 원산지만 바꿔 본다. 첫 쌍은 같은 키가 되고 둘째 경우는 이름만으로 합치면 안 된다.
