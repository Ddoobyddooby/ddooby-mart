# T04 · 정정 이력의 과거 의미를 어떻게 보존할까?

[회고 목록](README.md) · [TASKS](../TASKS.md) · [ADR-0002](../adr/0002-price-history.md)

- [당시 결정·검증 메모](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/docs/TASKS.md#L32) · [관련 SPEC](../../SPEC.md) F-08 · BR-008 · BR-013
- 당시 작업 기록 2026-12-11 · claude-2
- [PR #10](https://github.com/Ddoobyddooby/ddooby-mart/pull/10) · [QA 원문](../../.codex-out/T04-review.md)
- 2026-12-21 codex-main 소급 정리. 아래 수치와 판정은 당시 기록이다. 코드 링크는 후속 변경을 포함한 `e148952` 기준이다.

## 1. 동작 흐름과 읽을 코드

초기 12개 표에 가격과 출처, 상품 연결을 저장한다. API 역할로 기록을 추가할 때 FK·CHECK·트리거가 관계와 이력을 검증한다. 가격 등록 화면은 T08 범위다.

- [`supabase/migrations/20261211090000_t04_domain_schema.sql`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/supabase/migrations/20261211090000_t04_domain_schema.sql)
- [`apps/api/tests/db/test_price_history.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/db/test_price_history.py)
- [`apps/api/tests/db/test_price_values.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/db/test_price_values.py)

## 2. 무엇이 문제였나

정정 연결의 순환, 기존 마트 상품 재매핑, 타 마트 출처 연결이 가능했다. `b44d8ad` 후에도 출처 조회 경합과 시간 역전이 남았다. `4ac5847`에서 보완했고 두 리뷰어가 재검증했다.

## 3. 어떤 기준으로 선택했나

사용자는 정상가가 판매가 이상이고 상한은 99,999,999원이며 철회 뒤 정정은 금지한다고 결정했다. DB 역할에는 업무에 필요한 권한만 주고 이력 불변성을 DB에서도 검사한다.

**사후 해설** — FK로는 출처가 존재한다는 사실만 확인할 수 있다. 가격과 출처가 같은 마트에 속하는지, 연결이 나중에 바뀌는지까지 검증해야 과거 가격의 의미가 유지된다.

## 4. 검증 결과와 남은 위험

격리 DB 포함 `api:check` 최종 626건 통과. 로컬 reset 두 번 후 스키마가 동일했다. 운영 권한·기존 데이터 이관은 별도 점검 대상이다.

**회귀 테스트 읽기** — [`test_single_statement_mutual_corrections_rejected`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/db/test_price_history.py#L182). 두 정정이 한 SQL 문에서 서로를 가리켜도 거부해야 한다. 단일 행 검증만으로 충분한지 살펴본다.

## 5. 직접 확인하기

이력 테스트에서 한 문장에서 A와 B가 서로를 정정하는 경우와 타 마트 출처를 연결하는 경우를 찾아본다. 정상 FK가 있어도 업무 규칙에 맞지 않으면 거부해야 한다.
