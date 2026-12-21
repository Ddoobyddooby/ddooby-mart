# T10 · 내 PC에서만 OpenAPI 파일이 바뀌는 이유

[회고 목록](README.md) · [TASKS](../TASKS.md) · [ADR-0001](../adr/0001-nextjs-fastapi.md)

- [당시 결정·검증 메모](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/docs/TASKS.md#L87) · [기반 작업의 검증 기준](../DEVELOPMENT.md) 3절
- 당시 작업 기록 2026-12-13 · claude-main 조정, claude-1 구현
- [PR #21](https://github.com/Ddoobyddooby/ddooby-mart/pull/21) · [PR #23](https://github.com/Ddoobyddooby/ddooby-mart/pull/23) · [QA 원문](../../.codex-out/T10-review.md) · [Q01](../../.codex-out/Q01-review.md)
- 2026-12-21 codex-main 소급 정리. 아래 수치와 판정은 당시 기록이다. 코드 링크는 후속 변경을 포함한 `e148952` 기준이다.

## 1. 동작 흐름과 읽을 코드

FastAPI 앱 팩토리 → 정렬된 OpenAPI JSON → 생성된 TypeScript 타입 → HEAD와 비교한다. CI는 web·api-static·contract·api-db로 분리한다. 실제 가격비교 화면에서 타입을 쓰는 일은 T23으로 넘겼다.

- [`apps/api/app/cli/export_openapi.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/cli/export_openapi.py)
- [`scripts/contract-check.mjs`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/scripts/contract-check.mjs)
- [`.github/workflows/ci.yml`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/.github/workflows/ci.yml)
- [`apps/api/tests/test_export_openapi.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/test_export_openapi.py)

## 2. 무엇이 문제였나

환경변수를 덮어써도 설정 소스 생성 중 `.env`를 열었다. `snapshot_settings`에서 기본값만 구성하고 앱 초기화 부수 효과를 분리했다. stdout의 CRLF 차이는 UTF-8·LF 바이트 출력으로 막았다. main 대기 작업이 대체되는 문제도 수정했다.

## 3. 어떤 기준으로 선택했나

사용자는 모든 PR과 main push·수동 실행에서 검증하고 같은 PR의 이전 실행만 취소하도록 정했다. 스냅숏 대조는 파일 재생성 누락을 찾는다. Q01-F에서 실제로 발생하는 재시도 200과 도메인 오류 응답도 계약에 보강했다.

**사후 해설** — 생성 결과가 같다는 사실만으로 런타임과 계약이 일치하거나 하위 호환된다는 보장은 없다. Spring의 OpenAPI 문서화도 실제 예외 응답 테스트를 함께 봐야 한다.

## 4. 검증 결과와 남은 위험

재리뷰 2 통과. 당시 CI에서 pytest 1,554건·건너뜀 0. 이후 T13에서 Windows 전용 export 테스트 기존 실패 4건이 보고됐다. 브랜치 보호 강제는 별도 확인한다.

**회귀 테스트 읽기** — [`test_export_ignores_machine_settings`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/test_export_openapi.py#L57). 실행 환경이 달라도 동일한 명세가 나와야 한다. 이 검사는 런타임 권한이나 의미상 호환성을 보장하지 않는다.

## 5. 직접 확인하기

깨끗한 임시 worktree에서 `pnpm contract:check`를 실행한다. 생성 파일에 임의 수정을 해도 재생성으로 사라질 수 있다. 계약 원본이 바뀌고 생성 결과가 HEAD와 다르면 실패하는지 스크립트를 읽는다.
