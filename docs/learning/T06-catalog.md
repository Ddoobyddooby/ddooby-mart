# T06 · 저장 성공을 알렸는데 왜 마트가 사라졌을까?

[회고 목록](README.md) · [TASKS](../TASKS.md) · [ADR-0002](../adr/0002-price-history.md)

- [당시 결정·검증 메모](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/docs/TASKS.md#L51) · [관련 SPEC](../../SPEC.md) F-08
- 당시 작업 기록 2026-12-12 · claude-1·claude-2
- [PR #13](https://github.com/Ddoobyddooby/ddooby-mart/pull/13) · [PR #14](https://github.com/Ddoobyddooby/ddooby-mart/pull/14) · [QA 원문](../../.codex-out/T06-review.md)
- 2026-12-21 codex-main 소급 정리. 아래 수치와 판정은 당시 기록이다. 코드 링크는 후속 변경을 포함한 `e148952` 기준이다.

## 1. 동작 흐름과 읽을 코드

관리자가 지역·마트·카테고리를 저장하면 API가 이름과 소속을 검사하고 DB 제약을 적용한다. 정상 커밋 후 응답하고 웹은 목록과 다음 커서를 갱신한다.

- [`apps/api/app/db/connection.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/db/connection.py)
- [`apps/api/app/core/cursor.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/core/cursor.py)
- [`apps/api/tests/db/test_catalog_api.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/db/test_catalog_api.py)

## 2. 무엇이 문제였나

FastAPI 기본 요청 수명에서는 yield 뒤의 COMMIT이 응답 전송보다 늦어질 수 있었다. `Depends(get_db, scope="function")`로 종료 순서를 고쳤다. 긴 이름의 커서, 비정규 이름, 재적재 중복도 후속 리뷰에서 발견했다. 목록 갱신 미완료 시 기존 목록과 커서를 유지했다.

## 3. 어떤 기준으로 선택했나

사용자는 같은 지역에서 비활성 마트까지 이름 중복을 금지하고 비활성 대상은 비교에서 제외했다. 담당 팀은 삭제 대신 비활성화, 정규화된 고유 키, 마지막 정렬값을 잇는 커서를 사용했다.

**사후 해설** — Spring에서 서비스 메서드가 끝날 때 트랜잭션이 끝나는지 따지듯, 의존성 종료 시점을 HTTP 응답과 비교해야 한다. 이름의 정렬·저장·커서 인코딩 규칙도 일치해야 한다.

## 4. 검증 결과와 남은 위험

API 886건, 웹 213건. 재검증에서 모의 API 목록 1,010개가 중복 없이 표시됐다. 운영 DB collation과 비활성화·생성 동시 실행은 별도 확인 대상이다.

**회귀 테스트 읽기** — [`test_failure_at_commit_or_query_is_503_and_nothing_saved`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/db/test_catalog_api.py#L610). 저장 직전 오류를 유도했을 때 HTTP 503과 실제 미저장을 함께 확인한다.

## 5. 직접 확인하기

`connection.py`에서 yield 다음 COMMIT이 실패한다고 가정하고 201이 나갈 수 있는지 추적한다. 함수 범위라면 응답 전에 실패 처리할 기회가 있다.
