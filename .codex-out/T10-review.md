통과

# T10 독립 리뷰

- **판정: PR #21 반영 보류.** S2 3건, S3 1건. 보류 조건은 S2-1과 S2-2다. OpenAPI 내보내기가 로컬 설정에 의존하고, 같은 그룹에 대기 중인 main push 검사가 후속 실행으로 취소될 수 있다.
- **범위:** `0066619..ace5fa3b7fbcbbaa8b9f9eb4dac4e13d914c5462` (`7868847` 구현, `ace5fa3` 계약 문서). `ddooby-mart-claude-1`과 PR #21에서 같은 head를 확인했다. 변경 16개 파일을 검토했고, 동작 확인에 필요한 기존 앱 초기화·설정·오류 응답·DB 테스트도 읽었다. 로컬 변경 입력과 전체 명령은 지정 커밋의 격리 복제본과 시스템 임시 디렉터리에서 검증했다.

## 지적

### S2-1 · OpenAPI 생성이 환경변수와 `.env` 읽기에 의존한다 · 보류

- 위치: `apps/api/app/cli/export_openapi.py:17,22`, `apps/api/app/main.py:19,57`, `apps/api/app/core/config.py:14–20,40,53–55`. `docs/DEVELOPMENT.md:188`은 환경변수와 `.env`를 읽지 않는다고 명시한다.
- 재현: 환경변수나 임시 작업 디렉터리의 `.env`에 각각 `AI_MONTHLY_BUDGET_USD=review-invalid`를 두고 `python -m app.cli.export_openapi --output -`를 새 프로세스에서 실행하면 둘 다 종료 1, `Settings.ai_monthly_budget_usd`의 `decimal_parsing`으로 실패한다. `app.main` import가 전역 `app = create_app()`을 실행하므로 `build_spec()`에 도달하기 전에 실패한다. 유효한 환경값으로 별도 확인한 결과 `Settings.model_validate({...})`도 명시하지 않은 `ai_monthly_budget_usd`와 `supabase_url`을 채웠다.
- 영향과 제안: API 계약과 무관한 머신별 설정 때문에 `pnpm api:openapi`, `pnpm contract:check`, `pnpm check`가 실패할 수 있다. 내보내기가 가져오는 앱 팩터리에서 런타임 앱 생성 부수 효과를 제거하고, 환경 소스를 호출하지 않는 설정 생성 경로를 사용한다. 기존 Uvicorn 진입점의 런타임 설정 로딩을 유지한다. 깨끗한 프로세스, 잘못된 환경변수, 잘못된 `.env` 세 조건에서 종료 0과 JSON 바이트 일치를 검증한다. 기존 in-process 테스트는 이미 import가 끝난 뒤에 환경을 바꾸고 결과 JSON만 비교해 이 경로를 놓친다.

### S2-2 · 대기 중인 main push CI를 후속 main 실행이 취소한다 · 보류

- 위치: `.github/workflows/ci.yml:17–20`.
- 재현 조건: main push A가 실행 중에 B가 들어오면 B가 대기한다. B가 대기하는 동안 main push C 또는 main의 수동 실행 C를 추가하면 세 실행의 그룹이 모두 `CI-refs/heads/main`이다. GitHub의 기본 대기열은 대기 중인 B를 C로 교체한다. `cancel-in-progress: false`는 실행 중인 A를 보호한다. GitHub 명세와 설정을 대조해 확인했다. [GitHub Actions 동시성 및 대기열](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)
- 영향과 제안: 중간 main 커밋 B는 네 잡을 실행하지 못할 수 있고, 수동 실행도 대기 중인 push를 밀어낼 수 있다. PR에는 PR별 그룹과 이전 실행 취소를 적용하고, push·수동 실행에는 서로 충돌하지 않는 실행별 그룹을 사용한다. 같은 PR과 다른 PR, main push 3건, main 수동 실행의 그룹과 취소 정책을 확인한 뒤 보류를 해제한다.

### S2-3 · 로컬 검사에서 스테이징된 계약이 커밋과 달라도 성공한다

- 위치: `scripts/contract-check.mjs:8,17–19`, `docs/DEVELOPMENT.md:190,193`.
- 재현: 격리 복제본에서 FastAPI 메타데이터 버전을 바꾸고 `pnpm contract:check`를 실행하니 종료 1과 새 JSON이 나왔다. 생성물만 `git add`하고 API 소스를 작업 트리에 둔 상태에서 다시 실행하니 종료 0으로 “커밋된 것과 같다”를 출력했다. `git diff --cached --name-only -- packages/api-client`에는 `openapi.json`이 남아 있었고, 그 인덱스를 커밋하면 API 소스와 스냅숏이 어긋난다. 현재 `git diff`는 작업 트리와 인덱스를 비교한다. 깨끗한 CI checkout의 드리프트 검사는 이 사례에서 계약 차이를 검출한다.
- 제안: 문서가 약속한 커밋 기준을 `HEAD`와 직접 비교한다. 스테이징된 오래된 생성물도 알 수 있도록 인덱스 차이를 함께 다루거나, 커밋 기준 검사와 스테이징 일관성 검사의 의미를 명시한다. 생성물만 스테이징한 경우와 오래된 TS 파일을 스테이징한 경우를 모두 확인한다.

### S3-1 · OpenAPI diff가 없는 API 변경은 호환성 승인 검토를 놓칠 수 있다

- 위치: `docs/api/contract.md:529–534`, `docs/DEVELOPMENT.md:195`, `apps/api/app/core/errors.py:66–73`.
- 재현 조건: 응답 모델을 유지한 채 핸들러가 반환하는 공개 오류 `code`의 의미를 바꾸면, OpenAPI는 `code`를 문자열로 표현하므로 JSON diff가 없을 수 있다. 7.1절은 오류 코드 의미 변경을 breaking으로 적고 리뷰 시작 조건은 `openapi.json` diff로 한정한다.
- 제안: API 동작에 영향을 주는 모든 PR에서 호환성을 판정하고, 스냅숏 diff가 있으면 증거로 활용한다고 7.1절과 DEVELOPMENT에 일치시킨다. timeout의 R01 이관, 관리자 POST idempotency의 T17 이관, 공개·관리자 승인 주체는 요청과 일치한다.

## 직접 확인한 결과

- **격리 macOS arm64 / Python 3.13.0 / Node 24.22.2 / pnpm 12.28.0 / uv 0.13.7.** `pnpm install --offline --frozen-lockfile`과 `pnpm check` 종료 0. 웹 Vitest 320건과 Next 빌드, 웹·계약 패키지 typecheck, Ruff 검사·포맷, Pyright, 깨끗한 계약 검사 통과. 웹의 공개 타입 import는 TS 6.0.3이 검사했고, 계약 패키지의 openapi-typescript 7.13.0은 peer 범위에 맞는 TS 5.9.3과 lockfile에 고정돼 있다. CI 웹과 API 정적·계약 잡의 실제 명령은 `pnpm check` 구성과 일치한다.
- **생성/드리프트.** 서로 다른 `PYTHONHASHSEED` 및 유효한 가짜 호스트 설정으로 생성한 JSON은 저장소와 SHA-256 `e482f3483f44e05bb90f51ba5428c8f363efff7c81f30b602573ec94e1e2c081`로 일치했다. 깨끗한 생성 TS의 SHA-256은 `4b28bd71d45e931e5f608ce54e6716b5a4e3b5efafeb55e355c01bd40611545c`다. 커밋 기준 API 메타데이터 변경으로 JSON이 오래된 경우, 인덱스에 오래된 TS가 있는 경우, 일반 미추적 파일, TS 스테이징 삭제는 각각 종료 1이었다. 두 생성물의 바이트를 CRLF로만 바꾸면 `.gitattributes` 정규화로 비교 종료 0이었다.
- **실제 CI 실행 기록.** PR #21의 `7868847` run 49066706965와 `ace5fa3` run 49067158657에서 `web`, `api-static`, `contract`, `api-db`가 모두 성공했다. 두 `api-db` 로그에 각각 pytest 1,546건 통과·skip 0을 확인했다. 최신 run은 실제 Auth 테스트 12건을 포함했으며 DB 잡 전체 3분 43초, pytest 135.30초로 30분 제한 안이었다. DB·Auth·Data API 경로에 필요한 서비스는 제외 목록 밖에 있다. [구현 run](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/49066706965) · [리뷰 head run](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/49067158657)
- **건너뜀 훅.** 격리 복제본에서 실행 중 skip, skipif, 모듈 수집 skip, importorskip, xfail 표식이 붙은 실제 fixture skip 모두 종료 1이었다. 기대 실패 xfail은 종료 0이었고, 가드를 끄면 일반 skip 종료 0이었다. 전체 pytest에서 TEST_* 없이 가드를 켜면 383 passed, 1,163 skipped, 종료 1이었다. skip 사유와 테스트 위치는 pytest `-ra` 요약에서 확인할 수 있다.
- **워크플로 정적 검토 및 로그.** actionlint 1.7.12 종료 0. `pull_request`의 main 필터에 경로 필터가 없다. 외부 action 4종이 전체 SHA 고정이고 checkout 자격 증명 유지가 꺼져 있다. 워크플로 권한은 `contents: read`이며, `${{ }}`는 동시성 및 고정 uv 버전 설정에 사용한다. `pull_request` 캐시 저장은 PR merge ref에 한정되고, pnpm/uv 캐시는 lockfile을 기준으로 한다. 최신 DB 성공 로그에서 DB URL·publishable·secret 값이 마스킹된 것을 확인했다. 시작 실패는 필터링된 시작 로그를 보여 주며, status 추출 실패는 stderr 억제와 공통 오류 문구 때문에 원인 파악이 제한된다. 포크 실행 가능 여부는 저장소의 포크 정책에 따른다. [GitHub Actions PR 이벤트](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request) · [GitHub Actions 캐시 범위](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#restrictions-for-accessing-a-cache)

## 확인 필요

- 원격 main push·수동·fork 실행 실측, Supabase 시작 실패 로그의 실측, Windows 네이티브 실행, 브랜치 보호 설정 적용 후 필수 검사 동작은 확인 필요다. CI 성공 기록은 기존 run에서 확인했다. 원격 새 실행 없이 동시성은 명세와 설정으로 판정했고, DB가 연결된 전체 테스트는 기존 로그에서 확인했다. 공유 DB에는 연결하지 않았다.
- 해제 기준은 S2-1의 새 프로세스 환경·`.env` 격리와 S2-2의 이벤트별 동시성 정책 해결 및 수정 커밋 재검증이다.

## 재리뷰 1

- **판정: 지적 있음, PR #21 반영 보류 유지.** `ace5fa3..cca3da75ebe54eccefdbb422ac10e7a091c3f678`의 8개 변경 파일을 검증했다. S2-1은 유효한 UTF-8 설정값 처리까지 개선됐으나 파일 읽기 경로가 남아 있다. S2-2, S2-3, S3-1은 해제한다. 이번에 추가된 Windows 테스트 회귀는 S2-R1로 기록하며 보류 사유는 S2-1이다.

### S2-1 · UTF-8로 읽을 수 없는 `.env` 때문에 OpenAPI 생성 실패 · 보류 유지

- 위치: `apps/api/app/cli/export_openapi.py:23–39`, `apps/api/tests/test_export_openapi.py:42–59`, `docs/DEVELOPMENT.md:188`.
- 재현: 격리 복제본의 `apps/api/.env`에 UTF-8에서 유효하지 않은 바이트 `0xff`가 포함된 한 줄을 쓰면 루트 `pnpm api:openapi`가 `UnicodeDecodeError`로 종료 1이다. 임시 작업 디렉터리에서 새 프로세스의 `python -m app.cli.export_openapi --output <임시 파일>`로도 종료 1이었다. 같은 프로세스 시작 조건에서 깨끗한 환경, 숫자 변환이 불가능한 환경변수, 같은 값이 담긴 UTF-8 `.env`는 각각 종료 0이고 저장소 스냅숏과 바이트가 같았다.
- 원인: 잠금된 Pydantic Settings 2.16.4는 `settings_customise_sources()`를 호출하기 전에 `EnvSettingsSource`와 `DotEnvSettingsSource`를 생성한다. `DotEnvSettingsSource`의 초기화가 상속된 `env_vars = self._load_env_vars()`를 실행하면서 파일을 연다. 훅이 제거하는 것은 이후의 값 병합 단계다. 따라서 런타임 앱 import 부수 효과를 없애도 생성 결과가 머신별 파일 읽기 성공에 의존한다.
- 제안 및 해제 조건: 스냅숏에서 설정 소스 생성 경로 자체를 거치지 않게 한다. 현행 필드 기본값만 쓰는 `Settings.model_construct()`를 격리 프로브에서 적용했을 때, 같은 비 UTF-8 파일과 잘못된 환경변수를 함께 두어도 종료 0으로 커밋 스냅숏과 바이트가 같았다. 실제 수정본에서 비 UTF-8 `.env`를 포함한 생성 회귀 테스트와 정상 런타임 설정 로딩을 확인하면 보류를 해제한다.

### S2-R1 · 새 subprocess 테스트가 Windows 텍스트 표준 출력과 LF 파일을 바이트로 비교

- 위치: `apps/api/tests/test_export_openapi.py:32–36,56–60`, `apps/api/app/cli/export_openapi.py:51–53`, `.gitattributes:2`.
- 재현 조건: Windows에서 깨끗한 checkout의 JSON은 LF다. CLI의 `sys.stdout.write(text)`는 Windows CPython 3.13 표준 출력에서 LF를 CRLF로 바꾸고, subprocess가 결과를 바이트 그대로 캡처한다. macOS에서 stdout을 UTF-8·CRLF로 설정해 같은 CLI 경로를 실행하니 종료 0에 CRLF 8,160줄을 출력했고 저장소 파일과 바이트 비교가 실패했다. LF로 정규화하면 일치했다. Windows 네이티브 실행은 확인 필요다. [CPython 3.13 표준 스트림 구현](https://github.com/python/cpython/blob/v3.13.0/Python/pylifecycle.c#L2467-L2476)
- 제안: 환경 독립성 테스트는 실제 `pnpm api:openapi`처럼 임시 파일을 출력하도록 하고, 파일 바이트를 쓰는 경로에서 UTF-8·LF를 고정한다. stdout도 같은 바이트 계약을 보장해야 한다면 해당 경로 역시 UTF-8·LF를 명시하고 별도로 확인한다.

### 해제 및 확인 결과

- **S2-2 해제.** `.github/workflows/ci.yml:17–23`에서 같은 PR의 두 이벤트는 `ci-pr-21`을 공유하고 취소가 켜진다. 다른 PR은 다른 PR 번호, main push 세 건과 수동 실행은 각각 다른 `ci-run-<run_id>`를 사용한다. 저장소 내 실행 ID의 고유성과 그룹 동작 명세를 대조했다. `actionlint` 1.7.12 종료 0. main push·수동 실행·fork의 원격 실행은 확인 필요다. [GitHub Actions 컨텍스트](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#github-context)
- **S2-3 해제.** 격리 복제본에서 깨끗한 checkout과 복원 후에는 `pnpm contract:check` 종료 0이었다. API 메타데이터만 변경, 생성 JSON만 스테이징, 작업 트리는 커밋과 같지만 인덱스에 오래된 TS가 남은 경우, 미추적 파일, TS 스테이징 삭제는 각각 종료 1이었다. 오래된 TS만 남은 경우는 스테이징 차이를 출력했다.
- **S3-1 해제.** `docs/api/contract.md:529`와 `docs/DEVELOPMENT.md:197`은 모두 API 동작에 영향을 주는 PR 전체를 호환성 판정 대상으로 명시한다.
- **런타임 경로.** 이전 `app/main.py`와 새 `app/factory.py`의 `create_app` 함수 AST가 일치한다. 격리된 새 프로세스에서 Uvicorn이 기존 `app.main:app`을 로드했고, 기존 `app.main.create_app` import가 같은 함수를 가리켰다. 정상 `.env`의 CORS 설정과 요청 ID, `/health/live` 200, DB 설정 없는 `/health/ready` 503 및 `not_configured`, `/openapi.json` 200을 확인했다.
- **직접 실행 및 기존 CI.** macOS 격리 checkout에서 frozen install 및 `pnpm check` 종료 0, 웹 테스트 320건. DB 변수 없이 `pnpm api:test`는 387건 통과·1,163건 건너뜀으로 종료 0이었다. PR #21의 동일 head에서 기존 run 49068374658의 4개 잡 성공과 `api-db` 로그의 1,550건 통과·건너뜀 0을 확인했다. 원격 CI 추가 실행과 공유 DB 접근 없이 검증했다. [PR CI 실행](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/49068374658)

## 재리뷰 2

- **판정: 통과, PR #21 반영 보류 해제.** `cca3da7..57cb0f09c04cbd84489cb0f38183e260929dfba3`의 변경 3개 파일을 검증했다. S2-1과 S2-R1을 해제한다. 검토 범위에서 새 지적은 없다.

### S2-1 · 환경과 `.env` 격리 확인 · 해제

- `apps/api/app/cli/export_openapi.py:23–29`에서 스냅숏 전용 `Settings.model_construct()`를 호출한다. 현재 설정 인스턴스의 필드 값은 선언된 기본값과 모두 같고, 내보내기 경로는 런타임 앱을 import하지 않는다. 별도 프로세스의 파일 열기 감사 이벤트에서도 모듈 import와 `build_spec()` 중 `.env`를 연 기록이 없었다.
- 임시 디렉터리에서 깨끗한 입력, 잘못된 환경변수, 잘못된 값이 들어 있는 UTF-8 `.env`, 비 UTF-8 `.env` 단독, 비 UTF-8 `.env`와 잘못된 환경변수 동시 입력의 다섯 경우를 직접 실행했다. 모두 종료 0이며 JSON이 커밋 스냅숏과 바이트 단위로 일치했다. 같은 비 UTF-8 입력으로 이전 커밋 `cca3da7`을 실행하면 `UnicodeDecodeError`로 종료 1이었다. 수정본에서 동일한 입력을 격리 checkout의 `apps/api/.env`와 셸 환경에 넣고 루트 `pnpm contract:check`를 실행해도 종료 0이었다.
- **런타임 계약 회귀 확인.** 깨끗한 설정과 CORS·DB URL·Supabase URL·AI 예산 값을 지정한 유효한 `.env` 설정으로 각각 Uvicorn의 `app.main:app`을 로드했다. 두 경우 모두 `GET /openapi.json`과 생성 스냅숏의 JSON이 일치했다. `title`은 `ddooby-mart API`, `/docs`는 200, `/redoc`은 404였다. 설정한 origin에서만 CORS 응답 헤더가 붙었고, 기본 환경의 readiness는 DB 미설정 503이었다. `factory.py`에서 설정으로 분기하는 부분은 CORS 미들웨어이며, title·문서 URL·라우터 등록은 고정값이다. DB·인증 설정은 요청 처리 의존성에서 사용한다.

### S2-R1 · 파일 및 stdout UTF-8·LF 확인 · 해제

- `apps/api/app/cli/export_openapi.py:40–48`에서 UTF-8로 인코딩한 동일한 바이트를 파일과 stdout 버퍼에 쓴다. CP949·CRLF 텍스트 stdout을 흉내 낸 별도 프로세스에서 `57cb0f0`의 stdout은 커밋 스냅숏과 일치했고 CR은 0개였다. 동일 조건의 `cca3da7` 출력에는 CRLF가 8,160개 있어 바이트 비교에 실패했다. CLI 파일 출력도 스냅숏과 일치했다.
- JSON SHA-256 `e482f3483f44e05bb90f51ba5428c8f363efff7c81f30b602573ec94e1e2c081`, 생성 TS SHA-256 `4b28bd71d45e931e5f608ce54e6716b5a4e3b5efafeb55e355c01bd40611545c`. 생성물 커밋과 워크플로 정의의 변경은 없다.

### 기타 검증 및 확인 필요

- 격리 macOS checkout에서 frozen install 및 `pnpm check` 종료 0, 웹 테스트 320건 통과. DB 변수 없이 실행한 `pnpm api:test` 종료 0, 391건 통과·1,163건 건너뜀. 내보내기 테스트 12건 모두 실행했다.
- PR #21의 기존 run 49069343179에서 동일 커밋과 4개 잡 성공을 확인했다. `api-db` 로그는 1,554건 통과·건너뜀 0, pytest 110.12초였다. [PR CI 실행](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/49069343179)
- Windows 네이티브 실행, 원격 main push·수동·fork 실행, 브랜치 보호 적용 후 동작은 확인 필요다. 공유 DB 접속과 원격 CI 신규 실행 없이 검증했다.
