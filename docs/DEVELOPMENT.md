# 개발 환경과 실행 명령 (T01)

> 상태: 2026-12-10 T01에서 macOS(arm64)로 실제 실행해 확인. Windows는 미확인.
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

## 2. 처음 받았을 때

```bash
corepack enable pnpm
pnpm install
pnpm db:start          # Docker 실행 중이어야 함. 처음엔 이미지 내려받기로 수 분
```

`pnpm db:start` 출력의 키를 [.env.example](../.env.example)에 맞춰 `apps/web/.env.local`, `apps/api/.env`로 복사한다.

## 3. 루트 명령 — 확인 결과

| 명령 | 하는 일 | 2026-12-10 결과 |
|---|---|---|
| `pnpm install` | 의존성 설치(Supabase CLI 포함) | 종료 0 |
| `pnpm db:start` | 로컬 Supabase 실행 | 종료 0 |
| `pnpm db:status` | 로컬 주소·키 확인 | 종료 0 |
| `pnpm db:reset` | **로컬 DB만** 초기화 후 migration·seed 재적용 (`--local` 고정) | 종료 0 (migration 0개) |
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
| `pnpm api:test` (`pytest`) | API 테스트 | 종료 0, 159 통과 · 1 건너뜀(아래) |
| `pnpm api:check` | lint → typecheck → test | 종료 0 |
| `pnpm api:dev` | 개발 서버 `:8000`. 탭별 포트는 `pnpm api:dev --port 8002` | `/health/live` 200 확인 |

- 실제 DB 성공 경로 테스트는 `TEST_DATABASE_URL`이 없을 때만 건너뛴다. 값이 있으면 반드시 실행하고, DB에 닿지 못하면 **실패**한다. 로컬 Supabase 실행 중:
  `TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:54322/postgres uv run pytest` → 160 통과 (2026-12-10)
- `/health/ready`가 DB를 보려면 `apps/api/.env`에 `DATABASE_URL`을 둔다. 없으면 503 `not_configured`.
- 루트 `pnpm lint`/`test`(pnpm -r)는 아직 apps/api를 포함하지 않는다. 합칠지는 T10(CI)에서 정한다.

### 아직 없는 명령 (담당 태스크에서 추가)

| 명령 | 태스크 |
|---|---|
| `pnpm api:generate` (OpenAPI → TS 타입) | T10 |
| `pnpm test:e2e` (Playwright) | T10 이후 |

## 4. 포트

| 용도 | 포트 | 2026-12-10 충돌 |
|---|---|---|
| 통합 web / api | 3000 / 8000 | 없음 |
| claude-1 web / api | 3001 / 8001 | 없음 |
| claude-2 web / api | 3002 / 8002 | 없음 |
| codex-main(QA) web / api | 3003 / 8003 | 없음 |
| claude-review web / api | 3004 / 8004 | 없음 (2026-12-11 Windows 확인, macOS 미확인) |
| Supabase API · DB · Studio · Mailpit · Analytics | 54321 · 54322 · 54323 · 54324 · 54327 | 없음 |

## 5. 격리 원칙

- 로컬 DB는 Docker 안 Supabase다. 운영 DB에는 `db:reset`·테스트를 하지 않는다 (`db:reset`은 `--local` 고정).
- 운영·Preview 키는 Git에 넣지 않는다 (`.gitignore`, `.env.example`만 추적). 저장 위치: web은 Vercel 환경변수, api는 Render 환경변수 (배포 시 확정).
- 로컬 앱 키는 앱별 파일에만 둔다: `apps/web/.env.local`, `apps/api/.env`. **셸에 export하거나 루트·`supabase/`의 `.env`에 두지 않는다** — Supabase CLI가 그 값을 읽는다.
- 로컬 Studio의 AI 기능(`studio.openai_api_key`)은 쓰지 않는다. 앱의 `OPENAI_API_KEY`가 Studio 컨테이너로 넘어가 청구될 수 있어서 설정에서 뺐다 (T01 리뷰 S2).
- **결정(2026-12-10, 사용자)**: 로컬 Supabase **하나를 worktree들이 공유**한다 (고정 포트, 한 번에 하나만 실행).
  DB 작업이 겹치기 시작하는 T04에서 다시 판단한다. 대안: Supabase CLI 3.6의 실험 기능(worktree마다 별도 스택).
  공유하는 동안 `pnpm db:reset`은 다른 worktree의 로컬 데이터도 지우므로, 실행 전 claude-main에 알린다.

## 6. 미확인

- Windows에서의 설치·실행 (Docker Desktop, corepack, uv)
- 앱이 생긴 뒤의 lint/typecheck/test/build 실제 검사: apps/web은 T02에서 확인, apps/api는 T03
- 원격(Preview/Production) Supabase · Vercel · Render 연결
