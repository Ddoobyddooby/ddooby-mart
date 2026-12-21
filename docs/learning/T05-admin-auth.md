# T05 · 로그인한 사용자가 관리자 API에서 거부되는 이유

[회고 목록](README.md) · [TASKS](../TASKS.md) · [ADR-0001](../adr/0001-nextjs-fastapi.md)

- [당시 결정·검증 메모](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/docs/TASKS.md#L42) · [관련 SPEC](../../SPEC.md) F-07 · BR-011
- 당시 작업 기록 2026-12-11 · claude-1·claude-2
- [PR #11](https://github.com/Ddoobyddooby/ddooby-mart/pull/11) · [PR #12](https://github.com/Ddoobyddooby/ddooby-mart/pull/12) · [QA 원문](../../.claude-out/T05-review.md) · [Q01](../../.codex-out/Q01-review.md)
- 2026-12-21 codex-main 소급 정리. 아래 수치와 판정은 당시 기록이다. 코드 링크는 후속 변경을 포함한 `e148952` 기준이다.

## 1. 동작 흐름과 읽을 코드

웹에서 로그인 → 동일 출처 프록시 → JWT 서명·필수 클레임 검사 → `require_admin`에서 활성 관리자 조회 → `/api/v1/admin/me` 응답으로 이어진다.

- [`apps/api/app/core/security.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/core/security.py)
- [`apps/api/app/modules/admin/dependencies.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/modules/admin/dependencies.py)
- [`apps/api/tests/db/test_admin_auth.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/db/test_admin_auth.py)

## 2. 무엇이 문제였나

대행 리뷰에서 새 관리자 경로에 인증 의존성을 빠뜨릴 위험과 로그인 시도 제한을 지적했다. S2 두 건·S3 일곱 건으로 반영 보류는 없었다. API `06c89cb`, 웹 `9d15a9b` 수정 후 담당 PM이 확인했다. 운영 로그인 제한은 별도 점검이다.

## 3. 어떤 기준으로 선택했나

사용자가 이메일·비밀번호 및 공개 가입 비활성화를 선택했다. 관리자 등록은 서버 스크립트로 제한하고 라우터에서 권한을 검사한다. TOTP는 공개 전 작업으로 남겼다.

**사후 해설** — Spring Security의 인증 주체와 권한 검사처럼 신원과 접근 권한을 분리한다. 의존 서비스 장애를 권한 거부로 처리하면 운영자가 원인을 오판할 수 있다.

## 4. 검증 결과와 남은 위험

당시 API 723건 통과. 로그인 후 관리자 화면 200, 로그아웃 뒤 401. 후속 Q01에서 관리자 동작 37개 × 거부 조건 3개를 확인했다. 토큰 갱신과 운영 설정은 당시 미확인.

**회귀 테스트 읽기** — [`test_inactive_admin_is_forbidden`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/db/test_admin_auth.py#L182). 서명이 유효해도 관리자 비활성화가 즉시 반영되는지 확인한다.

## 5. 직접 확인하기

`require_admin`과 테스트를 대조한다. 토큰 없음은 401, 유효한 비관리자는 403, 관리자 DB 조회 불가는 503이다. 어떤 경우에 로그인 재시도가 도움이 되는지 구분한다.
