지적 있음

# T05 독립 리뷰 · PR #11(API) · PR #12(웹) — 인증/보안 (claude-review 대행)

- 대상: PR #11 `feat/T05-api-admin-auth` `8262157`, PR #12 `feat/T05-web-admin-login` `316e9ef`. 둘 다 main `8668a9a` 기준
- 방식: 대행(WORKFLOW 8.8 "보안 필터 대비" — 인증·권한 리뷰는 처음부터 claude-review)
- 작성: claude-review · 2026-12-11

## 판정

**반영 보류 아님.** S0·S1은 없다. S2 2건, S3 7건이다.

- 토큰 검증이 견고하다. 비대칭 알고리즘만 받고, 헤더 `alg`와 JWKS 키 `alg`가 일치해야 하며, 필수 claim(`exp`·`iat`·`sub`·`iss`·`aud`)을 요구한다. 레거시 HS256 API 키, 새 형식 API 키, `none`, 공개 키를 HMAC 비밀로 쓰는 알고리즘 혼동이 모두 401로 끝난다. 401(토큰 잘못)과 503(키·DB 사용 불가)의 경계도 맞다
- 관리자 판정을 요청마다 `app.admin_users`에서 읽어(`app_api`, 읽기 전용 연결) 비활성화가 즉시 반영된다
- 웹은 브라우저용 Supabase 클라이언트 없이 httpOnly 쿠키와 서버 액션만 쓴다. 쿠키 세션을 검증 없이 믿어 권한을 판단하는 곳은 없다(모든 판단은 API `/admin/me`). `next` 검증과 프록시 경로 검증도 촘촘하다
- S2 2건은 지금 당장 뚫린 곳이 아니다. 하나는 이후 태스크에서 관리자 경로가 늘 때 인증이 빠질 수 있는 **구조**이고, 다른 하나는 공개 배포 전에 필요한 **로그인 시도 제한**이다

## 검증한 것

| 항목 | 결과 |
|---|---|
| API 전체 테스트(실제 로컬 Auth·DB 포함): `TEST_DATABASE_URL`·`TEST_SUPABASE_URL`·`TEST_SUPABASE_PUBLISHABLE_KEY`·`TEST_SUPABASE_SECRET_KEY` 설정, claude-2 worktree(캐시·바이트코드 쓰기 끔) | **704 통과** |
| 실행 뒤 흔적 | `auth.users` 0행, `app.admin_users` 0행, 테스트 역할 0개. worktree 깨끗 |
| 웹 단위 테스트 `vitest run`(claude-1 worktree) | 140 통과. worktree 깨끗 |
| 로컬 JWKS | 키 1개, `ES256`·`EC`, `kid` 있음 → 실제 토큰이 허용 알고리즘 경로로 검증됨 |
| 웹 비밀값 | `apps/web/src`에 secret·service_role 참조 없음. 기존 빌드 산출물 `.next/static`에서 로컬 `SECRET_KEY`·`SERVICE_ROLE_KEY` 값, `sb_secret_`, `API_BASE_URL`, `127.0.0.1:8002`, `54322` 모두 0건(빌드 시점 커밋은 미확인) |
| 키 값 취급 | `db:status` 키는 테스트 프로세스 환경변수로만 넘겼고 출력·파일에 남기지 않았다 |
| 미실행 | 웹·API 서버 실제 기동과 브라우저 통합(claude-1 결과 인용), 로그인 속도 제한 실측(공유 Auth를 5분간 막을 수 있어 하지 않음) |

## 지적 사항

### S2-1 · PR #11 · 관리자 인증이 엔드포인트마다 따로 붙어 있어, 새 관리자 라우트에서 빠져도 막을 장치가 없다

- 위치: `apps/api/app/modules/admin/router.py:22`(`APIRouter(prefix="/admin", …)`에 `dependencies` 없음), `:30`~31(`Depends(require_admin)`가 `get_me` 인자에만 있음), `apps/api/app/api/v1/router.py:10`
- 재현 조건: T06 이후 `app/modules/<모듈>/router.py`에 관리자 쓰기 엔드포인트를 만들면서 `admin: Annotated[AdminUser, Depends(require_admin)]` 인자를 빠뜨리면, 그 경로는 토큰 없이 실행된다. 이를 잡는 테스트가 없다(`test_admin_me.py`는 `/admin/me`만 본다)
- 영향: T06~T19의 모든 관리자 쓰기(가격 입력·정정·철회·공개)가 이 한 줄에 의존한다. 빠지면 BR-011(비회원 변경 금지)·F-07이 곧바로 깨진다. 지금은 경로가 하나뿐이라 실제 노출은 없다
- 제안(둘 다 권장):
  1. 관리자 라우터 묶음에 라우터 단위 의존성을 건다. 예: `admin_api = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])`를 만들고 T06 이후 관리자 라우터는 모두 여기에 `include_router` 한다. 엔드포인트가 관리자 정보가 필요하면 지금처럼 인자로도 받는다(FastAPI가 같은 요청 안에서 의존성 결과를 재사용한다)
  2. 회귀 테스트: `app.routes`에서 경로가 `/api/v1/admin`으로 시작하는 모든 라우트·메서드에 대해 토큰 없이 요청하면 401 `UNAUTHORIZED`인지 확인한다. 새 라우트가 생기면 자동으로 검사 대상이 된다

### S2-2 · PR #12 · 로그인 시도 제한이 사실상 웹 서버 IP 하나에 걸려, 무차별 대입 억제가 약하고 누구나 관리자 로그인을 막을 수 있다 (추정, 실측 안 함)

- 위치: `apps/web/src/app/admin/actions.ts:23`~46(서버 액션에서 `signInWithPassword` 호출), `supabase/config.jsonc` `auth.rate_limit.sign_in_sign_ups = 30`(5분당 IP별)
- 근거: 로그인은 브라우저가 아니라 Next.js 서버가 Supabase Auth를 부른다. Supabase의 IP별 제한은 요청을 보낸 쪽, 즉 **웹 서버 IP**를 기준으로 센다. 로컬 Auth 컨테이너에 클라이언트 IP 헤더를 지정하는 설정도 없다. 서버 액션은 원래 클라이언트 IP를 Auth로 넘기지 않는다
- 영향(코드 경로에서 추정. 공유 Auth를 막을 수 있어 실측하지 않았다):
  - 공격자 한 명이 5분에 30번만 실패해도 그 웹 서버를 거치는 **모든 관리자 로그인이 429**가 된다(가용성)
  - 반대로 공격자 IP별 제한은 없다. 웹 서버 인스턴스가 여러 개면 한도도 늘어난다. 비밀번호 최소 12자라 당장 뚫릴 가능성은 낮지만, 2단계 인증 전까지는 이 제한이 유일한 방어다
- 제안(공개 배포 전에 하나 이상): (a) 서버 액션에서 클라이언트 IP(배포 플랫폼이 보증하는 헤더)와 이메일 기준으로 실패 횟수를 세는 앱 수준 제한, (b) Supabase Auth CAPTCHA(`auth.captcha`, `signInWithPassword`의 `captchaToken`), (c) 2단계 인증 일정을 공개 전으로 확정. 지금 반영을 막을 사유는 아니다. 출시 수용 기준 점검 목록에 넣는 것을 권한다

### S3-1 · PR #12 · 공개 API 요청에도 관리자 토큰을 붙이고 세션을 갱신한다

- 위치: `apps/web/src/app/api/v1/[...path]/route.ts:63`(경로와 관계없이 `getSessionAccessToken()`), `apps/web/src/lib/api-proxy.ts:52`~62, `apps/web/src/proxy.ts:47`~48(matcher `/api/v1/:path*`에서 `getSession`)
- 내용: 로그인한 관리자가 공개 화면을 쓰면 `/api/v1/products` 같은 공개 요청에도 `Authorization: Bearer`가 붙는다. 세션 갱신으로 공개 API 응답에 `Set-Cookie`가 붙을 수도 있다. 지금 공개 엔드포인트는 토큰을 무시하므로 노출은 없다
- 위험: 이후 공개 엔드포인트가 토큰 유무에 따라 다른 데이터(예: 관리자에게 미공개 항목)를 돌려주면, CDN·브라우저 캐시가 관리자 응답을 공개 응답으로 저장할 수 있다(BR-005). 최소 권한 원칙에도 어긋난다
- 제안: 토큰 주입을 `isAdminPath(pathname)`일 때로 한정하고, `proxy.ts` matcher에서 공개 `/api/v1/*`를 빼거나 관리자 경로만 세션을 갱신한다. 관리자 GET 엔드포인트는 부수 효과가 없어야 한다는 규칙도 계약 5절에 한 줄 추가(SameSite=Lax라 다른 사이트의 최상위 이동 GET에는 쿠키·토큰이 실린다)

### S3-2 · PR #12 · 본문 크기 확인 전에 본문 전체를 메모리에 읽는다

- 위치: `apps/web/src/app/api/v1/[...path]/route.ts:51`~61
- 재현 조건: `Content-Length` 없이 chunked로 큰 본문을 보내면 `declared`는 0이라 통과하고, `request.arrayBuffer()`가 전부 읽은 뒤에야 1 MiB 초과를 판단한다. Origin 검사는 브라우저 밖 요청자가 헤더를 맞추면 통과하므로 인증 전 단계에서 가능하다
- 영향: Vercel 함수는 플랫폼 본문 제한(약 4.5 MB)이 있어 운영 영향은 작다. 자체 호스팅·로컬에서는 메모리 압박이 생긴다
- 제안: `request.body` 스트림을 읽으며 누적 바이트가 `MAX_BODY_BYTES`를 넘는 즉시 413으로 끊는다

### S3-3 · PR #11 · JWKS 갱신이 계속 실패하면 오래된 키를 기한 없이 쓰고, 모르는 `kid` 요청이 키 회전 반영을 늦출 수 있다

- 위치: `apps/api/app/core/security.py:142`~163
- 내용: (a) 캐시가 만료된 뒤 갱신이 실패하면 이미 받은 키를 계속 쓴다. Auth 장애 대비라는 목적은 맞지만 상한이 없어, 키를 폐기했는데 JWKS 엔드포인트에 닿지 못하는 동안 폐기된 키 서명을 계속 받는다. (b) 모르는 `kid` 재조회가 프로세스 전체에서 30초에 한 번이라, 임의 `kid` 토큰을 계속 보내면 실제 키 회전 직후 새 `kid` 토큰이 최대 30초간 401이 된다
- 제안: (a) 마지막 성공 후 최대 사용 기간(예: 24시간)을 두고 넘으면 503. (b) 영향이 작으니 문서에 알려진 동작으로 기록만 해도 충분하다

### S3-4 · PR #11 · 관리자 생성 스크립트가 Auth 사용자 삭제 실패를 "지웠습니다"로 보고한다

- 위치: `apps/api/app/cli/create_admin.py:133`~137
- 재현 조건: `admin_users` INSERT가 실패한 뒤 `DELETE /auth/v1/admin/users/{id}` 응답이 2xx가 아니면 결과를 확인하지 않고 "만든 Auth 사용자는 지웠습니다"를 출력한다. DELETE 중 연결 오류가 나면 `AdminSetupError("Supabase Auth에 연결할 수 없습니다")`로 바뀌어, 고아 Auth 사용자가 남았다는 사실과 user_id가 사라진다
- 영향: 관리자가 아닌 확인된 Auth 계정이 남는다. 로그인해도 403이라 권한 문제는 아니지만, 같은 이메일로 다시 만들면 `email_exists`가 되고 원인을 찾기 어렵다
- 제안: DELETE 상태를 확인하고, 실패하면 "Auth 사용자 삭제 실패 — user_id=… 를 수동으로 지워야 함"을 출력하고 0이 아닌 코드로 끝낸다

### S3-5 · PR #11·#12 · 로그아웃 뒤에도 access token이 만료까지(최대 1시간) 유효하다

- 위치: `apps/web/src/app/admin/actions.ts:49`~58(`signOut({ scope: "local" })`), `supabase/config.jsonc` `auth.jwt_expiry = 3600`, `security.py`(세션 상태를 보지 않는 서명 검증)
- 내용: 로그아웃은 refresh token을 끊고 쿠키를 지우지만, 이미 발급된 access token은 서명 검증만 하는 API에서 `exp`까지 통과한다. 쿠키가 httpOnly라 탈취 경로는 좁고, 비활성화한 관리자는 DB 조회로 즉시 막히므로 비상 차단 수단은 있다
- 제안: 운영 문서에 "계정 차단은 `admin_users.active = false`(즉시)"를 명시한다. 관리자 토큰 수명을 줄일지(예: 10~15분)는 공개 전 2단계 인증 작업과 함께 정한다. 2단계 인증을 붙일 때 API가 `aal` claim(`aal2`)을 검사해야 한다는 점도 그 작업의 넘김 항목으로 둔다

### S3-6 · PR #11 · 문서 공백: API 로그인 역할 생성이 대화형 psql 전제, `api:dev` 포트 인자 중복

- 위치: `docs/DEVELOPMENT.md` 3절 "DB 스키마·역할"(`\password`), `package.json` `api:dev`(`--port 8000` 고정) · `docs/DEVELOPMENT.md:55`(`pnpm api:dev --port 8002`)
- 내용: (a) T10 CI·Preview처럼 사람이 없는 환경에서는 `\password`를 쓸 수 없다. (b) `pnpm api:dev --port 8002`는 `--port 8000 … --port 8002`가 되어 마지막 값이 쓰이지만, 기대에 기대는 동작이다
- 제안: (a) 비대화형 절차를 추가한다. 예: `psql -v pw="$API_DB_PASSWORD" -c "alter role ddooby_api password :'pw'"`처럼 환경변수에서 읽어 명령행·기록에 비밀번호가 남지 않게 하는 방식. T10에서 정해도 된다. (b) `api:dev`에서 `--port`를 빼고 `PORT` 기본값을 문서로 안내하거나, 문서를 "마지막 `--port`가 이긴다"로 바꾼다

### S3-7 · PR #11 · 운영 Supabase 설정이 로컬 `config.jsonc`에만 있다 (문서화돼 있음, 확인용)

- 위치: `supabase/config.jsonc`(`enable_signup=false`, 비밀번호 12자), `docs/DEVELOPMENT.md` 미확인 항목
- 내용: 공개 가입 끔·비밀번호 정책·비대칭 서명 키는 운영 프로젝트에 자동 적용되지 않는다. 운영이 레거시 HS256 서명이면 모든 관리자 로그인이 401이 된다(안전한 쪽 실패). 공개 가입이 열려 있으면 누구나 계정을 만들 수 있지만 관리자 판정에서 403이라 권한 상승은 없다
- 제안: 이미 미확인 항목에 있다. 배포 점검 목록에 "운영 Auth: 가입 끔·비밀번호 정책·JWT 서명 키 ES256/RS256·`SUPABASE_JWT_ISSUER`"를 넣으면 충분하다

## 중점 항목별 확인 결과 (요청 1~8)

| # | 항목 | 결과 |
|---|---|---|
| 1 | 토큰 검증 | 알고리즘 허용 목록(ES256·RS256), 헤더 `alg`=키 `alg`, `kid` 필수, 필수 claim, `nbf`, leeway 30초, `sub` UUID 모두 테스트됨. API 키(레거시 JWT·새 형식)를 토큰으로 쓰면 401(실제 Auth 테스트). JWKS 캐시·재조회 제한·503/401 경계 적절. 남은 점은 S3-3 |
| 2 | 권한 | `require_admin` 동작은 맞다(401→403→통과, 비활성 즉시 반영, `app_api` 읽기 전용 연결, 쓰기 권한 없음 테스트). 강제 구조는 S2-1 |
| 3 | 웹 프록시 | 요청·응답 헤더 허용 목록, 클라이언트 `Authorization`·Cookie·Host 폐기, `API_BASE_URL` 고정 + 경로 세그먼트·인코딩 검사 + origin 재확인으로 SSRF·경로 우회 막힘, 리다이렉트 차단, 관리자 no-store. CSRF: 변경 요청은 Origin(없으면 `Sec-Fetch-Site`)이 호스트와 같아야 한다. `x-forwarded-host`를 믿지만 브라우저가 교차 사이트 요청에 이 헤더를 붙이려면 preflight가 필요하고, 프록시는 CORS 허용 헤더를 돌려주지 않아 실패한다. 브라우저 밖 요청자는 피해자 쿠키가 없다 → 문제없음. 남은 점은 S3-1·S3-2 |
| 4 | 세션 | 쿠키 `httpOnly`·`SameSite=Lax`·운영 `Secure`. `getSession`은 토큰을 꺼내 API로 넘기는 데만 쓰고 권한 판단은 API가 한다 → 적절. 로그아웃 범위는 S3-5 |
| 5 | 리다이렉트·로그인 | `safeAdminNext`가 절대 URL, `//`, `\`, 제어 문자, 인코딩한 구분자, 정규화로 바뀌는 경로, `/admin` 밖, 로그인 화면 자신을 거부 → 우회 경로를 찾지 못했다. 로그인 실패 문구가 하나라 계정 존재가 드러나지 않는다(429·5xx만 구분). 시도 제한은 S2-2 |
| 6 | 관리자 생성 스크립트 | 비밀번호는 인자 금지(getpass 또는 `--password-stdin`), 예외에서 연결 문자열·키를 출력하지 않는다. DB 실패 시 Auth 사용자 삭제 시도. 삭제 실패 보고는 S3-4. `ADMIN_SETUP_DATABASE_URL`은 운영 API 서버에 두지 않는다는 문서 있음 |
| 7 | 비밀값 | 웹 코드·번들에 비밀 키 없음, `NEXT_PUBLIC_*`은 URL·publishable key만. 로그는 거부 분류·요청 ID만(테스트로 토큰·sub 미기록 확인). `.env.example`은 자리표시자와 로컬 기본값만 |
| 8 | 문서 공백 | S3-6 |

## 반영 보류 여부와 넘길 곳 (8.3·8.5)

| 지적 | 반영 보류 사유인가 | 처리 제안 |
|---|---|---|
| S2-1 관리자 인증 강제 구조 | 아니다(현재 노출 없음). **T06이 첫 관리자 쓰기 라우트를 만들기 전**에 고치기를 권한다 | 이 PR에서 라우터 단위 의존성 + 전수 401 테스트(작은 변경) |
| S2-2 로그인 시도 제한 | 아니다(로컬 단계, 비밀번호 12자) | 공개 배포 전 필수 항목으로 TASKS·출시 점검에 기록 |
| S3-1 공개 경로 토큰 주입 | 아니다 | 이 PR 또는 T06(공개 API 첫 추가 전) |
| S3-2 본문 스트림 상한 | 아니다 | T10 또는 배포 플랫폼 확정 시 |
| S3-3 JWKS 상한 | 아니다 | 후속 |
| S3-4 스크립트 삭제 실패 보고 | 아니다 | 이 PR 또는 후속 |
| S3-5 로그아웃 후 토큰 수명 | 아니다 | 2단계 인증 작업과 함께 |
| S3-6 문서 | 아니다 | T10 |
| S3-7 운영 Auth 설정 | 아니다 | 배포 점검 목록 |

## 미확인

- 웹·API 서버 실제 기동, 브라우저 통합 동작(claude-1 통합 결과 인용)
- 로그인 속도 제한이 실제로 웹 서버 IP 기준으로 걸리는지(S2-2, 공유 Auth를 막지 않으려고 실측하지 않음)
- `.next/static` 산출물이 `316e9ef` 빌드인지
- 운영(cloud) Supabase Auth 설정·서명 키·rate limit 기준 IP
