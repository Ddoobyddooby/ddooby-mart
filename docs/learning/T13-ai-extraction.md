# T13 · 형식이 맞는 AI 응답도 왜 공개할 수 없을까?

[회고 목록](README.md) · [TASKS](../TASKS.md) · [ADR-0004](../adr/0004-image-boundary.md) · [ADR-0005](../adr/0005-ai-extraction.md)

- [당시 결정·검증 메모](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/docs/TASKS.md#L132) · [관련 SPEC](../../SPEC.md) F-09 · BR-005~006
- 당시 작업 기록 2026-12-21 · claude-2
- [PR #29](https://github.com/Ddoobyddooby/ddooby-mart/pull/29) · [PR #30](https://github.com/Ddoobyddooby/ddooby-mart/pull/30) · [PR #31](https://github.com/Ddoobyddooby/ddooby-mart/pull/31) · [QA 원문](../../.codex-out/T13-review.md) · [취소 회귀](../../.codex-out/T13-cancel-guard-review.md)
- 2026-12-21 codex-main 소급 정리. 아래 수치와 판정은 당시 기록이다. 코드 링크는 후속 변경을 포함한 `e148952` 기준이다.

## 1. 동작 흐름과 읽을 코드

`PROCESSING` 전이를 커밋한 뒤 검증된 이미지만 가져온다. `run_models` → `DocumentExtractor` → 구조 검증 → 검수 오류 표시 → `PENDING_REVIEW` 후보 저장으로 이어진다. 상품 매칭·검수 UI·공개는 T15~T17이다.

- [`apps/api/app/modules/extraction/provider.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/modules/extraction/provider.py)
- [`apps/api/app/modules/extraction/output.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/modules/extraction/output.py)
- [`apps/api/app/modules/extraction/service.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/modules/extraction/service.py)
- [`apps/api/tests/test_extraction_output.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/test_extraction_output.py)
- [`apps/api/tests/test_extraction_provider.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/test_extraction_provider.py)

## 2. 무엇이 문제였나

극단적으로 작은 수량(`1e-40`)이 검증을 지나 저장된 뒤 API 문자열로 표현되지 않아 등록·조회 모두 실패할 경로를 독립 리뷰에서 지적했다. `0b70ae6` 수정 후 듀얼 재리뷰 1 통과. 이후 T14 준비 중 새 상태에서 취소가 파일을 삭제할 위험을 발견해 PR #31에서 취소는 `UPLOADING`·`CANCELLED`, 확정은 `UPLOADING`·`UPLOADED`로 제한했다. 다른 상태는 409를 반환하며 Storage를 건드리지 않는다.

## 3. 어떤 기준으로 선택했나

사용자는 판독 불가 값을 null로 유지하고 결과를 검수 전 후보로 두기로 했다. 담당 PM은 httpx 직접 호출과 `store=false`, 기본 disabled를 확정했다. 구조 오류일 때만 대체 모델을 최대 1회 호출한다. 빈 목록은 `no_items`로 실패하고 가격 모순은 검수 대상으로 남긴다.

**사후 해설** — Pydantic이 형식을 검증해도 이미지와 값이 일치한다는 보장은 없다. 입력 모델과 공개 모델을 분리하면 사람이 고칠 수 있는 오류까지 버리거나 재호출하는 비용을 줄일 수 있다.

## 4. 검증 결과와 남은 위험

당시 CI api-db 2,069건, 웹 523건. 합성 신라면 가격표 1장 실호출은 HTTP 200, 5,200원→3,980원과 120g×5입을 추출했다. 입력 2,287·출력 238 토큰, 당시 추산 약 $0.0004. 관문·DB를 거치지 않은 단일 표본이다. 대체 모델 실호출·실자료 정확도와 비용은 T20에서 확인한다.

**회귀 테스트 읽기** — [`test_quantity_at_response_limit_is_kept_and_serializable`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/test_extraction_output.py#L178). 고정 소수점 응답의 40자 경계에서 저장 가능한 값이 실제로 직렬화되는지 확인한다.

## 5. 직접 확인하기

실제 키 없이 `test_extraction_provider.py`와 `test_extraction_output.py`를 읽는다. 근거 이미지 번호 누락, 정상가보다 높은 판매가, 품목 없음의 결과를 각각 구조 오류·검수 오류·실패로 구분한다. 현재 service의 예산·복구 처리는 후속 T14a다.
