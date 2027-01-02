# 개발 환경과 실행 명령 (T01)

> 상태: 2026-12-10 T01에서 macOS(arm64)로 실제 실행해 확인. Windows 11은 2027-01-01에 준비 순서를 확인했다(2.1절).
> 근거 계획: [PLAN 5절](PLAN.md). 이 문서가 "확정 명령"의 기준이다.

## 1. 필요한 도구

| 도구 | 버전 | 설치 | 비고 |
|---|---|---|---|
| Node.js | 24.x (`.nvmrc`) | nvm / 공식 설치본 | `package.json` engines `>=24 <25` |
| pnpm | 12.28.0 | `corepack enable pnpm` | `packageManager` 필드로 고정, 전역 설치 불필요 |
| Docker | Desktop 실행 중 | Docker Desktop | 로컬 Supabase 실행에 필요 |
| Supabase CLI | 3.6.0 | `pnpm install` (devDependency) | 전역 CLI 대신 `pnpm exec supabase` / `pnpm db:*` 사용 |
| uv | 0.13 이상 (T03 확인 0.13.7) | Homebrew / 공식 설치본 | apps/api 의존성·실행. `apps/api/uv.lock` 커밋 |
| Python | 3.13 | `uv python install 3.13` | `apps/api/.python-version`으로 고정(T03), `requires-python >=3.13,<3.14`. 3.14는 의존성 호환 확인 전 |

- 이미지 의존성(T11, `apps/api/pyproject.toml` 고정): Pillow 13.0.0, HEIC는 pillow-heif 1.9.0(번들 libheif 1.23.7). **pillow-heif 바이너리 휠은 GPLv2**(x265 인코더 번들, 우리는 디코드만 씀) — 서버 내부 실행만이라 2026-12-14 사용자가 위험 수용. 앱·컨테이너 이미지를 외부에 배포하게 되면 다시 검토한다(contract 5.5.4)

## 2. 처음 받았을 때

```bash
corepack enable pnpm
pnpm install
pnpm db:start          # Docker 실행 중이어야 함. 처음엔 이미지 내려받기로 수 분
```

`pnpm db:start` 출력의 키를 [.env.example](../.env.example)에 맞춰 `apps/web/.env.local`, `apps/api/.env`로 복사한다.
AI 추출(T13)을 로컬에서 눌러 보려면 `apps/api/.env`에 `AI_PROVIDER=mock`을 명시한다(비우면 꺼짐 — 추출 요청이 503 `AI_UNAVAILABLE`). `openai`는 비용 예약(T14)·사용자 승인 전에는 쓰지 않는다.

참고 시세 수집(T18)을 로컬에서 눌러 보려면 `apps/api/.env`에 `REFERENCE_PROVIDER=mock`을 명시한다(비우면 꺼짐 — 수집 요청이 503 `REFERENCE_UNAVAILABLE`). `live`는 `KAMIS_API_KEY`·`KAMIS_API_ID`·`KCA_API_KEY`와 사용자 승인이 있을 때만 쓴다. 실호출로 확인하지 못한 항목은 [contract 5.11.5](api/contract.md)에 있다.
`apps/api/.env`의 `DATABASE_URL`은 API 로그인 역할을 먼저 만들어야 쓸 수 있다(3절 "DB 스키마·역할"). 만들기 전에는 `/health/ready`가 503이다.

### 2.1 Windows 11에서 준비하기 (2027-01-01 확인)

명령은 PowerShell에서 실행한다. 관리자 승인 창은 제한 시간이 지나면 취소로 처리되므로, 설치는 **터미널(관리자)** 를 직접 열어 하는 편이 확실하다.

1. 도구 설치. `OpenJS.NodeJS.LTS`는 24가 아니므로 쓰지 않는다
   ```powershell
   winget install --id OpenJS.NodeJS.24 -e --source winget
   winget install --id astral-sh.uv -e --source winget
   ```
2. WSL2와 Docker Desktop. 설치한 뒤 시작 메뉴의 **다시 시작**으로 재부팅하고 Docker Desktop을 실행해 약관에 동의한다(Docker 로그인은 필요 없다)
   ```powershell
   winget install --id Microsoft.WSL -e --source winget --installer-type wix --force
   dism /online /enable-feature /featurename:VirtualMachinePlatform /all /norestart
   winget install --id Docker.DockerDesktop -e --source winget
   ```
   `wsl --status`가 `REGDB_E_CLASSNOTREG`로 실패하면 스토어 앱만 있고 본체가 없는 상태다. 위 첫 줄의 `--installer-type wix`(MSI)로 해결했다. 이 옵션을 빼면 이미 설치된 스토어 앱을 다시 설치하려다 실패한다
3. 새 터미널을 열고 pnpm을 켠다. Node가 `Program Files`에 있어 사용자 폴더에 설치한다
   ```powershell
   corepack enable --install-directory "$env:APPDATA\npm" pnpm
   pnpm.cmd install
   pnpm.cmd api:sync
   pnpm.cmd db:start
   ```
4. API 로그인 역할(3절 "DB 스키마·역할") → 환경 파일(위) → 관리자 계정(3절 "관리자 인증") 순서로 만든다. 3절의 `bash` 예시 중 아래 둘은 PowerShell에서 그대로 실행되지 않는다
   - 역할 만들기: 대화형 방법(`docker exec -it ...` 뒤 `\password`)을 쓴다. 비대화형 예시의 `< 파일`과 줄 끝 `\`는 PowerShell 문법이 아니다
   - `INTERNAL_API_KEY`: PowerShell에는 `openssl`이 없을 수 있다. 대신 아래 명령을 쓴다
     ```powershell
     node -e "console.log(require('crypto').randomBytes(32).toString('hex'))"
     ```

알아 둘 점:

- **PowerShell에서는 `pnpm.cmd`를 쓴다.** Git Bash에서는 `pnpm`도 된다. 다만 Git Bash의 `PATH`에 `$APPDATA/npm`처럼 `C:\...` 형식 경로를 직접 넣으면 `Cannot find module ...corepack\dist\pnpm.js`로 실패한다. `$(cygpath -u "$APPDATA")/npm`으로 바꿔 넣는다
- **`supabase_vector_ddooby-mart`가 재시작을 반복한다.** 로그 수집 컨테이너가 Docker에 접근하지 못해서다. DB·Auth·Storage 동작과 `db:start`의 종료 코드에는 영향이 없었다
- **텍스트 파일은 인코딩을 적는다.** 한글 Windows의 기본 인코딩은 cp949라 `read_text()`·`write_text()`에 `encoding="utf-8"`이 없으면 macOS·CI에서 통과한 코드가 깨진다
- **`os.open`에는 `O_BINARY`를 더한다.** 없으면 `\n`이 `\r\n`으로 바뀌어 사진 같은 이진 파일이 깨진다(T20 평가 도구에서 발견해 고쳤다)
- **하위 프로세스에 환경변수를 골라 넘길 때 `SYSTEMROOT`를 남긴다.** 없으면 소켓을 초기화하지 못한다(`WinError 10106`)
- **실제 자료가 있는 로컬 DB에서는 DB 테스트를 돌리지 않는다.** 공유 DB를 쓰므로 별도 Supabase(다른 프로젝트 이름·포트)를 띄워 실행한다

## 3. 루트 명령 — 확인 결과

| 명령 | 하는 일 | 2026-12-10 결과 |
|---|---|---|
| `pnpm install` | 의존성 설치(Supabase CLI 포함) | 종료 0 |
| `pnpm db:start` | 로컬 Supabase 실행 | 종료 0 |
| `pnpm db:status` | 로컬 주소·키 확인 | 종료 0 |
| `pnpm db:reset` | **로컬 DB만** 초기화 후 migration·seed 재적용 (`--local` 고정) | 종료 0 (migration 0개). 2026-12-11 T04: migration 1개, 2회 연속 종료 0 |
| `pnpm db:stop` | 로컬 Supabase 중지 | 종료 0 |
| `pnpm lint` / `typecheck` / `test` / `build` | 모든 workspace의 같은 이름 스크립트 실행 | 종료 0 — **검사 대상 workspace 없음, 실제 검사는 미확인** |
| `pnpm lint` / `typecheck` / `test` / `build` (T02 이후) | apps/web: ESLint(eslint-config-next) · `next typegen && tsc --noEmit` · Vitest · `next build` | 2026-12-10 T02 종료 0 — apps/web 실제 검사 |
| `pnpm web:dev` | apps/web 개발 서버 (포트 3001, claude-1 기본) | 2026-12-10 T02 확인. 다른 포트: `pnpm --filter @ddooby-mart/web exec next dev --port <포트>` |
| `pnpm web:build` / `web:start` | apps/web 운영 빌드 / 실행(3001) | build 종료 0 |
| `pnpm web:lint` / `web:typecheck` / `web:test` | apps/web만 검사 | 종료 0 |

### API 명령 (T03, 2026-12-10 macOS arm64 확인)

apps/api 안에서 `uv run ...`으로 직접 실행해도 되고, 루트에서 `pnpm api:*`로 실행해도 된다.

| 명령 | 하는 일 | 2026-12-10 결과 |
|---|---|---|
| `pnpm api:sync` (`uv sync --locked`) | Python 3.13 가상환경·의존성 설치 | 종료 0 |
| `pnpm api:lint` (`ruff check .` + `ruff format --check .`) | 린트·포맷 검사 | 종료 0 |
| `pnpm api:format` (`ruff format .`) | 포맷 적용 | 종료 0 |
| `pnpm api:typecheck` (`pyright`, strict) | 타입 검사 | 종료 0, 오류 0 |
| `pnpm api:test` (`pytest`) | API 테스트 | 종료 0. DB·Storage·Auth 변수가 없으면 그 테스트는 건너뛴다(아래) |
| `pnpm api:check` | lint → typecheck → test | 종료 0 |
| `pnpm api:dev` | 개발 서버. 포트를 안 주면 uvicorn 기본 `:8000`, 탭별 포트는 `pnpm api:dev --port 8002`(스크립트에 `--port`가 없어 인자가 하나만 들어간다, T05 리뷰 S3-6) | `/health/live` 200 확인 |

- 실제 DB 성공 경로 테스트는 `TEST_DATABASE_URL`이 없을 때만 건너뛴다. 값이 있으면 반드시 실행하고, DB에 닿지 못하면 **실패**한다. 로컬 Supabase 실행 중:
  `TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:54322/postgres uv run pytest`. 테스트 수는 계속 늘어 여기 적지 않는다
- `/health/ready`가 DB를 보려면 `apps/api/.env`에 `DATABASE_URL`을 둔다. 없으면 503 `not_configured`. T04부터는 아래 API 로그인 역할로 접속한다.
- 루트 `pnpm lint`/`typecheck`/`test`/`build`(pnpm -r)는 JS workspace(apps/web·packages/api-client)만 돈다. apps/api는 `pnpm api:*`로 따로 돌린다(T10 결정). 둘을 한 번에 보려면 `pnpm check`(정적 검사, 아래 "계약·CI")를 쓰고, DB·Auth 포함 API 테스트는 `pnpm api:test`에 TEST_* 변수를 주거나 CI `api-db` 잡이 맡는다.

### DB 스키마·역할 (T04, 2026-12-11 macOS arm64 확인)

스키마 설명은 [docs/db/schema.md](db/schema.md). 도메인 표는 `app` 스키마에 있고 Data API에는 노출되지 않는다.

**역할**

| 역할 | 용도 | 만드는 곳 |
|---|---|---|
| `postgres` | migration 역할(표 소유자). 테스트의 `TEST_DATABASE_URL` | Supabase 기본 |
| `app_api` (NOLOGIN) | API 실행 권한 묶음 | migration |
| `ddooby_api` (LOGIN, 로컬 예시 이름) | API가 실제로 접속하는 역할. `app_api`를 받는다 | 각자 로컬에서 직접. **비밀번호는 Git·셸 기록에 남기지 않는다** |

로컬 API 로그인 역할 만들기. **`db:reset`은 이 역할과 Auth 사용자(관리자)를 지운다** — reset 뒤에는 역할을 다시 만들고(아래 비대화형 방법이 편하다) `pnpm admin:create`로 관리자도 다시 만든다(2026-12-12 정정, 이전 문구 "reset 뒤에도 남는다"는 틀림):

```bash
docker exec -it supabase_db_ddooby-mart psql -U postgres -d postgres
```
```sql
create role ddooby_api login inherit;
grant app_api to ddooby_api;
\password ddooby_api
```

`\password`는 입력을 화면·기록에 남기지 않는다.

**비대화형(CI·Preview·스크립트)** — 사람이 입력할 수 없을 때(T05 리뷰 S3-6). 평문 비밀번호는 표준 입력으로만 받고, psql에는 SCRAM-SHA-256 검증값만 넘긴다. 명령행 인자·셸 기록·psql 기록·서버 문장 로그에 평문이 남지 않는다.

```bash
pnpm -s api:role-sql --role ddooby_api --password-stdin < <비밀번호 한 줄이 든 파일> \
  | docker exec -i supabase_db_ddooby-mart psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q
```
- 터미널에서는 `--password-stdin`을 빼면 두 번 입력받는다(화면 표시 안 함)
- 역할이 없으면 만들고 `app_api`를 준다. 있으면 비밀번호만 바꾼다(재실행 가능). 이미 있는 역할에 SUPERUSER·BYPASSRLS 등 위험 속성이 있으면 실패한다
- 비밀번호 16자 이상, 공백 없는 ASCII. 운영 비밀번호 보관 위치는 배포 태스크에서 정한다

그다음 `apps/api/.env`의 `DATABASE_URL`을 `postgresql://ddooby_api:<정한 비밀번호>@127.0.0.1:54322/postgres`로 둔다. API가 `postgres`로 접속하면 RLS·최소 권한이 무의미해지므로(`postgres`는 BYPASSRLS·표 소유자) 쓰지 않는다.

**DB 테스트** (`apps/api/tests/db/`, 2026-12-11 결과)

| 변수 | 값 | 없으면 |
|---|---|---|
| `TEST_DATABASE_URL` | migration 역할 접속 문자열. 로컬 `postgresql://postgres:postgres@127.0.0.1:54322/postgres` | DB 테스트 전체 건너뜀. **있으면 반드시 실행하고, 닿지 못하면 실패** |
| `TEST_SUPABASE_URL` · `TEST_SUPABASE_PUBLISHABLE_KEY` | `http://127.0.0.1:54321` · `pnpm db:status`의 `PUBLISHABLE_KEY`(로컬 공개 키) | Data API HTTP 확인(3건)만 건너뜀 |

```bash
TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:54322/postgres \
TEST_SUPABASE_URL=http://127.0.0.1:54321 TEST_SUPABASE_PUBLISHABLE_KEY=<db:status 값> \
pnpm api:check
```
→ 두 번 연속 실행해도 같은 결과여야 하고, 실행 뒤에는 `app` 표 행 수 0·테스트 역할 0개.

- API 실행 역할 검증은 **실제 로그인**으로 한다. 테스트 세션이 시작될 때 `postgres`로 임의 이름(`ddooby_api_test_*`)·임의 비밀번호의 로그인 역할을 만들어 `app_api`를 주고, 끝나면 지운다
- 데이터는 테스트마다 트랜잭션 롤백. 동시성 테스트(X1~X4)만 커밋하고 끝에 자기 행을 지운다. 시드에 기대지 않는다
- 테스트는 `db:reset`을 부르지 않는다. 테스트 중에는 `auth.users`에 임시 사용자 1명을 만들었다 지운다

### seed와 공유 DB 규칙 (T06, 2026-12-11)

- `pnpm db:reset`은 migration 뒤 `supabase/seed.sql`을 넣는다: 지역 `dasan-jigeum` 1개, 카테고리 8개(목록은 [schema.md](db/schema.md) "seed"). 마트는 없다. 다시 실행해도 같은 결과(code 기준 `on conflict do nothing`)
- **사용자 결정(2026-12-11)**: 로컬 DB 공유 유지. migration·seed·`db:reset`은 claude-2만 하고, 실행 직전·직후 claude-main에 한 줄 알린다. 테스트는 다른 탭과 동시에 돌려도 부딪히지 않게 고유 코드(`t06-<hex>` 등)·롤백·자기 행 정리를 쓴다. 두 탭이 동시에 migration이 필요하면 그때 다시 정한다
- **main에 반영된 migration은 고치지 않는다.** `supabase db push`·`migration up`은 적용 이력에 있는 버전을 다시 실행하지 않으므로, 이미 적용된 파일을 고쳐도 그 DB에는 반영되지 않는다. main 반영 뒤 변경은 새 migration 파일로만 한다(T06 migration은 main 반영 전이라 리뷰 수정 중 직접 고쳤다)
- **운영 반영에 seed를 넣지 않는다**: `supabase db push`에 `--include-seed`를 쓰지 않는다(seed는 로컬 `db:reset` 전용)
- DB를 쓰는 엔드포인트는 `app/db/connection.py`의 `DB`(=`Depends(get_db, scope="function")`)만 쓴다. 커밋이 응답 전에 끝나서 201·200이면 저장 완료, 커밋 실패는 503이다. 기본 수명(`Depends(get_db)`)으로 바꾸면 응답 뒤에 커밋돼 실패가 성공으로 나간다(T06 리뷰 S1-1, 회귀 테스트 `test_failure_at_commit_or_query_is_503_and_nothing_saved`)
- 카탈로그 API 테스트(`tests/db/test_catalog_api.py`)는 API가 커밋하므로 테스트마다 만든 지역·마트·카테고리를 끝에 지운다. 공개 목록은 seed·다른 탭 데이터와 섞이므로 "내 행이 있다/없다"로만 확인한다

### 관리자 인증 (T05, 2026-12-11 macOS arm64 확인)

규칙은 [API 계약 5절](api/contract.md). 로컬 Supabase 설정(`supabase/config.jsonc`): 공개 가입 끔(`auth.enable_signup = false`), 비밀번호 최소 12자, TOTP 등록·확인 켬, access token 900초(T05-F).

**Auth 설정을 바꿨을 때 — 로컬 Supabase 재시작** (공유 DB라 다른 탭도 끊긴다. 직전·직후 claude-main에 알린다)

```bash
pnpm db:stop     # 기본으로 데이터 볼륨을 보존한다(--no-backup 쓰지 않는다)
pnpm db:start
```
확인: `curl -s http://127.0.0.1:54321/auth/v1/settings -H "apikey: <PUBLISHABLE_KEY>"`의 `disable_signup`이 `true`. TOTP·토큰 수명은 `docker exec supabase_auth_ddooby-mart printenv GOTRUE_MFA_TOTP_ENROLL_ENABLED GOTRUE_MFA_TOTP_VERIFY_ENABLED GOTRUE_JWT_EXP`가 `true`·`true`·`900`. 2026-12-11 재시작 뒤 migration·`app_api` 역할·데이터 유지 확인.

**첫 관리자 만들기** (서버 전용. 공개 가입이 꺼져 있어 이 방법뿐이다)

`apps/api/.env`에 `SUPABASE_URL`, `SUPABASE_SECRET_KEY`(로컬은 `pnpm db:status`의 `SECRET_KEY`), `ADMIN_SETUP_DATABASE_URL`(소유자 연결, 로컬 `postgresql://postgres:postgres@127.0.0.1:54322/postgres`)을 둔다.

```bash
pnpm admin:create --email admin@example.com --display-name "운영자"
# 비밀번호를 두 번 입력(화면에 표시 안 함, 12자 이상)
```
- Admin API로 이메일 확인된 Auth 사용자를 만들고 `app.admin_users`에 넣는다. 표 추가가 실패하면 만든 Auth 사용자를 지운다
- 비밀번호는 인자로 받지 않는다. 자동화에서는 `--password-stdin`(표준 입력 첫 줄)
- `ADMIN_SETUP_DATABASE_URL`은 이 스크립트만 쓴다. **운영 API 서버 환경변수에는 넣지 않는다**(API 실행 역할은 `admin_users` 쓰기 권한이 없다)
- 관리자 비활성화는 아직 명령이 없다. 소유자 연결로 `update app.admin_users set active = false where user_id = …`(관리자 관리 화면은 후속 태스크). **계정 즉시 차단은 이 방법뿐이다** — 로그아웃해도 이미 발급된 access token은 만료(최대 15분)까지 유효하지만, 비활성화는 다음 요청부터 403이다
- 스크립트가 `admin_users` 추가에 실패하고 Auth 사용자 삭제까지 실패하면, 남은 `user_id`와 정리 방법을 출력하고 종료 코드 1로 끝난다(T05 리뷰 S3-4)

**2단계 인증 초기화** (T05-F, 인증 앱을 모두 잃어버렸을 때. 서버 전용)

```bash
pnpm admin:reset-mfa --email admin@example.com
```
- `ADMIN_SETUP_DATABASE_URL`(소유자 연결)만 쓴다. 관리자 한 명의 인증 앱과 세션을 **한 트랜잭션**에서 지운다. 실패하면 아무것도 바뀌지 않고 종료 코드 1이다. 여러 번 실행해도 안전하다
- Supabase Admin API를 쓰지 않는 이유: 사용자 id로 세션을 끝내는 호출이 없고, 인증 앱만 지우면 기존 세션이 `aal1`로 계속 갱신된다(2026-12-26 로컬 실측). 대신 Supabase가 관리하는 `auth.mfa_factors`·`auth.sessions`에 기댄다. Supabase를 올린 뒤에는 `tests/db/test_admin_auth.py`로 확인한다
- 초기화한 계정은 **비밀번호만으로 새 인증 앱을 등록할 수 있다**. 비밀번호 유출이 의심되면 비밀번호도 바꾼다. 이미 발급된 access token은 최대 15분 유효하므로 즉시 막으려면 `admin_users.active = false`

**로그인 시도 제한** (T05-F, [계약 5.21절](api/contract.md)): `INTERNAL_API_KEY`를 `apps/api/.env`와 `apps/web/.env.local`에 같은 값으로 둔다(32자 이상, `openssl rand -hex 32`). 없거나 짧으면 API 내부 경로가 503이고 웹 로그인이 진행되지 않는다. 키를 바꾸면 저장된 해시와 이어지지 않아 시도 횟수가 처음부터 다시 센다. 로컬 잠금을 풀려면 소유자 연결로 `delete from app.login_attempts`.

**가격 체크·장바구니 빈도 제한** (R01-A, [계약 5.23절](api/contract.md)): 접속 위치마다 60초에 두 경로를 합쳐 60건. 위와 같은 `INTERNAL_API_KEY`를 쓴다. 로컬은 `CLIENT_IP_HEADER`가 비어 있어 웹으로 들어온 요청이 모두 한 위치이고, API(8000번대 포트)를 직접 부르면 "직접 호출"로 따로 센다. 기록은 API 메모리에만 있어 API를 다시 시작하면 처음부터 센다.

**API 문서 페이지** (R01-A): `/docs`와 `/openapi.json`은 기본으로 꺼져 있다(404). 로컬에서 보려면 `apps/api/.env`에 `API_DOCS_ENABLED=true`를 두고 API를 다시 시작한다. 켜지 않아도 `packages/api-client/openapi.json`에 같은 내용이 있다.

**인증 테스트**

| 테스트 | 필요 변수 | 내용 |
|---|---|---|
| `tests/test_security.py`, `tests/test_admin_me.py`, `tests/test_create_admin.py` | 없음 | 로컬 생성 키로 JWT·JWKS 캐시·`/admin/me` 401/403/503 |
| `tests/db/test_admin_auth.py` | `TEST_DATABASE_URL`, `TEST_SUPABASE_URL`, `TEST_SUPABASE_PUBLISHABLE_KEY`, **`TEST_SUPABASE_SECRET_KEY`**(`db:status`의 `SECRET_KEY`) | 실제 Auth로 사용자 생성·로그인·TOTP 등록과 확인 → 200, 비밀번호만 통과한 세션 403 `MFA_REQUIRED`, 갱신 뒤 aal2 유지, aal1에서 앱 등록·삭제 거부, 예비 앱, 초기화와 실패 시 되돌리기(T05-F). TOTP가 켜진 스택이 필요하다. 비관리자·비활성 403, 변조·API 키 401, 가입 거부, 생성 스크립트 실패 시 되돌리기. 만든 사용자·행은 끝에 지운다 |
| `tests/test_login_attempt_api.py`, `tests/test_reset_admin_mfa.py`, `tests/db/test_login_attempts.py` (T05-F) | DB 테스트만 `TEST_DATABASE_URL` | 내부 키 401·503, 422에 입력값 미포함, 이메일·IP 묶기, 한도·대기 시간·해제·동시 요청·교착·정리, 해시만 저장 |
| `tests/db/test_collection_api.py`, `tests/db/test_collection_storage_privacy.py` (T11) | `TEST_DATABASE_URL`, `TEST_SUPABASE_URL`, `TEST_SUPABASE_SECRET_KEY`(권한 테스트는 `TEST_SUPABASE_PUBLISHABLE_KEY`도) | 실제 로컬 Storage로 서명 업로드·검증·확정·취소·바이트 조회, 형식 위장·잘림·압축 폭탄·HEIC·회전·GPS·15MiB·10장·중복·Storage 장애·실패 순서별 잔여물. 버킷 비공개(키 없음·publishable·로그인 사용자 거부). 만든 수집 행·Storage 객체는 끝에 지운다 |
| `tests/test_collection_storage_stream.py` (T11 리뷰 1차) | 없음 | Storage 응답·클라이언트 소유권: 정상 끝·클라이언트 끊김·Storage 중간 끊김·오류 본문 읽기 실패에서 닫힘과 503 매핑(MockTransport) |

```bash
TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:54322/postgres \
TEST_SUPABASE_URL=http://127.0.0.1:54321 TEST_SUPABASE_PUBLISHABLE_KEY=<db:status 값> \
TEST_SUPABASE_SECRET_KEY=<db:status 값> pnpm api:check
```
→ 변수 4개가 모두 있으면 건너뜀 0이어야 한다. 하나라도 없으면 그 테스트와 선언 오류 관측 검사(`test_zz_declared_responses.py`)를 건너뛴다. 실행 뒤 `auth.users`·`admin_users` 0행, 테스트 역할 0개, 임시 DB(`ddooby_t0*_upgrade_*`) 0개, `app`에는 seed(지역 1·카테고리 8)만.

### 배포 점검 목록 — 운영 Auth (T05 리뷰 S2-2·S3-5·S3-7)

로컬 `supabase/config.jsonc`는 운영 프로젝트에 자동 적용되지 않는다. 운영(공개 전) 배포 때 확인한다.

| 항목 | 기대값 | 틀리면 |
|---|---|---|
| 공개 가입 | 꺼짐(`Allow new users to sign up` off) | 누구나 계정 생성(관리자 판정에서 403이라 권한 상승은 없음) |
| 비밀번호 정책 | 최소 12자 이상 | 약한 관리자 비밀번호 |
| JWT 서명 키 | 비대칭(ES256 또는 RS256), JWKS에 `kid`·`alg` 있음 | 레거시 HS256이면 모든 관리자 요청 401(안전한 쪽 실패) |
| `SUPABASE_JWT_ISSUER` | 운영 토큰의 `iss`와 정확히 같음(`https://<project>.supabase.co/auth/v1`) | 모든 관리자 요청 401 |
| `SUPABASE_JWT_AUDIENCE` | `authenticated` | 모든 관리자 요청 401 |
| access token 수명 | 900초(T05-F) | 로그아웃 뒤에도 이 시간까지 토큰 유효(즉시 차단은 `admin_users.active = false`) |
| 로그인 시도 제한 | `INTERNAL_API_KEY`가 웹·API 서버에 같은 값(32자 이상, 로컬과 다른 값) | 503으로 관리자 로그인 불가(안전한 쪽 실패) |
| `CLIENT_IP_HEADER` | 배포 플랫폼이 **덮어쓰는** 헤더 하나(웹 서버) | 비우면 모두 한 위치로 세어 20번 실패로 전체 로그인이 막힘. 사용자가 보낸 값이 통과하는 헤더면 한도 우회. 비우면 가격 체크·장바구니 한도(계약 5.23)도 모두가 나눠 씀 |
| `API_DOCS_ENABLED` | 운영 API에 **없음** | `/docs`·`/openapi.json`이 공개됨 |
| Supabase 로그인·MFA 한도 | 대시보드 값 확인. MFA 등록·확인은 공식 문서상 IP당 분당 15회(버스트 30, 변경 불가). 웹 서버가 부르므로 서버 IP 하나로 센다. 로컬에는 IP 제한이 걸리지 않아 실측하지 못했다 | 한 사람이 웹 서버의 한도를 소진. 비밀번호가 유출되면 공개 키로 Auth를 직접 불러 숫자를 추측할 수 있음 |
| `ADMIN_SETUP_DATABASE_URL` | 운영 API 서버 환경변수에 **없음** | API 프로세스가 소유자 연결 정보를 가짐 |
| 2단계 인증 | TOTP 등록·확인 켜짐. 새 로그인 토큰의 `aal`이 `aal1`, 숫자 확인 뒤 `aal2` | 꺼져 있으면 관리자 전원 403 `MFA_REQUIRED`(안전한 쪽 실패) |
| `pnpm admin:reset-mfa` | 운영 소유자 연결로 `auth.sessions`·`auth.mfa_factors` 삭제 권한 확인(로컬만 확인함) | 인증 앱을 잃었을 때 초기화 실패 |

### 계약·CI (T10, 2026-12-13)

**계약 패키지** `packages/api-client`(`@ddooby-mart/api-client`): FastAPI가 만든 OpenAPI 스냅숏(`openapi.json`)과 거기서 생성한 TypeScript 타입(`src/schema.ts`, openapi-typescript 7.13.0 고정). 둘 다 **생성물이지만 커밋한다** — API 변경이 계약을 어떻게 바꾸는지 PR diff에서 보이게 하려는 것이다. 웹 코드가 생성 타입을 쓰는 일은 공개 API(T23)부터다.

| 명령 | 하는 일 | 언제 |
|---|---|---|
| `pnpm api:openapi` | `create_app().openapi()`를 키 정렬·2칸 들여쓰기 JSON으로 `packages/api-client/openapi.json`에 쓴다. 환경변수·`.env`를 열지도 않아(`Settings.model_construct()`, 기본값만) 비밀값·호스트 주소가 들어가지 않고 어디서 돌려도 같다. UTF-8·LF 바이트로 쓴다 | 직접 부를 일은 드물다(아래 api:generate가 부른다) |
| `pnpm api:generate` | api:openapi + `src/schema.ts` 생성 | **API의 경로·요청·응답 모델을 바꿨으면 같은 커밋에서** |
| `pnpm contract:check` | api:generate 뒤 `packages/api-client`의 작업 트리나 스테이징이 **커밋(HEAD)**과 다르면(수정·새 파일·스테이징만 한 것) 실패하고 고치는 법을 출력 | API 변경을 커밋한 뒤·push 전, CI `contract` |
| `pnpm check` | 루트 lint·typecheck·test·build(JS workspace) + e2e:typecheck + api:lint + api:typecheck + contract:check | push 전에 CI의 정적 검사를 한 번에. DB 테스트는 포함하지 않는다 |

**커밋 전에는 contract:check가 실패하는 게 정상이다** — HEAD와 비교하기 때문이다. 생성 결과를 커밋한 뒤 다시 확인한다.

contract:check가 실패하면: 작업 트리에는 이미 새로 만든 계약이 들어 있다. `git diff HEAD -- packages/api-client`로 바뀐 내용이 의도한 것인지, 공개한 `code`·필드 의미를 깨지 않는지([API 계약](api/contract.md)) 보고 API 변경과 같은 커밋에 넣는다. `apps/api` 테스트 `tests/test_export_openapi.py`도 스냅숏이 API와 다르면 실패한다(TS 타입은 contract:check만 본다).

**API 동작에 영향을 주는 모든 PR**에서 리뷰어가 breaking 여부(경로·메서드 삭제, 응답 필드 삭제·타입 변경, 요청 필수 필드 추가, 열거값 삭제, 공개 오류 `code` 의미 변경)를 판정한다. `openapi.json` diff는 증거로 쓰되, 오류 `code` 의미 변경처럼 스냅숏에 안 보이는 변경도 있으므로 diff가 없다고 판정을 건너뛰지 않는다. 허용 조건은 [API 계약 7.1절](api/contract.md).

**CI** (`.github/workflows/ci.yml`, GitHub Actions). main 대상 PR마다·main push·수동 실행(workflow_dispatch). PR은 PR 번호별 그룹(`ci-pr-<번호>`)이라 같은 PR에 새 커밋이 오면 이전 실행을 취소하고, main push·수동 실행은 실행마다 다른 그룹이라 서로 취소·대체하지 않는다(중간 main 커밋도 검사된다). 권한은 `contents: read`뿐, secrets 없음, 외부 action은 커밋 SHA 고정, 실제 AI·공공 API 호출 없음. 잡 이름은 브랜치 보호 필수 검사 이름으로 쓸 예정이라 바꾸지 않는다(브랜치 보호는 CI가 안정된 뒤 사용자 승인을 받아 켠다).

| 잡 | 하는 일 | 실패하면 로컬에서 |
|---|---|---|
| `web` | `pnpm install --frozen-lockfile` → 루트 lint·typecheck·test·build | `pnpm lint` 등 같은 명령. lockfile 오류면 `pnpm install` 후 `pnpm-lock.yaml` 커밋 |
| `api-static` | `uv sync --locked` → ruff check·ruff format --check·pyright | `pnpm api:lint`·`pnpm api:format`·`pnpm api:typecheck` |
| `contract` | `pnpm contract:check` | `pnpm api:generate` 후 diff 검토·커밋 |
| `e2e` | `pnpm e2e:typecheck` → Chromium 설치 → `pnpm test:e2e`(아래 "브라우저 자동 테스트") | 같은 명령 |
| `api-db` | 로컬 Supabase를 띄워(realtime·imgproxy·mailpit·postgres-meta·studio·edge-runtime·logflare·vector·supavisor 제외, migration·seed 자동 적용) DB·Auth 포함 pytest 전체. 키는 `supabase status -o env`에서 읽어 `::add-mask::` 뒤 TEST_* 변수로 넘기고, 시작 출력(키가 찍힌다)은 로그에 남기지 않는다. `CI_FORBID_SKIPS=1`이라 **건너뛴 테스트가 1건이라도 있으면 실패** | 아래 "DB 테스트"처럼 TEST_* 변수 4개를 주고 `CI_FORBID_SKIPS=1 pnpm api:test` |

- 속도 테스트의 시간 상한은 `CI=true`(GitHub Actions 기본값)일 때만 강제한다(`tests/db/helpers.py`의 `check_speed`). 로컬은 시간을 출력만 하고 쿼리 수와 결과를 본다(2026-12-26 점검 S3-6). 로컬에서도 강제하려면 `CI=true`를 준다
- `CI_FORBID_SKIPS=1`은 `apps/api/tests/conftest.py` 훅이 본다. 건너뛴 테스트(수집 단계 skip 포함, xfail 제외)가 있으면 종료 코드를 실패로 바꾸고 이유를 출력한다. 변수가 없으면(로컬 기본) 지금처럼 건너뛰고 통과한다
- CI의 Supabase는 실행마다 새로 뜨는 일회용이라 공유 DB 규칙(seed와 공유 DB 규칙 절)과 무관하다

### 브라우저 자동 테스트 (T31-A, 2026-12-26 macOS arm64 · 2027-01-02 Windows 11 확인)

```bash
pnpm exec playwright install --only-shell chromium   # 처음 한 번. --headed·--debug를 쓰려면 --only-shell을 뺀다
pnpm test:e2e                                        # 전체
pnpm test:e2e admin-price --headed                   # 뒤의 인자는 Playwright에 넘긴다(파일 이름, -g 제목 등)
```

`tests/e2e/run.ts`가 실행마다 새 Supabase(프로젝트 `ddooby-mart-e2e-<8자리>`)·API·운영 빌드 웹을 띄우고, 끝나거나 Ctrl+C를 누르면 자기가 띄운 것만 지운다. Docker가 켜져 있어야 한다.

- **공유 DB에 붙지 않는다**: 포트는 20000~29999에서 비어 있는 묶음을 고르고, 주소가 `127.0.0.1`의 이 범위가 아니거나 프로젝트 이름이 다르면 시작하지 않는다. 셸의 `DATABASE_URL`·`SUPABASE_*`와 `apps/api/.env`는 읽지 않는다. `apps/web/.env.local`의 값은 실행기가 정한 값으로 덮는다
- **`apps/web/.next`를 새로 빌드한다.** 같은 폴더에서 `web:start`를 켜 두었으면 먼저 끈다. E2E 뒤에 `web:start`를 쓰려면 `pnpm web:build`부터 한다(이미 지운 격리 Supabase 주소로 빌드되어 있다). 같은 폴더에서 E2E를 둘 이상 동시에 돌리지 않는다
- **실패 자료**: 오류, 실패한 순간의 화면(글자), API·웹 로그를 비밀값을 가려 출력한다. 캡처·영상·trace에는 비밀번호·인증 앱 키·세션이 그대로 담겨 만들지 않는다(`--trace`·`--output`·`--reporter`는 거부). 비밀값을 새로 만들면 화면에 넣거나 읽기 전에 `hide()`로 등록한다
- 강제 종료(kill -9)로 남았으면 `docker ps --filter name=ddooby-mart-e2e-`에서 이름을 보고 `pnpm exec supabase stop --project-id <이름> --no-backup`

**테스트 더하기**: `tests/e2e/<이름>.spec.ts`에서 `support/fixtures.ts`의 `test`를 쓴다.

```ts
import { expect, test } from "./support/fixtures.ts";

test("수집을 올린다", async ({ adminPage, shop }) => {
  await adminPage.goto("/admin/collections/new"); // 2단계 로그인까지 마친 관리자
  // shop.region · shop.store · shop.product: 연결된 지역·마트·상품(가격 없음)
  // market: 지역 2곳의 마트 4곳과 상품 2개(일반가만). 로그인하지 않은 소비자는 기본 `page`로 본다
  // deals: 마트 3곳에 행사가·회원가·1+1·지난 가격·끝난 행사가 섞인 지역
});
```

- `adminPage`·`shop`·`market`·`deals`는 한 번 만들어 여러 테스트가 함께 쓴다(테스트가 실패하면 새로 만든다). 함께 쓰는 자료를 비활성화하거나 `adminPage`에서 로그아웃하지 않는다. 바꿔야 하면 `registerShop`·`createAdmin`으로 자기 것을 만든다
- 로그인 실패는 비밀번호·숫자마다 **전체 20번**(15분)이 한도다(IP가 하나로 세어진다). 지금 비밀번호 7번, 숫자 5번을 쓴다
- 인증 앱 숫자는 `freshCode()`로 만든다. 이미 낸 숫자를 다시 내지 않으며, 같은 관리자가 30초 안에 세 번째 로그인(인증 앱 등록 포함)을 하면 최대 32초 기다린다
- 관리자 테스트에서 소비자 화면을 볼 때는 `support/consumer.ts`의 `asConsumer`·`expectNoConsumerPrice`를 쓴다
- 소비자 화면 테스트는 `consumer.spec.ts`에 있다(검색, 가격 비교, 장바구니 합계, 관심 목록, 지역 변경. 장바구니는 390px). 가격표는 `support/market.ts`에 있고 여러 테스트가 읽기만 한다. 기대 금액은 화면을 보고 적지 않고 가격표에서 SPEC 6절 규칙으로 계산해 식과 함께 적는다. 가격표를 바꾸면 기대 금액도 다시 계산한다
- 할인·가격 체크·바코드·오프라인은 `consumer-deals.spec.ts`에 있다. 가격표는 `support/deals.ts`이고, 비교에 넣으면 안 되는 가격을 모두 일반가보다 싸게 두어 섞이면 화면의 줄이나 최저가 달라진다
- 7일이 지난 가격과 끝난 행사는 기다리지 않고 관리자 화면에서 관찰 시각과 기간을 지난 날짜로 넣어 만든다. 오프라인 사본이 낡는 것은 `page.clock.setSystemTime`으로 브라우저 시계만 옮겨 본다(서버 시계는 그대로라 온라인 화면에는 쓰지 않는다)
- 이 기기에 저장하는 화면(장바구니·관심 목록)은 저장이 끝나기 전에 먼저 바뀐다. 새로 고쳐 확인하기 전에 저장이 끝난 표시("저장했어요" 안내, 다른 탭의 변화)를 기다린다
- 사진은 테스트가 그린 합성 이미지만 쓴다(`admin-intake.spec.ts`의 `drawReceipt`). 실제 전단지·영수증을 넣지 않는다. 추출은 API 요청 안에서 mock으로 끝나 따로 띄우는 worker가 없다. 가격을 공개하는 테스트는 함께 쓰는 `shop` 대신 `registerShop`으로 자기 것을 만든다
- `test.use`의 브라우저 설정은 자료를 만드는 관리자 화면에도 적용된다. JavaScript를 끄는 것처럼 그 화면을 못 쓰게 하는 설정은 테스트 안에서 `browser.newContext`로 준다
- 고정 시간 대기와 `retries`를 쓰지 않는다. 화면이 막 뜬 직후에는 스크립트가 붙기 전이라 클릭과 입력이 사라질 수 있으니 `shop.ts`의 `open()`처럼 결과가 보일 때까지 기다린다
- 선택자는 역할과 이름을 쓴다. 제품 코드에 테스트용 속성을 넣지 않는다

### 추출 평가 (T20, 2026-12-22)

가린 실제 사진으로 모델별 추출 정확도·비용·시간을 잰다(SPEC 6절 "AI 평가용 사본"). 코드는 `apps/api/app/evaluation/`, 명령은 `pnpm eval:extraction <명령>`. 평가 폴더는 `--dir`(기본 `~/ddooby-mart-eval`, 명령 앞에 둔다. pnpm 스크립트는 `apps/api`에서 돌아 상대 경로가 그 기준이 되므로 절대 경로나 `~`를 쓴다)이며 **Git 작업 폴더 안이면 거부**한다. 새로 만드는 폴더 0700·파일 0600, 이미 있는 폴더가 그룹·다른 사용자에게 열려 있으면 거부(`chmod 700` 안내). 폴더 안의 **심볼릭 링크·중첩 `.git`은 모든 명령이 시작할 때 거부**한다. 사진·정답·응답 원문은 이 폴더에만 있고 저장소에 올리지 않는다. **`ledger.jsonl`이 기준 기록**이라 PC를 바꿀 때는 장부를 포함한 폴더 전체를 옮긴다(장부 없이 사례·결과만 있으면 이력 유실로 보고 전송·채점을 거부한다). **예전 사본(백업 등)으로 되돌리면 장부도 함께 되돌아가 그 뒤 보낸 사례가 다시 전송된다** — 되돌리지 않는다. PC를 옮길 때는 최신 폴더 전체를 옮긴 뒤 이전 PC의 폴더는 쓰지 않는다.

| 명령 | 하는 일 |
|---|---|
| `export --collection-id <uuid> --case-id r01 --rights own_receipt\|store_permission` | 로컬 화면에서 업로드·가리기·mock 추출을 마친 **검수 대기(`PENDING_REVIEW`)·이미지 1장** 수집의 AI 전송 사본(`load_ai_inputs` 결과 그대로)과 사례 정보(유형·권리·sha256), 빈 정답 틀을 만들고 장부에 `export` 줄을 남긴다. 권리는 영수증 `own_receipt`, 전단지·가격표 `store_permission`만. `apps/api/.env`의 DB·Storage 설정을 쓴다. 기존 사례·**이미 내보낸 사진(다른 이름 포함)**은 거부한다 |
| `check [--case-id …]` | 장부의 내보내기 기록(유형·권리·sha256)과 사례 파일·정답 형식·완성 여부를 본다. 오류는 알려진 필드명·순번·종류만 출력(모르는 키는 `<알 수 없는 키>`) |
| `run --model <모델> [--case-id …] [--real]` | `--real`이 없으면 **외부 호출 0회**(보낼 사례·예상 최대 비용·단계 한도만). 있으면 `OPENAI_API_KEY`(`.env`)로 기존 `OpenAIExtractor`를 사례당 1회 부른다. `--real`은 **기본 폴더에서만**(`--dir`과 함께 쓰면 거부), **`AI_PROVIDER=openai`이면 거부**(앱 실호출과 겹치지 않게), 옵션 축약(`--r` 등) 불가. 장부·결과가 어긋나거나 고른 사례가 하나라도 검사에 실패하면 아무것도 보내지 않는다. 재시도·대체 모델 없음. 같은 사진(sha256)·모델은 한 번만 |
| `score` | 저장된 응답을 채점해 `scores/summary.md`(숫자·사례 ID만)와 `scores/details.json`(원문 포함)을 쓴다. 외부 호출 없음, 같은 입력이면 같은 바이트 |

**정답 `cases/<사례>/truth.json`**: `document`(`store_name`·`observed_at`·`promotion_start`·`promotion_end`)와 `items[]`(`product_name`·`brand`·`quantity`·`quantity_unit`·`pack_count`·`barcode`·`price_type`·`sale_price`·`regular_price`·`buy_count`·`free_count`·`bundle_quantity`·`condition_description`). 품목의 `product_name`·`price_type`·`sale_price`는 **키 필수**(값 null 허용), 나머지 품목 필드와 문서 필드(`document` 자체 포함)는 **키를 생략하면 null**이다. 모르는 키(오타)는 거부한다. 타입·표기는 [API 계약 5.7.3](api/contract.md)의 추출 출력과 같다(금액은 원 단위 정수, 문자열 숫자 금지). **null = 사진에 없음 또는 읽을 수 없음**. 다 채우면 `"status": "draft"`를 `"complete"`로 바꾼다 — 그 전에는 check·run·score가 받지 않고, `complete`인데 품목이 비어도 거부한다. 모델 출력을 정답에 옮겨 적지 않는다.

최소 예시(가상의 값):

```json
{
  "status": "complete",
  "items": [
    { "product_name": "가상 우유 1L", "price_type": "REGULAR", "sale_price": 2500 }
  ]
}
```

전체 필드 예시(가상의 값, 보이지 않는 값은 null 또는 생략):

```json
{
  "status": "complete",
  "document": {
    "store_name": "가상마트 예시점",
    "observed_at": "2026-12-22T18:30",
    "promotion_start": "2026-12-20",
    "promotion_end": "2026-12-26"
  },
  "items": [
    {
      "product_name": "가상 라면 5입",
      "brand": "가상식품",
      "quantity": 120,
      "quantity_unit": "g",
      "pack_count": 5,
      "barcode": "0000000000000",
      "price_type": "MULTIBUY",
      "sale_price": 4000,
      "regular_price": 4800,
      "buy_count": 1,
      "free_count": 1,
      "bundle_quantity": null,
      "condition_description": null
    }
  ]
}
```

**단계 한도**: 유형별·모델별 최대 1장(`ledger.STAGE_LIMIT_PER_TYPE`, 해제되지 않은 호출 누적) — 지금은 유형마다 1장씩 3장 단계다. 넘치는 사례가 하나라도 있으면 `--real`은 아무것도 보내지 않는다. 5장으로 올리는 것은 사용자가 3장 결과를 본 뒤 별도 커밋으로 한다.

**장부·비용**: 상한은 코드 상수 $1.5, **모든 실행·모델 누적**(`ledger.CAP_MICRO`). 호출마다
1. 장부에 예약(최대 예상액, 계약 5.8.4)을 쓰고 같은 call_id로 `outcome: "unknown"` 결과 파일을 쓴다. 두 쓰기가 디스크에 끝나야(끝까지 쓰기·fsync) 보낸다
2. 사용량이 오면 그 비용으로 정산, 없으면 최대액으로 정산(이때 정산액은 예약액과 같아야 한다). 결과를 모르면 예약을 열어 두고 최대액으로 센다. 연결을 맺지 못한 실패만 해제(다시 보낼 수 있다)
3. 결과 파일을 확정 결과로 바꾼다

시작할 때 해제되지 않은 호출과 결과 파일이 call_id·사례·모델·이미지·금액까지 1:1인지 대조하고, 어긋나면(줄 유실·결과 유실·복사·정산액 변조) 전송과 채점을 모두 거부하고 사례를 알려 준다 — 원인을 확인하고 사람이 고친다. 동시 실행은 폴더 잠금으로 막는다. 막는 것은 실수·중단·파일 유실이며, 장부와 사례를 함께 고의로 위조하는 경우는 막지 않는다(본인 PC 1인 도구).

**예약액은 추정치다**(입력 토큰 추정 + 최대 출력). 실제 사용량이 예약을 넘으면 비용을 자르지 않고 그대로 기록하고, 그 실행의 남은 전송을 멈추며 다음 `--real`도 막는다. 3장 단계의 최대 예상 합계는 약 $0.29(gpt-6-luna 3장 × $0.0088 + gpt-6.1-terra 3장 × $0.088)라 $1.5까지 여유가 크다. 15장 단계 전에 3장 실측으로 추정치를 다시 정한다.

**채점 규칙**(`app/evaluation/scoring.py` 문서와 같다):
- 품목 짝짓기 1:1 — 상품명을 NFKC·대소문자 무시 뒤 글자·숫자만 남겨 `difflib.SequenceMatcher` 비율로 비교, 0.6 이상만 후보. (유사도 → 바코드 일치 → 규격(수량·단위·입수) 일치 수 → 판매가 일치 → 정답 순번 → 추출 순번)으로 탐욕 선택. 식별 근거를 가격보다 먼저 보므로 이름·규격이 맞고 가격이 틀리면 가격 오류로 잡히고, 입력 순서를 바꿔도 같은 결과다. 순번 말고 구분 근거가 없는 짝은 "모호한 짝"으로 따로 센다. 상품명이 없는 품목은 짝을 지을 수 없어 정답·추출별로 따로 센다
- 필드 판정(짝지은 품목·문서): 맞음 / 틀린 값 / 놓침(정답 값 → null) / 지어냄(정답 null → 값). 틀린 값 중 `uncertain_fields`에 없던 것은 "불확실 미표시"로 따로 센다. 둘 다 null은 따로 세고 분모에서 뺀다. 분모 0은 "해당 없음". 글자는 NFKC·공백 정리·대소문자 무시로 비교
- precision = 짝/추출 품목, recall = 짝/정답 품목, 수정 필요 = (필드 오류가 있는 짝 + 짝 없는 추출)/추출 품목
- 호출 결과는 장부 기준으로 성공 / 확정 실패 / 결과 불명 / 정산 후 결과 유실 / 미실행으로 나눈다. 확정 실패(장애·구조 오류·`items: []`의 `no_items` — 서비스와 같다)는 그 정답 품목을 놓친 것(recall 분모 포함), 문서 필드는 추출 null로 본다. 불명·유실은 점수에 넣지 않고 건수와 장부 비용을 따로 보인다
- 비용은 장부가 기준: 모델별 `장부 비용 = 채점 + 불명·유실 + 제외 사례`. 정답이 실행 뒤 바뀐 사례, 모델마다 실행 때 정답 버전이 달랐던 사례를 따로 표시한다(채점은 늘 현재 정답)
- 모델별 전체·유형별로 분자/분모를 함께 보여 준다(표본이 작다)

### 잘못된 서비스 워커 되돌리기 (T29-F, 2026-12-26 운영 빌드에서 확인)

고친 `/sw.js`를 배포해도 옛 워커는 열린 탭이 모두 닫힐 때까지 남는다(`skipWaiting`을 쓰지 않는다). 화면 이동은 네트워크가 먼저라 보통은 기다리면 된다. 화면이 열리지 않거나 옛 파일이 계속 쓰이면 비상용 워커(`apps/web/src/sw/off.js`)를 배포해 없앤다.

1. `apps/web/src/app/sw.js/route.ts`에서 읽는 파일을 `src/sw/sw.js` → `src/sw/off.js`로 바꿔 배포한다. 주소는 `/sw.js` 그대로여야 한다. 파일을 지워 404로 만드는 방법은 확인하지 않았으니 쓰지 않는다
2. `curl -s <웹 주소>/sw.js`가 "비상용"으로 시작하는지 본다
3. 사용자가 사이트를 한 번 열면 옛 워커가 바로 물러나고 `ddooby-static-*` 캐시가 지워진다. 이미 열려 있던 탭도 네트워크를 쓴다. 화면을 다시 불러오면 비상용 워커의 등록이 남을 수 있지만, 요청을 맡지 않으므로 그대로 둬도 된다. 저장한 가격(IndexedDB)은 남는다. 그동안 오프라인 화면은 뜨지 않는다
4. 원인을 고친 뒤 `route.ts`를 되돌려 배포한다. 다음 방문에 새 워커가 설치된다. 비상용 워커의 등록이 남아 있으면 열린 탭이 모두 닫힌 뒤에 켜지고, 그때부터 오프라인 화면이 다시 뜬다

- 다시 열지 않은 기기에는 옛 워커가 남는다. 비상용 워커를 충분히 오래 두고, 옛 배포로 롤백할 때는 `/sw.js`도 옛 것으로 돌아가는 점에 주의한다
- 되돌리기가 끝났는지 보는 기준: `/sw.js`가 비상용이고, 개발자 도구 Application → Cache Storage에 `ddooby-static-*`이 없다. Service workers에 등록이 보이는 것은 실패가 아니다

## 4. 포트

| 용도 | 포트 | 2026-12-10 충돌 |
|---|---|---|
| 통합 web / api | 3000 / 8000 | 없음 |
| claude-1 web / api | 3001 / 8001 | 없음 |
| claude-2 web / api | 3002 / 8002 | 없음 |
| codex-review(QA) web / api | 3003 / 8003 | 없음 |
| claude-review web / api | 3004 / 8004 | 없음 (2026-12-11 Windows 확인, macOS 미확인) |
| codex-main(PM 대행) web / api | 3005 / 8005 | 없음 (2026-12-21 Windows 확인, macOS 미확인) |
| Supabase API · DB · Studio · Mailpit · Analytics | 54321 · 54322 · 54323 · 54324 · 54327 | 없음 |

## 5. 격리 원칙

- 로컬 DB는 Docker 안 Supabase다. 운영 DB에는 `db:reset`·테스트를 하지 않는다 (`db:reset`은 `--local` 고정).
- 운영·Preview 키는 Git에 넣지 않는다 (`.gitignore`, `.env.example`만 추적). 저장 위치: web은 Vercel 환경변수, api는 Render 환경변수 (배포 시 확정).
- 로컬 앱 키는 앱별 파일에만 둔다: `apps/web/.env.local`, `apps/api/.env`. **셸에 export하거나 루트·`supabase/`의 `.env`에 두지 않는다** — Supabase CLI가 그 값을 읽는다.
- web(T05): `NEXT_PUBLIC_SUPABASE_URL`(공개 값, `next build` 때 번들에 들어가므로 바꾸면 다시 빌드)과 서버 전용 `SUPABASE_PUBLISHABLE_KEY`(`db:status`의 `PUBLISHABLE_KEY`. T05-F에서 `NEXT_PUBLIC_`을 뗐고 옛 이름은 읽지 않으므로 각자 `.env.local`의 이름을 바꾼다)·`INTERNAL_API_KEY`·`CLIENT_IP_HEADER`·`API_BASE_URL`(같은 출처 프록시 `/api/v1/*`와 관리자 확인이 부르는 FastAPI 주소, 탭별 API 포트로 맞춘다). secret key는 web에 두지 않는다.
- 로컬 Studio의 AI 기능(`studio.openai_api_key`)은 쓰지 않는다. 앱의 `OPENAI_API_KEY`가 Studio 컨테이너로 넘어가 청구될 수 있어서 설정에서 뺐다 (T01 리뷰 S2).
- **결정(2026-12-10, 사용자)**: 로컬 Supabase **하나를 worktree들이 공유**한다 (고정 포트, 한 번에 하나만 실행).
  DB 작업이 겹치기 시작하는 T04에서 다시 판단한다. 대안: Supabase CLI 3.6의 실험 기능(worktree마다 별도 스택).
  공유하는 동안 `pnpm db:reset`은 다른 worktree의 로컬 데이터도 지우므로, 실행 전 claude-main에 알린다.
- **결정(2026-12-11, 사용자)**: T04 동안에도 공유 로컬 DB를 유지한다. DB를 만지는 탭이 claude-2 하나라 `db:reset`을 반복해도 된다. worktree별 DB 분리는 T06~T08에서 DB 탭이 늘 때 다시 판단한다
  (후보: 같은 클러스터의 테스트 전용 데이터베이스. 단 `admin_users → auth.users` FK 때문에 auth 스키마가 없는 DB에는 그대로 적용되지 않는다).

## 6. 미확인

- 앱이 생긴 뒤의 lint/typecheck/test/build 실제 검사: apps/web은 T02에서 확인, apps/api는 T03
- 원격(Preview/Production) Supabase · Vercel · Render 연결
- 운영 Supabase의 JWT 서명 키(비대칭 키 전환 여부), `SUPABASE_JWT_ISSUER` 값, 공개 가입 끔·비밀번호 정책 적용(T05는 로컬 `config.jsonc`만 바꿨다)
- 관리자 조회는 요청마다 DB 연결을 새로 연다(연결 풀 없음). 부하에서의 비용 미측정
- 운영(cloud) Supabase의 기본 권한·`postgres` 속성이 로컬과 같은지, 운영 API 로그인 역할 생성·비밀번호 보관 절차(T04 미확인, [schema 8절](db/schema.md))

## 7. 공부 노트

실행 환경과 명령은 이 문서에서 관리한다. 기능별 시행착오·기술 선택·검증 사례와 실습은 [개발 회고 목록](learning/README.md)에서 찾는다.
