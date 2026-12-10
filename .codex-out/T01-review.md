지적 있음

# T01 독립 리뷰 · PR #2

검토 기준은 `fd2882f...797459d`이며 대상 커밋은 `fc1c8f0`, `663cf7f`, `797459d`다. S2 1건을 확인했다. 이번 리뷰에서 반영 보류 기준에 해당하는 문제는 확인하지 못했다.

## S2 · 로컬 Studio가 애플리케이션의 OpenAI 키를 읽는다

- 위치는 `supabase/config.jsonc:117`, `.env.example:17`, `docs/DEVELOPMENT.md:59`다.
- 조건은 운영 또는 Preview의 `OPENAI_API_KEY`가 개발 셸에 export되어 있거나 Supabase CLI가 읽는 루트 또는 `supabase/` 환경 파일에 있을 때다. 이 상태에서 로컬 스택을 시작하면 설정의 `env(OPENAI_API_KEY)`가 해석되고, CLI 3.6.0은 그 값을 Studio 컨테이너의 `OPENAI_API_KEY`에 전달한다. Studio AI 사용량이 해당 키의 환경으로 청구될 수 있다. `apps/api/.env`에만 기록한 값은 위 경로에 해당하지 않는다. 실제 키 사용이나 브라우저 노출 여부는 확인하지 않았다. [CLI 3.6.0 Studio 컨테이너 소스](https://github.com/supabase/cli/blob/v3.6.0/apps/cli/src/commands/start/services/studio.service.ts#L79-L103) · [CLI 환경 파일 우선순위](https://supabase.com/docs/guides/local-development/cli/migrating-to-v3#flags-and-environment-variables-override-config)
- Studio의 선택 설정인 `openai_api_key`를 제거하거나 Studio 전용 개발 변수로 변경할 것을 제안한다. 개발 문서 5절에는 운영·Preview 키의 배포 환경별 저장 위치와 로컬 앱용 파일의 용도를 명시한다. 수정 후 실제 키 없이 더미 값으로 Studio 환경에 앱 키가 전달되지 않는지 확인한다.

## 독립 확인

- **DB 대상**. `package.json:16`의 `supabase db reset --local`과 설치된 CLI 3.6.0의 도움말을 확인했다. 고정 버전의 대상 선택 소스에서 `--local`은 로컬 대상을 선택하며 `--remote`, `--linked`, `--db-url`, `--project-ref`와 함께 들어오면 충돌 오류가 발생한다. 인자 없는 루트 명령은 기존 link가 있어도 로컬을 선택한다. `--local`은 3.6.0에서 동작하는 호환 플래그이며 v4 제거 예정이므로 CLI 메이저 버전 변경 시 같은 안전 조건을 재검증해야 한다. 사용자가 결정한 공유 로컬 DB의 초기화 영향 및 T04 재검토는 개발 문서 60~62줄에 기록되어 있다. [CLI 3.6.0 대상 선택 소스](https://github.com/supabase/cli/blob/v3.6.0/apps/cli/src/command-internal/target/target-selector.ts#L112-L186) · [CLI v3 플래그 변경 안내](https://supabase.com/docs/guides/local-development/cli/migrating-to-v3#deprecated-target-flags)
- **Git과 웹 공개 변수**. `git ls-tree -r --name-only 797459d`에서 추적된 환경 파일은 루트 `.env.example` 1개다. `git check-ignore -nv --no-index`로 루트·앱의 `.env`, `.env.local`, `.env.production`과 Supabase link 상태 경로가 무시되고, `.env.example`은 루트와 앱 경로에서 예외임을 확인했다. 예시의 `NEXT_PUBLIC_*`에는 로컬 URL, 비어 있는 공개용 publishable 키, 지역 코드만 있다. Supabase secret과 OpenAI·공공 API 키는 접두사 없이 빈 값으로 선언한다. T02/T03에서 실제 환경변수 로딩과 웹 빌드 검증이 필요하다.
- **Windows 확인 필요**. 루트 스크립트에 POSIX 셸 구문이 없고 lockfile에는 Windows x64와 ARM64용 CLI 3.6.0 패키지가 모두 있다. 정적 판단으로는 Node MSI에서 Corepack 기능을 제외했거나 설치 디렉터리에 shim을 쓰기 어려운 계정에서 개발 문서 20줄이 실패할 수 있다. Windows 실행은 확인하지 않았다. [Corepack 설치 및 shim 안내](https://github.com/nodejs/corepack#how-to-install)
- **범위와 실행 한계**. 명령 동작을 확인하기 위해 설치된 CLI 도움말과 동일 버전의 공개 소스, 운영 규칙을 확인하기 위해 SPEC/PLAN/WORKFLOW, Windows 패키지 선택을 확인하기 위해 lockfile을 추가로 읽었다. `git diff --check fd2882f...797459d`는 종료 0이었다. macOS에서 설치와 DB 수명주기 명령이 종료 0이었다는 결과는 claude-main의 실행 기록을 인용했다. 공유 DB 명령과 원격 Supabase 접속은 수행하지 않았다. workspace가 아직 없어 lint/typecheck/test/build의 실제 검사 결과도 확인할 수 없다.

## 재리뷰 1

**통과. S2 해소.** PR #2 수정 커밋 `4d37f00eea2b79829485201979b361a929a98196`을 기준으로 기존 지적을 재검토했다.

- **독립 확인**. `supabase/config.jsonc:110`의 Studio 설정을 파싱해 `openai_api_key` 속성 제거와 Studio 활성화, 포트, API 주소를 확인했다. CLI 3.6.0에서 해당 설정값이 없으면 Studio 컨테이너의 `OPENAI_API_KEY`는 빈 문자열이 된다. `docs/DEVELOPMENT.md:59`~61은 운영·Preview 키의 배포 환경 저장 위치, 로컬 앱별 파일, 셸 및 Supabase CLI가 읽는 파일의 사용 제한을 명시한다. `git diff --check 797459d..4d37f00` 종료 0. [CLI 3.6.0 Studio 컨테이너 소스](https://github.com/supabase/cli/blob/v3.6.0/apps/cli/src/commands/start/services/studio.service.ts#L79-L103)
- **claude-main 실행 기록**. 수정 커밋에서 더미 `OPENAI_API_KEY`를 개발 셸에 지정해 로컬 스택을 기동한 뒤, Studio 컨테이너의 해당 값이 비어 있음을 확인하고 스택을 중지했다. Codex는 공유 스택을 다시 기동하지 않았으며 DB 초기화와 원격 접속도 수행하지 않았다.
