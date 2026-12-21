# T09 · 2+1과 일반 판매가를 어떻게 공정하게 비교할까?

[회고 목록](README.md) · [TASKS](../TASKS.md) · [ADR-0002](../adr/0002-price-history.md) · [ADR-0003](../adr/0003-price-comparison.md)

- [당시 결정·검증 메모](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/docs/TASKS.md#L78) · [관련 SPEC](../../SPEC.md) F-03 · F-04 · BR-002~004 · BR-007 · BR-014~015
- 당시 작업 기록 2026-12-13 · claude-2
- [PR #20](https://github.com/Ddoobyddooby/ddooby-mart/pull/20) · [QA 원문](../../.codex-out/T09-review.md)
- 2026-12-21 codex-main 소급 정리. 아래 수치와 판정은 당시 기록이다. 코드 링크는 후속 변경을 포함한 `e148952` 기준이다.

## 1. 동작 흐름과 읽을 코드

읽기 전용 로더 → 기간·철회·단위 검증 → EXACT/UNIT/SIMILAR 분류 → 마트별 대표가와 표본 판단으로 이어진다. `unit_price`는 판매가를 실제 받는 양으로 나눈 뒤 기준량을 곱한다. 공개 API는 T23 범위다.

- [`apps/api/app/modules/comparison/engine.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/modules/comparison/engine.py)
- [`apps/api/app/modules/comparison/units.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/modules/comparison/units.py)
- [`apps/api/app/modules/comparison/loader.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/modules/comparison/loader.py)
- [`apps/api/tests/comparison/test_price_check.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/comparison/test_price_check.py)

## 2. 무엇이 문제였나

다른 물리 단위가 UNIT·SIMILAR 통계에 들어갔다. `comparable`로 차원을 대조했다. 이후 SQL의 달력 7일과 Python의 지역 시각 연산이 DST 경계에서 168시간과 달라져 양쪽을 재검증했다.

## 3. 어떤 기준으로 선택했나

사용자는 최신 관측을 우선하고 같은 KST 날짜면 낮은 값을 택했다. 일반 통계는 168시간, 기간 확정 행사는 유효 기간을 적용한다. 개발팀은 Fraction으로 계산하고 출력 직전 한 번만 반올림한다. 증정·묶음 조건은 별도 그룹이다.

**사후 해설** — DB·FastAPI 의존성을 계산 모듈 밖에 두면 같은 입력과 기준 시각으로 경계값을 재현하기 쉽다. 표시용 반올림을 먼저 하면 근소한 단위 가격 차이가 사라질 수 있다.

## 4. 검증 결과와 남은 위험

당시 API 1,542건. 듀얼 재리뷰 3에서 통과했다. 시간대 없는 datetime 직접 전달과 장기 이력 조회 비용은 유의한다. 2개 마트는 표본 부족 표시, 1곳은 판단을 제공하지 않는다.

**회귀 테스트 읽기** — [`test_e15_amount_mode_low_sample`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/comparison/test_price_check.py#L26). 같은 마트에서 여러 건을 관측해도 표본은 서로 다른 마트 수로 센다.

## 5. 직접 확인하기

가상 예시로 500mL 음료 2+1의 총 지불액이 3,000원이면 1,500mL를 받으므로 100mL당 200원이다. 일반가 최저로 섞지 않는다. 중량 500g으로 바꾸면 부피 기준 비교에서 제외한다.
