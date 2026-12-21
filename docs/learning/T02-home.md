# T02 · 하단 탭이 입력 포커스를 가리면 어디를 고칠까?

[회고 목록](README.md) · [TASKS](../TASKS.md) · [ADR-0001](../adr/0001-nextjs-fastapi.md) · [ADR-0003](../adr/0003-price-comparison.md)

- [당시 결정·검증 메모](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/docs/TASKS.md#L18) · [관련 SPEC](../../SPEC.md) F-01
- 당시 작업 기록 2026-12-10 · claude-1
- [PR #5](https://github.com/Ddoobyddooby/ddooby-mart/pull/5) · [QA 원문](../../.codex-out/T02-review.md)
- 2026-12-21 codex-main 소급 정리. 아래 수치와 판정은 당시 기록이다. 코드 링크는 후속 변경을 포함한 `e148952` 기준이다.

## 1. 동작 흐름과 읽을 코드

홈 B안에서 예시 상품을 읽어 가격 문자열을 표시하고 하단 다섯 탭으로 이동한다. 미지원 지역에서는 특가와 최근 조회를 숨긴다. 실제 가격 조회와 PWA 설치는 후속 작업이다.

- [`apps/web/src/components/layout/bottom-nav.tsx`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/web/src/components/layout/bottom-nav.tsx)
- [`apps/web/src/lib/money.ts`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/web/src/lib/money.ts)
- [`apps/web/src/lib/money.test.ts`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/web/src/lib/money.test.ts)
- [`apps/web/src/components/money/won.tsx`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/web/src/components/money/won.tsx)

## 2. 무엇이 문제였나

작은 화면에서 탭 키로 이동하면 포커스가 하단 메뉴 뒤에 숨었다. 긴 금액은 가로 스크롤을 만들었다. `810ac80`에서 하단 높이와 안전 영역을 반영하고 쉼표 뒤에 줄바꿈 가능 지점(`wbr`)을 두었다. S2 두 건을 재검증했다.

## 3. 어떤 기준으로 선택했나

사용자가 선택한 B안과 숫자 문자열 계약을 적용했다. 웹은 유효성을 확인하고 자릿수만 꾸민다. 형식 오류는 대체 문구로 표시하고 가격 계산은 서버가 맡는다.

**사후 해설** — 화면에서 Number로 변환하면 큰 정수의 자릿수가 손실될 수 있다. 표시용 40자리 경계와 실제 등록 허용 금액의 상한은 서로 다른 규칙이다.

## 4. 검증 결과와 남은 위험

당시 테스트 50/50 및 빌드 통과. 320px DOM에 긴 값을 대입했을 때 문서 폭 유지. 실기기 안전 영역·화면 읽기 프로그램은 미확인.

**회귀 테스트 읽기** — [`Number 정밀도를 넘는 큰 값도 자릿수를 잃지 않는다`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/web/src/lib/money.test.ts#L28). 숫자 변환 없이 천 단위 구분을 넣을 때 원래 자릿수가 유지되는지 확인한다.

## 5. 직접 확인하기

`pnpm web:dev` 후 좁은 창에서 Tab을 반복하고 `/?region=unsupported-example`을 연다. 포커스가 하단 탭 위에서 보이고 미지원 지역에 예시 가격이 남지 않아야 한다.
