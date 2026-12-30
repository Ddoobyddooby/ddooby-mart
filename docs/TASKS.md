# ddooby-mart TASKS

> 기준: ../SPEC.md, PLAN.md · 관리: claude-main · 상태: 태스크별 체크박스와 검증 메모 참조. STEP 07 계획 채택, 세부 파일/담당/계약은 claude-main 확정. 후속 버전은 별도 SPEC 확장 후 착수.

[태스크별 회고 모음](learning/README.md) · [회고 양식](learning/TEMPLATE.md) · [ADR 양식](adr/TEMPLATE.md)

## 범례
- PC·세션·PM 교대 시 [최신 인계](HANDOFF.md)와 [WORKFLOW 3.2절](WORKFLOW.md)을 확인한다. 해당 태스크 아래에 인계 날짜·담당 변경·기준 커밋·인계 링크를 기록한다.
- 완료 전 [WORKFLOW 3.1절](WORKFLOW.md)에 따라 해당 태스크 아래 회고와 관련 ADR을 연결한다. 소급 범위는 T01~T13이다.
- [ ] 미완료, [x] 실제 완료 기준 검증 완료. QA 판정 및 미확인 범위 별도 기록.
- claude-1/2 표기는 양쪽 작업을 claude-main이 파일 단위로 분리 배정한다는 의미이며 공동 파일 수정 허가가 아니다. 경로는 후보. 전문 QA 생략 시 근거 기록, 사용량만으로 생략 금지. 검증 명령 PLAN 5절, 게이트 WORKFLOW 8절.
- 초기 디자인 작업은 T02/T16/T21 이전 해당 화면 구현 전에 별도 디자이너 요청, 사용자 선택 및 자산 출처 확인. T01에서 실제 저장소 및 문서 대조; API First 계약을 먼저 확정. 각 태스크 검증은 해당 기능 단위/통합 테스트 및 필요 시 수동 확인, 실제 실행 명령과 결과 기록. 반영은 승인된 PR 단위, 마일스톤 QA 외 중대한 변경도 병합 전 독립 검증.

## v0.1 — 개발 및 데이터 기반

- [x] **T01** claude-main — 실제 저장소 확인, Monorepo 및 실행 명령 확정, 격리 환경 구성
  - [개발 회고](learning/T01-workspace.md) · [ADR-0001](adr/0001-nextjs-fastapi.md)
  - 선행: —; 담당 경로 후보: `root, docs, config`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 환경 분리 검토.
  - 확인 메모(2026-12-10, claude-main, 브랜치 `feat/T01-monorepo-setup`): pnpm workspace 뼈대, Supabase CLI 3.6.0 고정, 로컬 Supabase 실행·`db:reset --local`·중지, 루트 명령 종료 0, 포트 충돌 없음 → [DEVELOPMENT](DEVELOPMENT.md). 미확인: Windows 실행, workspace가 없어 lint/typecheck/test/build는 실제 검사 없음(T02/T03), worktree별 DB 격리는 공유 로컬 DB로 시작하고 T04에서 재검토(2026-12-10 사용자 결정). QA: codex-main 독립 리뷰 S2 1건(로컬 Studio가 앱 OPENAI_API_KEY 읽음) → 4d37f00에서 수정 → 재리뷰 1 **통과** (2026-12-10).

- [x] **T02** claude-1 — Next.js 공통 레이아웃, UI, lint/type/build 통과
  - [개발 회고](learning/T02-home.md) · [ADR-0001](adr/0001-nextjs-fastapi.md) · [ADR-0003](adr/0003-price-comparison.md)
  - 선행: T01; 담당 경로 후보: `apps/web`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: UI 및 기본 접근성.
  - 확인 메모(2026-12-10, claude-1, 브랜치 `feat/T02-web-layout`): apps/web — Next.js 16.5.1 App Router · React 19.3.1 · TypeScript 6.0.3 · Tailwind 4.3.5 · shadcn/ui(Button) · lucide-react · Pretendard 1.3.9 self-host. 공통 레이아웃(상단 지역·설정, 하단 탭 5개 `nav`+`aria-current`, 선택 탭 색+굵기+상단선), 홈 B안(검색·카테고리·오늘 특가·최근 조회, `src/mocks/home.ts` 한 곳의 예시 데이터 + "예시 데이터" 표시), 미지원 지역 빈 상태(`/?region=unsupported-example`), 나머지 탭·`/region`·`/settings` 자리 표시. 금액은 `lib/money.ts` `formatWon`/`formatPercent`에서만 표시 변환(산술 없음, 형식 오류는 "가격 확인 불가"), Vitest 50건. 루트 lint/typecheck/test/build 종료 0, 390×844·1280 화면 확인 → [docs/design/T02-home](design/T02-home/README.md). 미확인: 실제 기기·스크린리더, PWA(T21~), API 연결(T10 이후). QA: claude-main 요청 대기.
  - QA(2026-12-10, claude-main 기록): codex-main 독립 리뷰 S2 2건(하단 탭이 키보드 포커스 가림 — 반영 보류, 긴 금액 가로 넘침) → 810ac80 수정 → 재리뷰 1 **통과**. 미확인: 실기기 safe-area, 보조기기 음성 출력. PR #5.

- [x] **T03** claude-2 — FastAPI health 및 API 계약 초안, 오류 응답·pytest 통과
  - [개발 회고](learning/T03-readiness.md) · [ADR-0001](adr/0001-nextjs-fastapi.md)
  - 선행: T01; 담당 경로 후보: `apps/api`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: API 계약 검토.
  - 확인 메모(2026-12-10, claude-2, 브랜치 `feat/T03-fastapi-health`): uv + Python 3.13 FastAPI 뼈대(`apps/api/app/{api,core,db,modules}`), `/health/live`·`/health/ready`(DB 읽기 전용 `SELECT 1`, 실패·미설정 503), `/openapi.json`·`/docs`, `/api/v1` 라우터 골격, 공통 오류 응답·request id·커서 pagination 초안, 금액 문자열 타입(`Won`·`DecimalStr`, 2026-12-10 사용자 확정 반영) → [API 계약 초안](api/contract.md). ruff·pyright(strict)·pytest 종료 0, 실제 로컬 DB로 ready 200 확인. 미확인: Windows 실행, timeout·idempotency·breaking change 정책(T10), 운영 `/docs` 노출 여부. QA 대기(codex-main API 계약 검토).
  - QA(2026-12-10, claude-main 기록): codex-main 독립 리뷰 S1·S2·S3 → 재리뷰 1·2 반영 보류 유지 → 사용자 예외 승인으로 readiness 단순화(d8d2714) → 재리뷰 3 **통과**. 남는 위험(사용자 수용): TCP는 살아 있고 PG만 무응답이면 확인 작업 1개가 남고 그동안 readiness 503 — 강제 정리 기한은 T10. PR #3.

- [x] **T04** claude-2 — ERD, FK, 가격 이력, unique, role 및 migration reset 검증
  - [개발 회고](learning/T04-integrity.md) · [ADR-0002](adr/0002-price-history.md)
  - 선행: T03; 담당 경로 후보: `supabase/migrations, apps/api/app/db`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 사전 테스트 전략 및 독립 리뷰: 무결성.
  - 결정(2026-12-11 사용자): T04 동안 공유 로컬 DB 유지(DB 작업 탭은 claude-2 하나), T06~T08 전에 worktree별 테스트 DB 분리 재검토. 금액 상한 99,999,999원, 정상가 ≥ 판매가, 철회 후 정정 불가 → SPEC 6절.
  - 사전 테스트 전략(2026-12-11): codex-main이 OpenAI 보안 필터로 응답 차단 → claude-review 대행 → [T04-test-plan](../.claude-out/T04-test-plan.md). 반영: 전용 스키마 `app`, 최소 권한 실행 역할, NaN 거부, 이력 복합 FK, GTIN-14 정규화.
  - 확인 메모(2026-12-11, claude-2, 브랜치 `feat/T04-db-schema`): migration 1개(표 12개, `app_api` 역할, RLS·권한 회수, 불변 이력 트리거) → [스키마 문서](db/schema.md). `db:reset` 연속 2회 종료 0, 스키마 덤프 동일, `db diff` 변경 없음, reset 뒤 역할 유지. DB 포함 `api:check` 555 통과(claude-main 재실행 동일, 실행 뒤 app 행 0·테스트 역할 0·anon/authenticated/service_role 권한 0). 미확인: 운영 cloud 기본 권한, CLI의 migration 트랜잭션 실행 여부, 풀러 로그인 역할 형식, Windows. QA 대기: 듀얼 리뷰(codex-main + claude-review, WORKFLOW 8.8).
  - QA(2026-12-11, claude-main 기록): 듀얼 리뷰(WORKFLOW 8.8, codex-main은 `/new` 새 대화로 진행). 1차 codex-main 반영 보류(S1 정정 순환·마트별 상품 재매핑·타 마트 출처, S2 RR 경합·함수 기본 권한) / claude-review S2 3·S3 6 → 수정 b44d8ad → 재리뷰 1: claude-review 통과, codex-main 보류 유지(S1 출처 조회 경합, S2 시간 역전) → 수정 4ac5847 → 재리뷰 2 **둘 다 통과**. 원문 [codex](../.codex-out/T04-review.md) · [claude-review](../.claude-out/T04-review.md). 최종 DB 포함 api:check 626 통과(claude-2·claude-main·codex-main 격리 DB).
  - 넘김(상세 [스키마 문서](db/schema.md) 7절): T05 내부 역할(Auth hook 등) 함수 EXECUTE 명시 grant · T07 products 식별 열 불변, 매장 내 바코드 · T08 40001 재시도·시계 역행 CHECK 오류의 재시도 응답 매핑, 출처-가격 기간 불일치, 기간 불명 행사 확정 흐름, 출처 UUID 재사용 금지(운영 이관 포함) · T09 정정 체인 대표가, published_at을 증분 커서로 쓰지 않기(F-11) · T17 한 트랜잭션 내 행별 공개 시각, 공개 흐름 변경 시 published_at 규칙. 후속 BEFORE 트리거는 guard_* 뒤 실행 순서 주의.

- [x] **T05** claude-1/2 — 관리자 JWT·권한, 비관리자 거부 및 DB 역할 검증
  - [개발 회고](learning/T05-admin-auth.md) · [ADR-0001](adr/0001-nextjs-fastapi.md)
  - 선행: T02,T03,T04; 담당 경로 후보: `web/admin/login, api/core/security`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 인증/보안.
  - 결정(2026-12-11 사용자): 이메일+비밀번호 로그인, 공개 가입 비활성화, 2단계 인증(TOTP)은 공개 전 별도 작업. claude-main: 오류 코드는 기존 계약 `UNAUTHORIZED`/`FORBIDDEN`, `display_name` nullable, `admin_users` 쓰기는 서버 스크립트만.
  - 확인 메모(2026-12-11): API(claude-2, PR #11) JWKS 검증·`require_admin` 라우터 단위 강제·`GET /api/v1/admin/me`·`pnpm admin:create`·`pnpm api:role-sql` → [API 계약 5절](api/contract.md), DB·Auth 포함 api:check 723 통과. 웹(claude-1, PR #12) `/admin/login`·접근 차단·같은 출처 프록시(토큰은 관리자 경로만, CSRF Origin 확인, 본문 스트림 1MiB)·httpOnly 세션 → [T05-admin](design/T05-admin/README.md), 루트 검사·테스트 154 통과. 통합(claude-1, 리뷰 전) 7항목 통과, 병합 전 재확인(claude-main, ego-browser): 실제 API로 로그인→/admin 200·me no-store·document.cookie 빈 값·로그아웃 후 401, 서버 로그 비밀값 0, 테스트 계정·역할 정리. 미확인: 토큰 만료 후 refresh 경로, 운영 Auth 설정(배포 점검 목록), Windows.
  - QA(2026-12-11): claude-review 보안 리뷰 대행(WORKFLOW 8.8 보안 필터 대비) → 지적 있음, 반영 보류 아님(S2 2·S3 7) → 수정 06c89cb(API)·9d15a9b(웹), claude-main diff·재검사 확인. 원문 [T05-review](../.claude-out/T05-review.md).
  - 공개 전 필수(R01 전): 관리자 2단계 인증(TOTP, aal2 검사), 로그인 시도 제한(웹 서버 경유라 Supabase IP 제한이 서버 IP에 걸림 — 앱 수준 IP·이메일 제한/CAPTCHA, 리뷰 S2-2).

- [x] **T05-F** claude-1/2 — 관리자 2단계 인증, 로그인 시도 제한
  - 선행: T05; 담당 경로 후보: `api/core/security, api/modules/admin, web/admin/login`
  - 결정(2026-12-26 사용자, 추천대로): 인증 숫자는 로그인할 때마다 묻는다. 예비 인증 앱을 하나 더 등록하고, 둘 다 없으면 서버 명령으로 초기화한다. 같은 이메일과 접속 위치에서 15분에 5번 틀리면 막는다.
  - 2026-12-26 PM claude-main · API claude-2 · 화면 claude-1(T29 뒤) · 리뷰 claude-review·codex-review(듀얼). [계약 5.21](api/contract.md). `login_attempts` 표를 추가한다
  - 완료 기준: 비밀번호만 통과한 세션이 모든 관리자 경로에서 거부됨, 등록·확인·예비 앱·초기화, 제한과 동시 시도의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 인증/보안.
  - [개발 회고](learning/T05-F-admin-mfa.md) · [ADR-0017](adr/0017-admin-mfa-login-limit.md) · [PR #59](https://github.com/Ddoobyddooby/ddooby-mart/pull/59)
  - 결정 추가(2026-12-26 사용자): 인증 앱 숫자는 접속 위치와 상관없이 계정마다 15분에 30번까지.
  - QA(2026-12-26): 듀얼 리뷰. [codex-review](../.codex-out/T05-F-review.md) 반영 보류(S2 `client_ip` 형식) → 수정 → 재리뷰 1·2 **통과**. [claude-review](../.claude-out/T05-F-review.md) **통과**(S3만). 실기기: 사용자가 Google Authenticator로 QR 등록과 재로그인을 확인(2026-12-26, 격리 환경). 미확인은 회고 5절.

- [x] **T06** claude-1/2 — 지역·마트·카테고리 CRUD 및 비활성화 검증
  - [개발 회고](learning/T06-catalog.md) · [ADR-0002](adr/0002-price-history.md)
  - 선행: T04,T05; 담당 경로 후보: `region/store/category modules and admin UI`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 참조 무결성.
  - 결정(2026-12-11 사용자): 공유 로컬 DB 유지(migration·seed·reset은 claude-2만, 전후 알림), 같은 지역 마트 이름 중복 금지(비활성 포함), 비활성 마트·지역은 소비자 화면·비교 제외 → SPEC 6절. 로컬 seed 카테고리 8개 유지. claude-main: 삭제 없음(비활성화), 코드·기준 단위·소속 지역 불변, 기준량 변경 허용, 웹 변경은 서버 액션 + T05 프록시 규칙.
  - 확인 메모(2026-12-12): API(claude-2, PR #13) 공개·관리자 지역/마트/카테고리, 이름 정규형·NFKC 키(`pg_c_utf8`) 고유 인덱스, 불변 트리거, 요청 단위 트랜잭션(응답 전 커밋), 제약→HTTP 매핑, keyset 커서(상한 1024) → [API 계약](api/contract.md)·[스키마](db/schema.md). DB·Auth 포함 api:check 886 통과(claude-main 재실행). 웹(claude-1, PR #14) `/admin/regions|stores|categories` → [T06-admin](design/T06-admin/README.md), 213 통과. 실제 API 통합 4회(claude-1) 통과. 미확인: 운영 PG 버전·`pg_c_utf8`(R01 점검), 지역 비활성화와 마트 생성 경합의 결정적 테스트, 요청별 DB 연결 비용(풀 없음), 하이드레이션 전 '더 보기' 무반응.
  - QA(2026-12-11~12): 듀얼 리뷰(WORKFLOW 8.8) codex-main + claude-review. 1차 codex 반영 보류(S1 2: 응답 뒤 커밋, 커서 길이) → 수정 1~2차·재리뷰 2회 → 재리뷰 2회차 codex 보류(S2-R3 비정규 이름 커서, S2-R4 재적재 중복)·claude-review RR2-1(커서 서로게이트 500) → 수정 3~6차 → RR2-1 claude-main 테스트로 해제, S2-R3·S2-R4 codex 해제 확인 3차로 해제. 원문 [codex](../.codex-out/T06-review.md)·[claude-review](../.claude-out/T06-review.md).
  - 넘김: T07·T08은 같은 `DB` 의존성(응답 전 커밋)과 `integrity.RULES`를 재사용. T08 가격 입력 차단·비교는 `stores.active AND regions.active`. main 반영 뒤 migration 변경은 새 파일로만.

- [x] **T07** claude-1/2 — 상품군/표준/마트별 상품, 속성 및 바코드 unique, 수동 등록
  - [개발 회고](learning/T07-products.md) · [ADR-0002](adr/0002-price-history.md) · [ADR-0003](adr/0003-price-comparison.md)
  - 선행: T06; 담당 경로 후보: `product modules and admin UI`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 오매칭.
  - 결정(2026-12-12 사용자): 매장 내 바코드 등록 거부, 바코드 없는 상품은 같은 상품군·이름·브랜드·규격이면 중복 거부(띄어쓰기·대소문자·전각 차이 무시, 원산지·등급 다르면 다른 상품), 유형·규격 등록 후 불변, 재리뷰 상한 2회 → 3회(PR #17) → SPEC 6절. claude-main: 원산지·속성 불변, 규격 의미(총량 = 용량 × 입수, 개 단위는 입수 1, 단·망·팩은 FRESH만), 단위 차원 일치, 속성 키 grade·variety·storage, 바코드·별칭만 DELETE, 실효 활성(상품 = 상품∧상품군∧카테고리, 마트별 상품 = 매핑∧상품 실효∧마트 실효), 상품군 이름에도 공백 무시 키, 커서 상한 2048, 공개 상품 목록·검색은 T22.
  - 확인 메모(2026-12-12): API(claude-2, PR #16) 상품군·상품·바코드·별칭·마트별 상품 관리, 공개 상품 상세·바코드 조회, `app.product_text_key`(NFKC → 공백 제거 → NFKC → lower → NFKC) 고유 인덱스, 불변 열 권한·트리거, 단위 호환 트리거, GS1 매장 내·회사 내부용(§2.1.11.3 U.P.C. Company Prefix 001000~007999)·쿠폰 범위 CHECK, 기존 행 위반 시 migration 실패, 이관 전 확인 rollback 블록 → [API 계약](api/contract.md)·[스키마](db/schema.md). DB·Auth 포함 api:check 1143 통과·건너뜀 0(claude-2 3회, claude-main 3회 재실행), db:reset 2회·db diff 없음. 웹(claude-1, PR #15) `/admin/product-groups`·`/admin/products`·`/new`·`/[id]` → [T07-admin](design/T07-admin/README.md), 261 통과. 실제 API 통합 2회(claude-1) 통과. 테스트 결함 1건(T05 토큰 nbf 값을 수집 시점에 계산 → 스위트가 60초를 넘으면 실패)을 claude-main 재실행에서 찾아 수정(083ebb9, 전문 리뷰 생략: 테스트만 변경, 되돌림 재현 테스트 포함). 미확인: 운영 PG 버전·`pg_c_utf8`(R01), UPC-E 8자리는 EAN-8과 구분 불가라 거부(T24 스캐너가 UPC-A로 펼침), 관리자 q 검색 인덱스 없음(T22), 상품 목록 행에 카테고리 미표시(같은 이름 카테고리·상품군일 때, 후속 후보), 이름을 기존 별칭과 같게 바꾸는 PATCH 허용(T22에서 상품 ID 단위로 합침).
  - QA(2026-12-12): 듀얼 리뷰(WORKFLOW 8.8) codex-main + claude-review. 1차 codex 반영 보류(S1-1 GS1 회사 내부용 RCN-12 누락, S1-2 띄어쓰기 유무)·claude-review 반영 보류(S1-1 띄어쓰기) → 수정 1차 → 재리뷰 1: claude-review 통과, codex S1-2 유지(분해형 한글 + 공백) → 수정 2차 → 재리뷰 2: claude-review 통과, codex 새 보류 S2-R2(이관 전 확인 절차가 함수를 남겨 migration 42723) → 수정 3차 → 재리뷰 3(상한 3회로 변경 후) codex **통과**. 원문 [codex](../.codex-out/T07-review.md)·[claude-review](../.claude-out/T07-review.md).
  - 넘김: T08 가격 입력 차단은 마트별 상품 `effective_active`(매핑∧상품∧상품군∧카테고리∧마트∧지역) 기준, 단위가격 계산은 실효 기준 단위. T22 소비자 검색·별칭 중복 합치기·검색 인덱스. T24 UPC-E → UPC-A 펼침.

- [x] **T08** claude-1/2 — 가격 입력·정정·철회·출처 및 이력, 트랜잭션 검증
  - [개발 회고](learning/T08-price-history.md) · [ADR-0002](adr/0002-price-history.md) · [ADR-0003](adr/0003-price-comparison.md)
  - 선행: T07; 담당 경로 후보: `pricing/promotion modules and admin UI`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 가격 이력.
  - 결정(2026-12-12 사용자): 같은 마트별 상품·같은 KST 관측일·같은 내용의 현재 가격은 거부하고 기존 기록 안내(출처·시분 무관, 다른 날은 새 관측) → SPEC 6절. claude-main: 규격은 상품에서 복사(무규격 FRESH만 입력), PROMOTION은 행사 필수·행사 기간 복사, MULTIBUY 금액 = buy_count개 값, BULK 금액 = 묶음 전체, 정상가는 같은 수량, MEMBER·CARD 설명 필수, conditions 허용 키 4개, API 시각은 오프셋 필수 RFC3339(UTC 2000~2100, 날짜→KST 변환은 웹), 관측 미래(+5분)·2020 이전 거부, 입력 차단은 마트별 상품 실효 활성 + 고정 잠금 순서, 40001/40P01 → 409 retry, 멱등 키(기간 생략은 PROMOTION만 서버 기본값으로 비교), 기간 불명 행사 기간 확정(새 행사 + 현재 가격 전부 정정 + 기존 비활성, 한 트랜잭션), 대체된 행사 재활성화 금지, T08 행 단위 규칙(행사 연결·기간 범위·관측 상한)은 '현재 기록'(행사는 활성)에만 적용(불변 이력).
  - 확인 메모(2026-12-13): API(claude-2, PR #19) 출처·행사·가격 입력·정정·철회·기간 확정·목록·상세(체인), 중복 트리거 `price_records_duplicate_current`(advisory lock, KST 관측일), 조건·범위 CHECK, 대체 행사 트리거, 이관 전 확인 1)~8)과 정리 절차 A~D → [API 계약](api/contract.md)·[스키마](db/schema.md). DB·Auth 포함 api:check 1368 통과·건너뜀 0(claude-2, claude-main 재실행 43b6409), db:reset 2회·db diff 없음, 보호 장치 되돌림 시 실패 확인. 웹(claude-1, PR #18) `/admin/prices`·`/new`·`/[id]`·정정·철회·출처·행사·기간 확정 → [T08-admin](design/T08-admin/README.md), 319 통과. 실제 API 통합 3회(claude-1) 통과. 미확인: 운영 DB에서 이관 전 확인 1)~8) 실행(R01), 중복 판정은 READ COMMITTED 전제(API만 사용), 실제 Supabase Auth·Data API를 붙인 독립 브라우저 흐름(리뷰어는 격리 환경).
  - QA(2026-12-13): 듀얼 리뷰(WORKFLOW 8.8) codex-main + claude-review. 1차 codex 반영 보류(S1-1 기간 확정·재활성화 경합, S1-2 웹 정정 시 비자정 기간 소실, S1-3 멱등 기간 비교)·claude-review 보류 없음(S2 경합 동일 지적) → 수정 1차 → 재리뷰 1: claude-review 통과, codex 새 보류 S1-R1(확인 화면 뒤 출처 변경) → 수정 2차 → 재리뷰 2: claude-review 통과, codex 새 보류 S1-R2(한쪽 기간 범위 누락) → 수정 3차 → 재리뷰 3: 둘 다 보류 없음. codex S2-R4(PostgreSQL 특수 시각 이력 500)는 이관 전 확인 8)로 문서화(43b6409, 재리뷰 상한 소진 뒤 문서·테스트만 변경, claude-main diff 확인·api:check 재실행). 원문 [codex](../.codex-out/T08-review.md)·[claude-review](../.claude-out/T08-review.md).
  - 넘김: T09는 현재 기록·정정 체인 최신본만 계산, MULTIBUY 받는 양 = buy+free, BULK 받는 양 = 용량 × 입수 × bundle_quantity, 기간 [시작, 종료)·기간 불명 행사 제외. T21 행사 화면은 기간 확정 흐름 재사용. 이관 전 확인 8)이 행을 내면 원본 보존 표현 방식 결정 필요.

- [x] **T09** claude-2 — EXACT/UNIT/SIMILAR, 단위·행사·조건·표본 계산 BR 검증
  - [개발 회고](learning/T09-comparison.md) · [ADR-0002](adr/0002-price-history.md) · [ADR-0003](adr/0003-price-comparison.md)
  - 선행: T07,T08; 담당 경로 후보: `comparison/pricing domain`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 사전 테스트 전략 및 독립 리뷰: 결정적 계산.
  - 결정(2026-12-13 사용자): 대표가 = 가장 최근 관측(같은 KST 날이면 더 낮은 값), 통계는 관측 7일(168시간) 이내만(기간 확정 행사가는 행사 기간 안이면 포함), MULTIBUY·CLEARANCE 조건부, UNIT = 같은 상품군·브랜드·속성이고 규격만 다름 → SPEC 6절. claude-main: 가격 묶음 REGULAR / PROMOTION / 조건부(MEMBER·CARD·BULK·MULTIBUY·CLEARANCE), 기준 상품 P의 실효 기준량으로 통일, 정확한 유리수 계산·출력 직전 HALF_UP 1회(단위가격·평균 2자리, 비율 1자리), UNIT·SIMILAR 마트 대표 = 상품별 대표 중 단위가격 최저, 행사가 = 행사 기간 ∩ 기록 기간, 모든 시각 UTC 정규화(KST는 날짜에만), 제외 사유 기록당 1개, F-04 판단 5단계(2곳 표본 부족·1곳 판단 없음), 로더는 순수 모듈 밖 읽기 전용 한 문장(창 168시간 + 진행 중 행사 + 창 밖 묶음별 유효 최근 1건·감사 최근 1건). 공개 API는 T23.
  - 확인 메모(2026-12-13): 순수 모듈 `apps/api/app/modules/comparison/`(model·units·engine·price_check·output, DB·FastAPI import 금지 테스트) + 로더(app_api SELECT만, migration 없음) → [API 계약](api/contract.md) 1.1·5.4절, [스키마](db/schema.md) 7절. DB·Auth 포함 api:check 1542 통과·건너뜀 0(claude-2 3회, claude-main 재실행 6ac3a20). codex 사전 전략 손계산 예제·Hypothesis 속성(순서·시간대 표현·DST·스케일·min≤avg≤max·중복 마트 가중치)·실제 DB 로더·T07→T08 업그레이드 회귀, 변이 검사(1차 32·수정 1차 15·2차 4·3차 5) 실패 확인. 22,000건 규모 읽기 1,800건·DB 약 40ms(수정 전 전체 읽기 약 0.8초). 미확인: 운영 규모 성능·실행계획(T23 공개 API 때 부분 인덱스 후보 `(store_product_id, price_type, observed_at desc) WHERE superseded_at IS NULL`), 순수 PriceRecord에 naive datetime을 직접 넣으면 호스트 시간대를 씀(API 경로는 시간대 필수라 해당 없음, codex 관찰), 공개 출처 표시(BR-013)는 T23.
  - QA(2026-12-13): codex-main 사전 테스트 전략(.codex-out/T09-test-plan.md) → 계약 보완 1·2·3. 듀얼 리뷰(WORKFLOW 8.8) codex-main + claude-review. 1차 codex 반영 보류(S1-1 교차 차원 기록이 UNIT·SIMILAR 통계에 포함)·claude-review 보류 없음(S2 로더 전체 이력 읽기) → 수정 1차 → 재리뷰 1: claude-review 통과, codex 새 보류(SQL interval '7 days' DST) → 수정 2차 → 재리뷰 2: claude-review 통과, codex 보류 유지(DST 시간대 now의 벽시계 연산) → 수정 3차 → 재리뷰 3: 둘 다 **통과**. 원문 [codex](../.codex-out/T09-review.md)·[claude-review](../.claude-out/T09-review.md).
  - 넘김: T23 공개 상품 가격 API가 이 모듈과 로더를 쓰고 공개 범위(conditions·출처·제외 사유 노출)·비활성 기준 상품 404를 정한다. 가격 체크 화면은 F-04 판단 코드·표본 안내 사용. 기존 T07 테스트 경고(스레드 안 앱 생성 경합) 정리는 후속 후보.

- [x] **T10** claude-main — OpenAPI 타입 생성·drift, CI lint/test/build/DB 검증; 계약 초안은 T03부터 적용
  - [개발 회고](learning/T10-api-contract.md) · [ADR-0001](adr/0001-nextjs-fastapi.md)
  - 선행: T02,T03,T04; 담당 경로 후보: `packages/api-client,.github/workflows`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 계약/환경 검증.
  - 결정(2026-12-13 사용자): GitHub Actions CI는 PR마다 전부(웹·API·DB·계약) + main push + 수동 실행, 같은 PR의 이전 실행은 취소. 브랜치 보호(CI 필수)는 CI 안정 뒤 별도 승인. claude-main: 구현은 claude-1 배정, 잡 이름 `web`·`api-static`·`contract`·`api-db` 고정(향후 필수 검사), action 전체 SHA 고정·`contents: read`·secrets 없음, api-db 건너뜀 0 강제(`CI_FORBID_SKIPS`), API 변경 승인 절차([계약](api/contract.md) 7.1절), timeout 값 → R01, 나머지 관리자 POST idempotency → T17.
  - 확인 메모(2026-12-13): `packages/api-client`(openapi.json 스냅숏 + openapi-typescript 7.13.0 생성 타입, 웹 사용은 T23부터), `pnpm api:openapi`·`api:generate`·`contract:check`(작업 트리·스테이징·추적 안 된 파일을 HEAD와 비교)·`check`, `.github/workflows/ci.yml` → [DEVELOPMENT](DEVELOPMENT.md) 3절. 스냅숏은 설정 소스 없이(`Settings.model_construct()`) UTF-8·LF 바이트로 생성, 앱 팩터리를 `app/factory.py`로 분리(uvicorn `app.main:app` 유지). 원격 CI 4잡 성공(run 49069343179: web 51초·api-static 17초·contract 27초·api-db 3분 38초, pytest 1554 passed·skip 0, 1회 약 7분 과금). 로컬 drift·건너뜀 금지 실패 경로 확인, 로그 키 노출 0. 미확인: main push·수동 실행 동시성 그룹 실측(병합 뒤 main push에서 확인), Windows 네이티브 실행.
  - QA(2026-12-13): codex-main 단독 리뷰(제품 로직 변경 없음). 1차 반영 보류 S2-1(스냅숏이 환경 변수·.env에 영향)·S2-2(main 대기 실행이 후속 실행에 교체) + S2-3(로컬 검사 HEAD 비교)·S3-1(호환성 판정 범위) → 수정 1차 → 재리뷰 1: S2-2·S2-3·S3-1 해제, S2-1 유지(pydantic-settings가 .env를 먼저 읽음) + S2-R1(stdout CRLF) → 수정 2차 → 재리뷰 2: **통과**. 원문 [codex](../.codex-out/T10-review.md).
  - 넘김: 브랜치 보호 필수 검사 설정은 CI 안정 확인 뒤 사용자 승인. T23부터 웹이 `@ddooby-mart/api-client` 타입 사용. Playwright E2E 잡은 E2E가 생기는 태스크에서 추가.

- [x] **Q01** codex-main — v0.1 도메인/권한/DB/계약 독립 검증 및 판정
  - 선행: T01,T02,T03,T04,T05,T06,T07,T08,T09,T10; 담당 경로 후보: `.codex-out/Q01-review.md`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 필수 게이트.
  - 판정(2026-12-13, main 33583af): **조건부 통과** — S0·S1 0건, v0.2 착수 가능. 조건인 S2·S3 후속 배정은 Q01-F(아래)·T23·T31·R01·T17에 기록. 원문 [codex](../.codex-out/Q01-review.md).
  - 확인 메모: SPEC F·BR v0.1 범위 추적표, 웹 320·API 1554(건너뜀 0)·교차 검증 4, 실제 Auth 관리자 37동작 × 3상태(무토큰·비관리자·비활성) 111응답 거부 확인, 격리 DB에 migration 4개 + 데이터 동반 T04→T08 연속 이관, 실제 쓰기 → T09 정정·철회·행사 경계, Next 빌드·프록시·계약 생성, main CI 4잡. 미확인: 운영 Supabase·호스팅·실기기 흐름(R01·T31).
  - 넘김: 브랜치 보호 규칙 상세 조회가 GitHub 요금제 제약으로 HTTP 403 — 비공개 저장소에서 필수 검사 강제가 가능한지 요금제 확인 필요(사용자 결정).

- [x] **Q01-F** claude-2 — Q01 후속: 계약 응답 선언·연속 이관 CI·T07 경합 테스트 정리 (T23 전에)
  - 선행: Q01; 담당 경로 후보: `apps/api/app/modules/{price,promotion,product}/router.py,apps/api/tests,packages/api-client,docs/api/contract.md`
  - 완료 기준: (1) Q01 S2-1 — 가격 입력·정정·기간 확정의 멱등 200에 `PriceAdmin`/`PeriodConfirmed` 본문을 선언하고 대표 400/404/409를 `ErrorResponse`로 명시, 런타임 응답과 생성 스냅숏 대조 회귀, 계약 §3 204 설명에 T07 바코드·별칭 삭제 예외 기록. (2) Q01 S2-3 — 데이터를 넣은 T04부터 T08까지 연속 이관 회귀를 `api-db` 잡(pytest)에 포함. (3) Q01 S3 — T07 동시 생성 테스트에서 앱·클라이언트를 스레드 시작 전에 준비하고 스레드 예외를 본 테스트로 전달, 201·409 기대값과 무경고 반복 확인.
  - QA: codex-main 리뷰(계약·DB 이관).
  - 결정(2026-12-13): 사용자 — Q01-F를 v0.2 전에 진행. claude-main — 범위 확장: 다른 관리자 경로 400/404/409도 실제로 나는 경로에만 선언 + 경로 일반 대조 회귀, 같은 스레드 패턴 테스트 2곳 정리. 런타임 동작·migration 변경 없음.
  - 확인 메모(2026-12-13): 가격 입력·정정·기간 확정 재시도 200 본문과 도메인 404·409, 관리자 경로 400(목록 9)·404·409 선언 23건(발생 안 하는 POST price-sources 409, PATCH categories·regions·store-products 409는 미선언) → [계약](api/contract.md) 2·3절, 7.1 판정 breaking 아님. 대조 회귀 `tests/observed_responses.py`·`tests/test_zz_declared_responses.py`((A) 관찰 4xx ⊆ 선언, (B) 선언 400·404·409 ⊆ 관찰 — 전체 실행·DB일 때). 연속 이관 `tests/db/test_migration_chain.py`(데이터 동반 T04→T06→T07→T08, 빈 DB 전체 적용본과 제약·트리거·ACL 비교, 변형 5/5 검출, CI api-db 포함). 경합 테스트 3곳 앱 선생성·스레드 예외 전달(T07 경고 원인: FastAPI 첫 요청 라우트 매칭의 warnings.catch_warnings()가 Python 3.13에서 스레드 비안전, 운영 무관). CI_FORBID_SKIPS=1 DB·Auth 포함 1569 passed·skip 0·warning 0, 원격 CI 4잡 성공. 한계: 테스트가 만들지 않은 오류 상황은 대조하지 못함, 공개 경로는 대조 대상 밖(T23).
  - QA(2026-12-13): codex-main 단독 리뷰. 1차 S3 3건(--ff 순서 오판·root_path 누락·스레드 예외 가림), 보류 없음, Q01 S2-1·S2-3·S3 해제 확인 → 수정 1차 → 재리뷰 1: 해제 + 새 S3-4(중첩 기록 제거) → 수정 2차 → 재리뷰 2: **통과**. 원문 [codex](../.codex-out/Q01F-review.md).

## v0.2 — AI 데이터 수집

> 병렬 진행(2026-12-22 사용자 결정): **세트 A** = PM claude-main · 구현 claude-2 · 리뷰 codex-review, 순서 T15 → T16 → T17 → T20(T16도 claude-2). **세트 B** = PM codex-main · 구현 claude-1 · 리뷰 claude-review, 순서 T18 → T21. 각 PM은 자기 태스크 항목과 [HANDOFF](HANDOFF.md) 구역만 고친다. 세트 간 파일 범위가 겹치면 상대 PM에게 먼저 알린다. 어느 PC에서 이어가든 이 구성과 HANDOFF를 먼저 읽는다.

- [x] **T11** claude-1/2 — 세 이미지 유형 업로드, private 권한, 크기/형식 검증
  - [개발 회고](learning/T11-image-upload.md) · [ADR-0004](adr/0004-image-boundary.md)
  - 선행: Q01; 담당 경로 후보: `collection UI/API, storage config`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 원본 접근.
  - 결정(2026-12-14 사용자): JPEG·PNG·WebP·HEIC·파일당 15MB·수집 1건 1~10장, 비공개·관리자만, 원본은 받은 그대로(메타데이터 포함), 검수 끝난 뒤 30일 보관 후 영수증은 가린 본만·전단지·가격표 삭제([SPEC](../SPEC.md) 6절). HEIC 디코더 pillow-heif 1.9.0(libheif 1.23.7) 교체와 GPLv2 휠 위험 수용(서버 내부 실행). claude-main: 브라우저 → Storage 서명 URL 직접 PUT(upsert 없음)·이미지별 verify + finalize·바이트 응답은 API 스트리밍, 이어 올리기는 200 + `uploaded`, 업로드 시도 식별자(`attempt_id`) 대조, 웹은 이 화면이 그 시도로 PUT 2xx를 받은 장만 자동 확인·완료(나머지는 관리자 명시 선택·'완료하기').
  - 확인 메모(2026-12-14): migration `20261214090000_t11_collections`(collections·collection_images·상태 전이·VERIFIED 불변·취소 전이 트리거·sha256 부분 고유 인덱스·비공개 버킷 `collection-images`), `modules/collection`, 웹 `/admin/collections`·new·[id]와 `/admin/*` CSP(요청별 nonce·strict-dynamic), 프록시 바이트 스트리밍 → [계약](api/contract.md) 5.5절, [스키마](db/schema.md) 5.1절. 매직 바이트 판별·실제 디코드·50,000,000px 상한·보기용 파생본(회전·긴 변 ≤4096·메타데이터 제거·RGB ICC만)·sha256 중복 409·verify 동시 2/디코드 1/대기 10초 초과 503 `VERIFY_BUSY`. API 1687 passed·skip 0(DB·Auth·Storage), 웹 438, 원격 CI 4잡 성공, 실제 브라우저(로컬 API·Supabase·Storage) 업로드·이어 올리기·두 화면 경합·취소. 메모리 실측 50MP JPEG 약 0.4GB·RGBA PNG 약 0.6GB. 미확인: Safari·실제 휴대폰 카메라, 배포 Storage 오류 형식, `objects_deleted=false` 화면(단위 테스트만), 소비자 화면 CSP.
  - QA(2026-12-14): 듀얼 리뷰(WORKFLOW 8.8) codex-main + claude-review, API·웹. 1차 codex 반영 보류(S1-1 pi-heif libheif CVE-2026-84383·S1-2 늦은 verify가 확정 파생본 삭제·S1-3 이어 올리기 막힘), claude-review 보류 없음(MPO 오거부·rotate 실패 원본 삭제 등) → 수정 1차 → 재리뷰 1: claude-review 통과, codex 보류 유지(교체 경합에서 고르지 않은 원본 자동 확정) → 수정 2차(attempt_id) → 재리뷰 2: claude-review 통과, codex 보류 유지(생성 재시도로 다른 화면 사진 자동 확정) → 수정 3차(웹 자동 확정 원칙) → 재리뷰 3: 둘 다 **통과**. 원문 [codex](../.codex-out/T11-review.md)·[claude-review](../.claude-out/T11-review.md).
  - 넘김: T12 영수증 가린 본, T14 청소(아래), T16 검수 화면 썸네일 필요 시 추가, T17 수집↔출처 연결, T31 Safari·휴대폰 카메라 촬영, 소비자 화면 CSP는 공개 화면 태스크(T21~)에서.

- [x] **T12** claude-1/2 — 개인정보·결제 정보 마스킹, 외부 전송 전 확인 및 실패 차단
  - [개발 회고](learning/T12-redaction.md) · [ADR-0004](adr/0004-image-boundary.md) · [ADR-0005](adr/0005-ai-extraction.md)
  - 선행: T11; 담당 경로 후보: `collection preprocessing`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 개인정보.
  - 결정(2026-12-19 사용자): 관리자가 직접 상자를 그려 가림(OCR·OpenAI로 찾기 없음), 가릴 항목(결제·구매자 정보 전부, 마트 정보·일시·품목·가격은 남김), 영수증만 필수·전단지·가격표는 선택([SPEC](../SPEC.md) 6절). claude-main: display 기준 0~1 정규화 좌표·바깥쪽 반올림(정확한 유리수)·인코드 전 불투명 검정·가린 본 `redacted/…`(4:4:4, ICC 없음), 상자 0개는 `no_pii_confirmed` 명시 때만, `base_redaction_id` 낙관적 대조(409 `redaction_mismatch`, 자동 재시도 금지), `VERIFY_BUSY` 재사용(이미지 처리 차례), display 해시는 넣지 않음(결정 A, 남은 위험 기록), 관문은 APP2 무손실 제거 방식(고정 프로필 허용은 정상 P3 display를 막아 기각), 웹 앱 안 뒤로 가기 보호는 단순화로 포기(링크·beforeunload·미저장 안내 유지).
  - 확인 메모(2026-12-20): migration `20261220090000_t12_redaction`(collection_images 가린 본 7열·전부/전무·상자 0개⇔no_pii·jsonb strict 모양 CHECK·UPLOADED에서만 변경 트리거·app_api 열 권한), `PUT/DELETE .../redaction`·`content?variant=redacted`, 전송 관문 `load_ai_inputs`(원본 미반환·fail-closed·가린 본 해시·엄격 JPEG 구조와 영상 데이터 하한·ICC 제거·디코드·긴 변 ≤4096·내려받은 뒤 재확인, `allowed_statuses` 필수) → [계약](api/contract.md) 5.6절, [스키마](db/schema.md) 5.2절. API 1814 passed·skip 0(.env 유/무), 웹 523 passed, CI 4잡. 실제 API 브라우저 확인(claude-1, ego-browser): 그리기·저장·가린 본 미리보기(상자 안 최대 채널 16)·두 탭 409·0개 확인·해제·옛 가린 본 삭제. 미확인: 전단지·가격표 화면·VERIFY_BUSY·응답 유실 재전송은 단위 테스트만, 리뷰 수정 뒤 웹 브라우저 재확인 없음, 터치·보조기기·회전 사진 실기기, 훅↔라우터 통합 테스트(React 렌더 도구 없음).
  - QA(2026-12-20): API·DB 듀얼 리뷰(codex-main + claude-review). 1차 codex 반영 보류(S1-1 원본 ICC 임의 바이트가 전체 가림 뒤에도 관문 통과·S1-2 COMMIT 결과 불명 시 현재 객체 삭제), claude-review S3 4건 → 수정 1차 → 재리뷰 1: claude-review 통과, codex 보류 유지(영상 없는 스캔 통과) → 수정 2차 → 재리뷰 2: 둘 다 **통과** + 하한 경계 테스트 추가(96d039b, 테스트만이라 claude-main 확인). 웹 codex-main 단독 리뷰(서버가 좌표를 다시 검사하고 결과 미리보기로 확인되는 UI라 단독): 1차 보류(얇은 상자 재저장 누락·사진 미로드 중 저장) → 재리뷰 1 해제 + S2 4건 → 재리뷰 2 S2 1건 → 재리뷰 3 **통과**. 원문 [codex API](../.codex-out/T12-review.md)·[codex 웹](../.codex-out/T12-web-review.md)·[claude-review](../.claude-out/T12-review.md).
  - 넘김: T13 관문 호출 순서(아래), T14 가린 본 보관·청소(아래), R01 display 해시·가린 본 남은 위험(아래).

- [x] **T13** claude-2 — OpenAI/Mock provider, 구조 검증, 실패·누락값 처리
  - [개발 회고](learning/T13-ai-extraction.md) · [ADR-0004](adr/0004-image-boundary.md) · [ADR-0005](adr/0005-ai-extraction.md)
  - 선행: T12; 담당 경로 후보: `integrations/openai`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 사전 테스트 전략: AI 품질.
  - 결정(2026-12-21 사용자): (1) 모델은 claude-main 기준으로 고르고 본 평가는 T20 — `AI_EXTRACTION_MODEL`=이미지 입력·Structured Outputs 지원 최저가 계열, `AI_FALLBACK_MODEL`=한 단계 위(구조 검증 실패 때만). 구체 모델명은 공식 Models 페이지·실제 호출로 확인 후 `.env.example`에 적는다(2026-12-21 웹 검색은 출처마다 달라 미확정). (2) 추출 항목: 문서(마트 이름·관측 일시·행사 기간 시작/종료), 품목(이미지 상품명 원문·브랜드·규격 용량/단위/입수·보이는 바코드), 가격(`PriceType` 7종·판매가·정상가·N+M 개수·조건 설명), 근거(이미지 번호·불확실 필드 표시). 상품 매칭(T15)·원산지/등급·결제 정보는 뽑지 않는다. 못 읽은 값은 null(0원·추정 금지, BR-006), 금액 범위·정상가≥판매가 위반은 버리지 않고 검수 오류로 표시, 모든 결과는 검수 전 후보(BR-005). (3) 가린 영수증·전단지·가격표 이미지의 OpenAI API 전송 위험 수용. 근거(2026-12-21 [OpenAI 데이터 통제 문서](https://developers.openai.com/api/docs/guides/your-data) 확인): API 데이터는 옵트인 없이는 학습에 쓰지 않음, 남용 모니터링 로그 기본 최대 30일 보관, 이미지 입력은 안전 보관·사람 검토 예외가 있고 무보관(ZDR)은 OpenAI 사전 승인 필요(미신청). claude-main: 호출 시 응답 저장을 끈다(Responses API는 기본 저장이므로 `store=false` 명시), 전송 바이트는 `load_ai_inputs` 결과만.
  - 사전 테스트 전략(2026-12-21 codex-main, [원문](../.codex-out/T13-test-plan.md)): P0 = 전송 관문·처리 중 전이 경합·가린 본 트리거, 구조 오류와 검수 오류 분리, 장애 사유·중복 호출 차단. claude-main 확정(전략의 확인 필요 항목): 대체 모델은 **구조 오류일 때만 최대 1회**(총 2회), 빈 품목 배열은 성공이 아니라 `FAILED`·사유 `no_items`, 근거 이미지 번호 누락·범위 밖은 구조 오류, BULK는 기존 `Conditions.bundle_quantity`를 추출 항목에 포함, 모델 출력 금액은 JSON 정수(원)·API 경계에서만 숫자 문자열, 실제 OpenAI 경로는 명시 설정(예: `AI_PROVIDER=openai`)일 때만 켜고 기본은 꺼짐(`disabled`, 리뷰 전 보완으로 Mock에서 변경 — 설정 누락 배포에서 가짜 후보 방지; 로컬·테스트는 `AI_PROVIDER=mock` 명시, 비용 예약 T14 전 일반 실호출 비활성), 추출 결과는 공개 입력용 `PriceBody` 검증을 그대로 쓰지 않고 별도 후보 모델로 받아 검수 오류로 표시.
  - T12 넘김(병합 조건, [계약](api/contract.md) 5.6.5·5.6.8): AI로 보낼 이미지는 `load_ai_inputs`로만 얻는다(Storage 직접 읽기 금지). 수집을 **처리 중 상태로 전이·커밋한 뒤** 그 상태만 `allowed_statuses`로 넘겨 호출(`UPLOADED` 금지 — 교체·해제 경합 시 옛 가린 본 위험). 같은 migration에서 collections 상태 CHECK와 가린 본 트리거(`collection_images_status_rules`)의 허용 상태를 함께 정해 처리 시작 뒤 가린 본 변경을 DB가 거부하게 한다. `AiInputBlocked.reason`을 수집 상태·사유로 기록.
  - 확인 메모(2026-12-21): migration `20261221090000_t13_extraction`(수집 상태 `PROCESSING`·`PENDING_REVIEW`·`FAILED`·전이 트리거, 처리 열 8개·`failure_reason` 열거, `collection_images_status_rules`가 가린 본 변경 때 수집 행 FOR SHARE로 UPLOADED 확인, `collection_items` SELECT/INSERT만, `price_records.collection_item_id` FK), `modules/extraction`(`DocumentExtractor`·Mock·OpenAI Responses API httpx 직접 호출 — PLAN의 SDK 대신 claude-main 승인: 새 의존성 없음·재시도 0회 구조 보장, 요청마다 `store=false`·strict json_schema), `POST/GET /admin/collections/{id}/extraction` → [계약](api/contract.md) 5.7절, [스키마](db/schema.md) 5.3절. 전이 커밋 뒤 예상 밖 예외는 500(연결 끊김 503) + `PROCESSING` 유지 + `ai_extraction_aborted` 로그(claude-main 승인, T14 만료). CI 수동 실행 run 50720437900 4잡 성공·api-db 2069 passed·skip 0, 로컬(Windows) ruff·pyright·pytest 652 passed(DB 테스트는 Docker 없어 CI로만)·웹 lint·typecheck·test 523·build·contract:check. 미확인: 대체 모델 실호출, 로컬 DB 테스트, 실제 모델 정확도·지시 저항성(T20), 기존 Windows 전용 `test_export_ignores_machine_settings` 4건 실패(기준 커밋에서도 실패, T13 무관).
  - 실호출 스모크(2026-12-21, 병합 뒤 사용자 승인): 공식 [Models](https://developers.openai.com/api/docs/models)·Pricing 확인 후 기본 `gpt-6-luna`·대체 `gpt-6.1-terra`로 정함(`.env.example`). 합성 가격표 JPEG 1장("신라면 120g x 5입, 정상가 5,200원, 행사가 3,980원, 행사기간 2026-12-21~27")을 `run_models`·`OpenAIExtractor`로 기본 모델 1회 호출(대체 없음) → HTTP 200, strict json_schema 수용, 구조 검증 통과, 마트 이름·행사 기간·상품명·용량 120g·입수 5·PROMOTION·판매가 3980·정상가 5200·근거 이미지 1 모두 맞음, 관측 일시 null(이미지에 없음). 입력 2,287·출력 238 토큰(약 $0.0004). 관문·DB 경로는 이 PC에 DB가 없어 거치지 않음(CI로 검증됨).
  - QA(2026-12-21): 듀얼 리뷰(WORKFLOW 8.8) codex-main + claude-review. 1차 codex 반영 보류(S1 응답으로 표현 못 하는 수량이 저장돼 POST·GET 모두 실패, S2 동시 조회 혼재·날짜 형식 누락), claude-review 보류 없음(S3 4건: 날짜 형식·ai_ready 확인과 전이 사이 경쟁·저장 중 교착 응답 코드·상태 메모) → 수정 1차(0b70ae6) → 재리뷰 1: 둘 다 **통과**, codex 보류 해제. 원문 [codex](../.codex-out/T13-review.md)·[claude-review](../.claude-out/T13-review.md).
  - 넘김: T14 — FAILED 재시도·되돌리기(관문 차단 사유 재시도 가능, ai_ready 확인과 전이 사이 가림 해제 경쟁 포함), `PROCESSING` 고착 만료 복구, 비용 예약(월 $5), 외부 호출 중 HTTP 요청 시간·DB 연결 점유와 배포 프록시 시간 제한. T16 추출 화면·후보 검수, T17 후보→가격 공개.

- [x] **T14** claude-2 — 상태/잠금/재시도/만료·중복·비용 한도 검증
  - [개발 회고 T14a](learning/T14a-extraction-recovery.md) · [ADR-0005](adr/0005-ai-extraction.md) · [ADR-0006](adr/0006-ai-budget-reservation.md) · [개발 회고 T14b](learning/T14b-storage-cleanup.md) · [ADR-0007](adr/0007-image-retention.md)
  - 선행: T13; 담당 경로 후보: `jobs, processing tables`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 장애 복구.
  - 2026-12-21 21:07 KST · claude-main → codex-main 인수 완료. 기준 main `cbea4ef`. [인계](HANDOFF.md) · 구현 claude-2, 듀얼 리뷰 codex-review·claude-review.
  - 결정(2026-12-21 사용자): **두 PR로 나눈다** — T14a 추출 처리 안정화, T14b 저장소 청소. (1) 재시도: 관리자 수동만(자동 재시도 없음), 수집 1건당 추출 시도 총 3회. 재시도 가능 = timeout·rate_limit·upstream_error·network_error·관문 차단 사유·save_failed·expired·invalid_structure·no_items, auth_error는 불가(키를 고친 뒤 허용). (2) `PROCESSING` 10분 초과 → `FAILED`·사유 `expired`(재시도 가능, 1회 최대 약 2×125초 기준). (3) 비용 한도: KST 달력 월 `AI_MONTHLY_BUDGET_USD`($5), 호출 전 이미지 수 기준 최대 예상비용 예약 → 실제 토큰으로 정산, 초과면 새 추출 거부, 관리자 우회 없음(한도 변경은 환경변수·재배포). (4) 청소: 관리자 API "정리 실행"(수동, 여러 번 실행해도 같은 결과), 자동 실행은 배포 단계에서 검토. claude-main: 보관 기한 삭제 뒤 `content`는 410(객체 누락 404와 구분), `UPLOADED` 이후 취소·반려는 T16. 구현 전 codex-main 사전 테스트 전략(8.1 — 경계 조건이 많음).
  - 사전 테스트 전략(2026-12-21 codex-main, [원문](../.codex-out/T14-test-plan.md)). 전략 중 발견: cancel이 `UPLOADED`만 막아 `PROCESSING`·`PENDING_REVIEW`·`FAILED` 수집의 객체를 상태 변경 없이 전부 삭제(T13 상태 확장 회귀, 배포 전) → 핫픽스 PR #31 병합(2026-12-21): cancel 허용 UPLOADING·CANCELLED, finalize 허용 UPLOADING·UPLOADED, 나머지 409·Storage 0회. codex-main 독립 리뷰 재리뷰 2 통과, 원문 [codex](../.codex-out/T13-cancel-guard-review.md).
  - claude-main 확정(전략의 확인 필요 항목). T14a: 시도 횟수는 관문을 통과해 외부 호출까지 간 시도만 센다(전송 전 차단은 차감 없음). 관문 차단 사유로 FAILED면 재시도가 아니라 **되돌리기**(FAILED→UPLOADED, 횟수 차감 없음 — 가림을 고친 뒤 다시 시작), 그 밖의 재시도 가능 사유는 FAILED→PROCESSING. auth_error는 실패 때 쓴 키의 지문(sha256 앞부분, 키 자체는 저장 금지)과 현재 키 지문이 다를 때만 재시도 허용. 만료 판정은 워커 없이 그 수집의 조회·시작·재시도 요청과 T14b 정리 실행에서 조건부 갱신으로(10분 **초과**만, 정확히 10분은 유지), 만료 뒤 늦은 원래 요청은 시도 식별자 불일치로 결과 저장 거부. 비용: 금액은 micro-USD 정수·올림, 모델 단가는 코드 상수(gpt-6-luna·gpt-6.1-terra 2026-12-21 Pricing), 단가 없는 모델·예산 미설정·0 이하·잘못된 값이면 실호출 거부(503 `AI_UNAVAILABLE`, 무제한 금지), 예약·정산 귀속 월 = 시도 시작 시각의 KST 월(대체 호출 포함), 결과 불명·만료 시도의 예약은 해제하지 않고 사용으로 본다(보수적). 외부 호출 중에는 DB 연결을 쥐지 않는다(전이 커밋 → 연결 반납 → 호출 → 새 연결로 저장). 배포 프록시 시간 제한은 확인 필요(배포 단계). T14b: UPLOADING 만료는 `CANCELLED`(취소자 없음·사유 expired, 해시 해제는 취소와 같게), 24시간도 **초과**만, 취소된 수집은 나이와 무관하게 세 prefix 전부, 정리 응답은 만료 수집 수·삭제 객체 수·실패 수·`has_more`, 실행당 처리 한도(객체 500)와 다시 실행하면 이어서.
  - T14a 확인 메모(2026-12-21, claude-2 구현, 브랜치 `feat/T14a-extraction-recovery` ebd3b9b): migration `20261222090000_t14a_extraction_recovery`(`extraction_attempts` 시도·`ai_budget_months` KST 월 원장·`ai_usage_logs` 호출별 예약/정산, `collections.current_attempt_id` 복합 지연 FK, 전이 트리거 교체·열 권한·RLS), `POST .../extraction/retry`·`/revert`(본문 `attempt_id` 필수, 잠금 직후 현재 시도와 대조 — 다르면 409 `attempt_mismatch`), `GET /admin/ai-usage` → [계약](api/contract.md) 5.8절, [스키마](db/schema.md) 5.4절. claude-main 추가 결정: 송신 후 usage 없는 4xx·5xx는 예약액을 사용 처리(실제 과금 여부 확인 필요), 외부 미송신(`called=false`) 시도의 예약은 만료 때 해제, 귀속 월은 앱 시각(`service.clock`)으로 계산, 시작·재시도는 AI 설정 확인(503)이 존재·상태 확인보다 먼저, 수집 목록 GET은 만료 판정 없음, 예상 토큰 상수(기본 4000+이미지당 4000/출력 16000)는 T20 실측으로 조정. CI 수동 실행 run 50743990513 4잡 성공·api-db 2221 passed, 로컬(Windows) ruff·pyright·pytest 684 passed·웹 typecheck·lint·test 523·contract:check.
  - T14a QA: **듀얼 리뷰**(DB 변경·비용 계산이라 TASKS의 독립 리뷰에서 상향). 1차 codex-main **반영 보류** S1(같은 실패에 대한 동시 재시도가 두 번 송신)·S2 2(조회 스냅샷, 대체 호출 승인과 만료 경합), claude-review S3 2(미송신 시도 예약 잔존, 상태 메모) → d54a535·73ade28 수정. 재리뷰 1: claude-review 통과, codex-main S1 보류 해제·새 S2(되돌리기 응답에 직후 새 시도가 섞임) → ebd3b9b. 재리뷰 2: codex-main 통과. 원문 [codex](../.codex-out/T14a-review.md), [claude-review](../.claude-out/T14a-review.md). 미확인: 실제 OpenAI 재시도·대체 호출, 4xx·5xx 실제 과금, 배포 프록시 시간 제한(최대 약 2×125초), 로컬 DB 테스트. 넘김: T14b 청소(`expire_stale(conn, None)` 사용), T16 웹은 재시도·되돌리기 때 `current_attempt_id`를 보내야 함.
  - T14b 인계 메모(2026-12-21, claude-main → codex-main): PM은 codex-main(권한 대행, CLAUDE.md "codex-main 권한 대행"). 시작점 = 최신 main(T14a PR #32, 역할 변경 PR #33, 회고 규칙 PR #34, T14a 회고 반영 뒤). 남은 일 = 위 "claude-main 확정"의 T14b 항목(UPLOADING 24시간 **초과** 만료 → `CANCELLED`·사유 expired, 취소 수집 세 prefix 삭제, 관리자 정리 실행 API·응답 필드·실행당 객체 500·이어서 실행, 보관 기한 뒤 `content` 410)과 `expire_stale(conn, None)`으로 PROCESSING 만료 함께 처리. 완료 시 [WORKFLOW 3.1절](WORKFLOW.md)에 따라 T14b 회고·필요한 ADR 작성 후 T14 체크. 리뷰는 codex-review·claude-review(조율자는 리뷰 금지). 환경: `apps/api/.env`는 Git 밖(사용자가 PC별 동기화), 로컬 `AI_PROVIDER=mock`, 실호출은 사용자 승인. 포트 codex-main 3005/8005. 미확인: 배포 프록시 시간 제한, macOS 포트, 로컬 DB 테스트(Docker 있는 PC면 실행 가능).
  - T14b 구현·검증 완료(2026-12-21, 조율 codex-main, 구현 claude-2, [PR #37](https://github.com/Ddoobyddooby/ddooby-mart/pull/37)). 기준 main `cbea4ef`, 구현 `f3c3cde`, 수정 `87671f5`. [API 계약 5.9](api/contract.md)·[스키마 5.5](db/schema.md). 체크는 구현·검증 기준이며 병합·배포는 별도 승인 대상이다.
  - 듀얼 1차 [codex-review](../.codex-out/T14b-review.md) S2 2건 반영 보류·S3 1건, [claude-review](../.claude-out/T14b-review.md) S3 2건. 시각·삭제 결과·목록 종료 검증 강화, 잠금 조건 문서화, 기한 재확인 회귀 추가. 재리뷰 1 양쪽 통과·보류 해제. [수정 CI](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/50815451428) 4잡 성공, api-db 2288 passed, 로컬 pnpm check 웹 523건 통과.
  - 후속 T16·T17은 검수 완료 시각과 기한 설정, 가림 변경 제한과 잠금 경합을 확인한다. R01은 호스팅 Storage 응답·전용 버킷·대량 처리 시간·자동 실행 여부를 검토한다. 운영 객체 삭제와 실제 AI 호출은 하지 않았다.
  - T13 넘김: FAILED 재시도·되돌리기(관문 차단 사유 재시도, ai_ready 확인과 전이 사이 가림 해제 경쟁 포함), `PROCESSING` 고착 만료, 비용 예약, 외부 호출 중 HTTP 요청 시간·DB 연결 점유와 배포 프록시 시간 제한([계약](api/contract.md) 5.7.6).
  - T12 넘김([계약](api/contract.md) 5.6.6·5.6.8): `originals_delete_after` 뒤 영수증은 가린 본(`redacted/`)만 남기고, 전단지·가격표 가린 본은 원본·보기용 사본과 함께 삭제. 가린 본 없이 끝난 영수증은 이미지가 남지 않음(의도). 고아 규칙 (2)·취소 prefix 삭제에 `redacted/` 포함(교체·해제 뒤 옛 가린 본 삭제 실패, COMMIT 결과 불명으로 보존된 객체 포함).
  - T11 넘김(청소, [계약](api/contract.md) 5.5.5·5.5.7): (1) UPLOADING 24시간 초과 수집 만료·객체 삭제 (2) DB 현재 경로가 아닌 버킷 객체는 만든 지 24시간 뒤 삭제(서명 수명 2시간 + 여유 — 취소 뒤 옛 서명 URL로 늦게 올라온 객체 포함) (3) 취소된 수집 객체 삭제 (4) `originals_delete_after`(검수 완료 + 30일) 지나면 원본·보기용 파생본 삭제(영수증은 T12 가린 본만 남김), 행은 남겨 sha256 중복 판정 유지 (5) 삭제 뒤 content 응답(지금 404, 410 여부 판단).

- [x] **T15** claude-2 — 바코드·문자열·속성 기반 추천, 충돌 보류
  - [개발 회고](learning/T15-product-matching.md) · [ADR-0008](adr/0008-matching-recommendation.md)
  - 선행: T07,T13; 담당 경로 후보: `product matching`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 오매칭.
  - 2026-12-22 PM claude-main(사용자가 claude-main 탭에서 요청), 구현 claude-2, 브랜치 `feat/T15-product-matching`.
  - 결정(2026-12-22 사용자): (1) **규칙 기반만**(AI 호출 없음, 비용 0, 같은 입력이면 같은 결과). (2) **확실할 때만 미리 선택** — 그 밖은 후보 목록만, 확정은 T16 관리자(BR-005). (3) **충돌 보류**로 표시: 바코드 상품과 추출 이름·규격 불일치, 규격이 다른 후보만 있음, 비활성 상품에만 일치. 원산지·등급만 다른 동점 후보는 보류로 표시하지 않는다(1순위가 하나가 아니므로 미리 선택도 하지 않음). (4) 확정 매칭의 학습(마트별 상품 라벨·별칭 등록)은 **T17 공개 때** — T15는 기존 바코드·라벨·별칭을 읽기만 한다.
  - claude-main 확정: 저장 없이 조회 때 계산하는 `GET /admin/collections/{id}/matches`(수집 `PENDING_REVIEW`만, 그 밖 409), migration 없음. 신호 순서 = 바코드(GTIN, 형식 오류·매장 내 번호는 신호에서 제외) → 그 수집 마트의 `store_label` 키 일치 → 상품 이름·별칭 키 일치 → 이름 키 부분 일치(strpos, 기존 상품 검색과 같은 `app.product_text_key`). `pg_trgm`은 쓰지 않는다(한글 처리 로캘 의존 확인 필요, 유사 검색은 T22에서 재검토). 미리 선택 조건 = 1순위가 바코드 또는 마트 라벨 일치, 규격(환산 총량·입수) 일치가 **확인됨**, 실효 활성, 1순위 상품이 하나, 보류 아님. 항목당 후보 최대 5개, 순서는 결정적(동률은 id). 조회는 한 스냅샷, 쿼리 수는 품목 수에 비례하지 않게. QA: TASKS대로 codex-review 독립 리뷰(오매칭), 사전 테스트 전략은 생략(DB 변경 없음·읽기 전용 — 리뷰에서 경계 사례 대조).
  - 확인 메모(2026-12-22, claude-2 구현, 브랜치 `feat/T15-product-matching` 291715d): 새 모듈 `modules/matching`(`rules.py` 순수 판정·`repository.py` 신호 UNION·`service.py` REPEATABLE READ 한 스냅샷, SELECT 4회), `GET /admin/collections/{id}/matches`(409 `not_reviewable`) → [계약](api/contract.md) 5.10절. migration 없음. 리뷰 반영으로 추가된 미리 선택 조건: 근거 필드(규격 3필드·대조 상품명·1순위 바코드)에 `uncertain_fields` 표시 없음, 다른 활성 상품의 같은 마트 실효 활성 라벨 + 규격 MATCH 없음(있으면 `CANDIDATES`, claude-main 결정 — 보류로 넓히지 않음). 규격은 축별(환산 수량·입수) 비교: 확실한 축이 다르면 MISMATCH, 불확실 축만 다르면 UNKNOWN, 빈 값·비교 불가 단위는 UNKNOWN. CI 수동 실행 run 50946320581 4잡 성공·api-db 2359 passed·skip 0, 로컬(Windows) ruff·pyright·pytest 784 passed(DB 테스트는 CI로만)·순수 65건·contract:check.
  - QA: codex-review 독립 리뷰(오매칭). 1차 **반영 보류** S1(불확실 표시 무시 미리 선택)·S2(경쟁 마트 라벨) → 37f57fe. 재리뷰 1: 보류 해제, 새 S2(규격 일괄 UNKNOWN이 확실한 불일치를 가림) → 291715d. 재리뷰 2 **통과**. 원문 [codex-review](../.codex-out/T15-review.md). 미확인: 실제 자료 추천 정확도(T20), 대량 카탈로그 성능, 로컬 DB 테스트. 넘김: T16(세트 A, claude-2) 화면은 `decision`·`hold_reasons`·`spec`·`barcode_excluded` 표시와 확정, 구현 전 codex-design 시안·사용자 선택 필요. T17 확정 매칭을 마트 라벨·별칭으로 저장. T22 짧은 품목명 부분 일치 정밀도·조회 비용·이름 키 인덱스·유사 검색.

- [x] **T16** claude-2 — 원본 대조·수정·보류·반려·부분 승인 UI
  - [개발 회고](learning/T16-review-screen.md) · [ADR-0010](adr/0010-review-confirmation.md)
  - 선행: T11,T13,T15; 담당 경로 후보: `web/admin/reviews`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 검수 UX.
  - 2026-12-22 PM claude-main(세트 A), 구현 claude-2(TASKS 표기 claude-1에서 세트 구성으로 변경), 리뷰 codex-review.
  - 디자인 요청(2026-12-22, codex-design): `/admin/collections/[id]` 검수 화면 데스크톱 1440×900 시안 2안 — A 좌우 분할(이미지 뷰어 | 품목 표), B 품목 하나씩(현재 품목 카드 + 이전/다음) — 와 상태 화면(추출 실패: 다시 추출 n/3·가림 수정으로 되돌리기, 처리 중). 담을 정보: 수집 머리(유형·마트·상태·모델·문서 추출 원문), 이미지 1~10장 뷰어(품목 근거 이미지로 이동, 영수증은 가린 본), 품목 필터(미리 선택·후보·보류·매칭 없음·검수 오류), 품목 값과 불확실·검수 오류 표시, T15 매칭 추천(판정 배지·보류 사유·바코드 제외 사유·후보 5개의 신호·규격), 후보 선택·상품 검색·값 수정·새 상품 등록·항목별 보류/반려, 부분 승인 동작 막대(승인=공개 여부는 T17). 산출물 `.codex-out/T16-design/`·`.codex-out/T16-image.md`, 가상 데이터만. 다음: 사용자 시안 선택 → T16 API·UI 범위 확정(후보 상태 변경 API가 T16인지 T17인지 포함) → claude-2 구현.
  - 결정(2026-12-22 사용자): 시안 **A안 좌우 분할**(왼쪽 근거 이미지 고정 | 오른쪽 품목 표, 행 펼침 수정, 행 체크로 부분 승인). 시안·메모 [A-table.png](../.codex-out/T16-design/A-table.png)·[T16-image.md](../.codex-out/T16-image.md), 상태 화면 `failed.png`·`processing.png`.
  - claude-main 범위 확정(2026-12-22, [계약](api/contract.md) 5.7.6·5.8.6·5.10.5 넘김 표 기준): **T16** = 품목 값 수정, 관리자 상품 확정(추천 후보·검색·새 상품은 기존 `POST /admin/products` 뒤 선택), 품목 보류·반려·되돌리기, 부분·일괄 **승인(=검수 확정, 공개 아님 — BR-005)**, 수집 반려, 처리 기록 `review_logs`, `collection_items.status` 확장, 추출 실패·처리 중 화면(재시도·되돌리기는 기존 API, `current_attempt_id` 전달). **T17** = 승인 품목 공개(`price_records` 생성), 학습(마트 라벨·별칭), 수집↔가격 출처 연결, `review_completed_at`, 승인 즉시 공개 여부. 계약은 5.12절, ADR은 0010부터.
  - QA: DB 변경·상태 전이라 codex-review 독립 리뷰 + 세트 B가 비면 claude-review 듀얼 검증(CLAUDE.md 듀얼 기준).
  - 확인(2026-12-22 claude-main): 추출 시작 버튼은 T16(계약 5.8.6). 승인은 요청이 관리자가 본 `{item_id, version, product_id}`를 싣고 한 트랜잭션에서 확정 → 승인(codex 권고 채택, ADR-0010). 수집 반려는 되돌릴 수 없고 이미지 중복 해시를 푼다(claude-2 결정, 두 리뷰어 타당). API·관리자 웹 동시 배포 필요(품목 status 4값).
  - QA: 사용자 결정으로 **듀얼 리뷰**. codex-review 1차 **반영 보류** S1-1(옛 추천을 새 버전으로 확정)·S1-2(바뀐 품목 체크 승계)·S2(승인 중 비활성화 422)·S3(계약 REJECTED) / claude-review 1차 지적 S2-1(불확실 품목 모두 선택)·S3 4건 → bba8954·2f221f2(이력 seq) → 재리뷰 1 **둘 다 통과**, 보류 해제. 원문 [codex](../.codex-out/T16-review.md)·[claude](../.codex-out/T16-review-claude.md). CI run 50988599784 4잡 통과(api-db 2582). 미확인: 실제 로그인·API와 이어진 화면, 500건 성능, 스크린리더, 동시 부하·교착 재현.

- [x] **T17** claude-2 — 개별/일괄 공개, 승인 조건·트랜잭션·멱등성 검증
  - 선행: T14,T15,T16; 담당 경로 후보: `review and pricing API/UI`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - [개발 회고](learning/T17-publish.md) · [ADR-0011 공개 판정](adr/0011-published-item.md) · [ADR-0012 원본 보관 기한](adr/0012-review-retention.md)
  - 2026-12-22 사용자 추가 결정 — 기간을 모르는 행사가 품목은 계속 공개를 막는다(BR-004, 계약 5.7.4). Claude 사용량 절약을 위해 리뷰 수정·회고 초안은 codex-main, 재리뷰는 양측 지적을 포함해 codex-review 단독으로 진행한다. PM·병합은 claude-main이 맡는다.
  - 구현 152d878·a491ec1·0f90ce7. [codex-review](../.codex-out/T17-review.md) S1 직접 입력 가격 재사용으로 반영 보류, S2 조건 설명 불일치. [claude-review](../.codex-out/T17-review-claude.md) S2 두 건·S3 다섯 건. 3bae802 수정 후 재리뷰 1 통과, 보류 해제.
  - 검증 — [CI 4잡 성공](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/51008872593), DB 포함 API 2,630건 통과, 경고 17건. Windows pnpm check 웹 568건 통과. 로컬 API 내보내기 4건 실패(SystemRoot 누락), DB 로컬·브라우저·배포 미검증.
  - 후속 — T20에서 라벨 신호 제외 후 추천 변화·날짜 오독을 관찰하고 T20·R01에서 500건 공개와 프록시 15초 한도를 실측한다. COMPLETED 상태 때문에 API·웹 동시 배포가 필요하다.
  - 넘김(T10): 공개·일괄 공개 등 새 레코드를 만드는 관리자 POST의 idempotency를 정한다. 기본은 T08과 같은 본문 `idempotency_key`([계약](api/contract.md) 7절).
  - 넘김(T16, [계약](api/contract.md) 5.12.6): 반려 수집의 보관 기한 설정과 **기존 REJECTED 수집 소급**(개인정보 원본 무기한 보관 위험, 두 리뷰어 공통), 공개 뒤 품목 잠금, 승인 즉시 공개 여부(사용자 결정), 마트 라벨·별칭 학습, `review_completed_at`, 수집↔가격 출처 연결.
  - 2026-12-22 PM claude-main(세트 A), 구현 claude-2, 초기 듀얼 리뷰 codex-review·claude-review(가격 공개 무결성·DB 변경).
  - 결정(2026-12-22 사용자): (1) **공개 버튼 따로** — 승인(검수 확정)과 공개를 나눈다. 승인 품목을 수집 단위 일괄 또는 품목별로 공개, 공개 전에는 되돌리기 가능, 공개 뒤에는 정정·철회 이력으로만(BR-008). (2) **모두 처리해야 검수 완료** — 승인 품목은 먼저 공개할 수 있지만 대기·보류 품목이 남으면 수집은 열린 상태. "남은 품목 반려하고 완료" 동작 제공. 완료 때 `review_completed_at`과 보관 기한(+30일) 기록. (3) **반려 수집 원본도 반려 후 30일**에 지운다(T14b 정리 그대로), 기존 `REJECTED` 수집 소급. (4) **마트 라벨만 자동 학습** — 공개한 품목의 마트 내 이름 → 확정 상품을 그 마트 라벨로 저장, 전체 별칭은 자동 저장하지 않는다.
  - claude-main 확인: 공개 POST 멱등성은 T10 기본(본문 `idempotency_key`, 계약 7절). 화면은 T16 검수 화면에 공개 동작을 더하는 정도라 별도 시안 요청은 생략(필요하면 구현 중 claude-main이 판단). 계약은 5.13절, ADR은 0011부터.

- [x] **T18** claude-1 — adapter/mock, 수동 수집·기준일·장애 처리
  - 배정(2026-12-22 사용자) — PM codex-main, 구현 claude-1, 독립 리뷰 claude-review. T15와 별도 작업 트리에서 진행하며 매칭 모듈은 변경하지 않는다.
  - 검증 범위(F-06·BR-010) — 관리자 수동 수집·권한 거부, 출처별 기준일·범위, 중복 수집, 장애 시 기존 기준일 유지와 저장값이 없는 경우, 지역 실판매가 통계 분리. 공식 API 권한·이용 조건과 실호출 결과는 모의 검증과 구분한다.
  - 선행: Q01; 담당 경로 후보: `integrations/kamis,kca,reference`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 참고 가격 분리.
  - 사용자 결정(2026-12-22) — T18은 모의 통신과 DB 검증 범위로 완료한다. [PR #39](https://github.com/Ddoobyddooby/ddooby-mart/pull/39) · [수정 후 CI 4잡 성공, API 2,457건](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/50948156323). T19와 Q02는 실키 없이 진행하며 Q02의 외부 장애는 모의 응답으로 검증한다.
  - 완료 · [개발 회고](learning/T18-reference-prices.md) · [ADR-0009](adr/0009-reference-prices.md) · 구현 d668463 · [CI](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/50944928004)
  - 검증 · DB 공통 계약 실패 2건 → 1b01c88 수정 → [CI 4잡 통과·API 2,445건](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/50946310752). [독립 리뷰](../.claude-out/T18-review.md) S3 세 건 → 32ac7c8 수정. 재리뷰 1의 DNS·헤더 대기 설명 지적은 0561fd4에서 정정했다. 재리뷰 2 통과, 반영 보류 없음. 실제 기관 권한과 실응답은 미확인이다. 전체 실행 상한 검증은 T38·R01 담당에게 넘긴다.
  - PM 기술 판단(2026-12-22) — 출처 품목과 관측값은 reference_items·reference_prices에 분리한다. T18은 관리자 수동 수집·조회와 source_sync_logs를 담당한다. 품목 오연결을 피하기 위해 자동 매칭은 하지 않는다. T27에서 상품 연결 기준과 PLAN의 상품별 공개 참고 시세 조회를 다룬다.
  - 원 조사 단위와 관측일·범위를 유지한다. REFERENCE_PROVIDER 기본값은 disabled로 두고 mock과 live 데이터를 구분한다. 외부 장애나 불명확한 응답이 기존 관측값을 덮어쓰지 않도록 검증한다.
  - 명세 근거 — [참가격 Swagger](https://www.data.go.kr/data/15158701/openapi.do)의 getProductPriceInfoSvc와 goodPriceVO, [KAMIS 부류별](https://www.kamis.or.kr/customer/reference/openapi_list.do?action=detail&boardno=1)·[최근 조사일](https://www.kamis.or.kr/customer/reference/openapi_list.do?action=detail&boardno=6). 실제 계정 권한·실응답은 T18-F에서 확인한다.

- [ ] **T18-F** — 참가격·KAMIS 승인 및 실제 API 통신 검증
  - 선행: T18. T27의 공공 참고 시세를 만들기 전에 두 기관 모두 검증한다(2026-12-25 사용자 결정. 2026-12-22의 "T27 착수 전"을 바꿔 가격 이력은 먼저 만든다). 사용자 승인·키 발급 후 개발팀이 격리 환경에서 수행한다.
  - [계약 5.11.5](api/contract.md)의 이용 조건·출처 표시·호출 한도·승인 상태를 확인한다. 키는 서버에만 설정하고 요청 URL·비밀값·민감한 원문을 기록하지 않는다.
  - 출처별 HTTPS 실호출로 인증·정상 응답을 확인하고 품목·가격·단위·할인·조사일·범위를 저장값과 관리자 조회값까지 대조한다. 실제 응답과 계약 차이를 수정하고 재검증한다.
  - 완료 기준: 두 출처의 실행 근거와 결과, 장애 시 기존 기준일 보존·지역 가격 분리 회귀, QA·회고·관련 ADR을 연결한다. 모의 응답으로 실통신을 대체하지 않는다.

- [x] **T19** claude-1/2 — AI 사용량·비용·실패 내역·대시보드 및 예산 제한
  - 선행: T14,T17,T18; 담당 경로 후보: `admin usage/logs, api jobs`
  - 2026-12-23 PM claude-main(세트 A) · API claude-2 · 화면 claude-1. [계약 5.15](api/contract.md)
  - 결정(2026-12-23 사용자): (1) 운영 이력은 **검수 이력 조회만**. 모든 관리자 작업 기록은 만들지 않는다. (2) 공공데이터는 **상태 조회만**. 수집 실행 버튼은 T18-F에서 실제 연결을 확인한 뒤 더한다.
  - claude-main 확정: DB 구조 변경 없음. 예산 제한은 T14a의 예약 원장을 그대로 쓰고 관리자 홈에 요약, `/admin/operations`에 상세, 수집 상세에 검수 이력을 둔다. 한 영역의 조회 실패가 다른 영역을 가리지 않는다.
  - [개발 회고](learning/T19-operations.md) · [PR #50](https://github.com/Ddoobyddooby/ddooby-mart/pull/50). 새 ADR 없음(기존 원장을 읽기만 한다)
  - QA · codex-review 사용 한도로 [claude-review 대행](../.claude-out/T19-review.md). 반영 보류 없음, S3 3건 → c6641df·de76f72 수정 → 재리뷰 1 **통과**. aac7d1f CI 4잡 성공.
  - 미확인 · 실제 OpenAI 정산과 공공 API 자료, 실제 API로 본 한도 표시, 운영 규모의 조회 시간, Safari·실기기·스크린리더.
  - 넘김 · 수집 실행 버튼 T18-F, 알림 T38, 조회 시간 R01.
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 비용/로그 검토.

- [ ] **T20** 개발팀 — 권한 확보·마스킹된 Golden Dataset, 정답·모델 평가/비용 기록
  - 선행: T13,T15; 담당 경로 후보: `tests/ai-evaluation`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 평가 독립 검토.
  - 2026-12-31 PC 이동 인계 · claude-main(기존 PC) → claude-main(다른 PC), 기준 main `ac31e6a`. [인계](HANDOFF.md)
  - 2026-12-22 PM claude-main(세트 A) · 구현 claude-2 · 리뷰 codex-review. [인계](HANDOFF.md)
  - 결정(2026-12-22 사용자): (1) 유형별 **1장씩 3장 시험 → 결과를 본 뒤 5장씩 15장**. 주변 마트가 2~3곳이라 60장 목표는 줄인다. (2) 평가용 사본만 Git 밖 로컬 폴더에 두고 저장소에는 코드와 점수만, 30일 보관의 예외 → SPEC 6절. (3) 정답은 사용자가 사진을 보고 직접 입력한다. AI 결과로 초안을 만들지 않고, 사진을 Claude·Codex 탭에 보이지 않는다. (4) 15장까지 `gpt-6-luna`·`gpt-6.1-terra` 각 1회 실호출 승인, 누적 상한 $1.5, 월 한도 $5 유지. (5) 구현 claude-2, 리뷰 codex-review. 합격 기준은 결과를 본 뒤 사용자가 정한다.
  - claude-main 범위: 1단계 추출 평가 도구(내보내기·정답 확인·실행·채점), 2단계 3장 시험, 3단계 15장 평가와 상품 매칭(라벨 신호 제외 비교)·날짜 오독·예상 토큰 상수 조정, 별도로 500건 일괄 공개 시간 실측.
  - 1단계 도구 확인 메모(2026-12-22): 구현 ee745d1 → d926bc4(PM 확인 3건) → 246d85c(리뷰 12건) → 1b4bc43(S3·안내 문구). [사용법](DEVELOPMENT.md) "추출 평가" 절. 실호출은 `--real`일 때만, 같은 사진·모델은 1회, 유형별·모델별 1장(추정 최대 합계 $0.2904). 5장으로 올리려면 사용자가 3장 결과를 본 뒤 `STAGE_LIMIT_PER_TYPE`을 별도 커밋으로 바꾼다.
  - 1단계 QA: [codex-review](../.codex-out/T20-review.md) 1차 **반영 보류**(S1 10건·S2 2건) → 246d85c. codex-review가 5시간 사용 한도로 멈춰 [claude-review 대행](../.claude-out/T20-review.md) 재리뷰 1 **통과, 보류 해제**. S3 1건은 1b4bc43에서 수정, claude-main이 diff 확인. CI 246d85c 4잡 성공.
  - 남는 위험(1단계): 예약액은 추정치라 실제 비용이 넘을 수 있다(넘으면 그대로 기록하고 이후 전송 차단). 평가 비용은 앱 월 원장에 합산되지 않아 실호출 전에 사용자가 OpenAI 대시보드의 이번 달 사용액을 확인한다. 평가 폴더를 예전 사본으로 되돌리면 다시 전송될 수 있다. 장부와 사례를 함께 고의로 위조하는 경우는 막지 않는다.
  - 미확인(1단계): 실제 사진·정답·실호출·실비, Windows의 잠금·권한.
  - 확인 필요: 전단지·가격표를 찍을 마트의 사용 허락(사용자). 15장은 표본이 작아 모델 간 작은 점수 차이로 우열을 단정하지 않는다.

- [ ] **Q02** codex-main — AI·보안·공개·수집 실패 독립 검증 및 판정
  - 선행: T11,T12,T13,T14,T15,T16,T17,T18,T19,T20; 담당 경로 후보: `.codex-out/Q02-review.md`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 필수 게이트.

## v0.3 — 최초 MVP

- [x] **T21** claude-1 — 홈·지역·카테고리·하단 메뉴·최근 조회
  - 선행: Q01; 담당 경로 후보: `web consumer layout/home`
  - 2026-12-22 · [세트 B 인계](HANDOFF.md). 사용자 착수 지시. PM codex-main, 디자인 codex-design, 구현 claude-1, 리뷰 claude-review. Q01과 Q01-F 완료. T18-F는 T27 전까지 별도 진행한다. Q02 판정은 별도로 유지한다.
  - 시안 요청 · [T02 채택안 B](design/T02-home/README.md)를 기준으로 가격 목록 중심 안과 할인 조건·출처를 강조한 안을 비교한다. 모바일 390×844, 지역 선택·미지원·빈 상태와 데스크톱 예시를 포함한다. 사용자 선택 전 제품 연결 금지.
  - 후보 · [두 안 비교](../assets/T21-home-src/compare.png) · [원본 목록과 출처](../.codex-out/T21-image.md). A는 단위가격과 최근 조회를 한 화면에, B는 조건·기간과 출처를 두 줄로 배치한다. 합성 예시로 확인한 화면이며 실기기·API 연결 검증은 남아 있다.
  - 사용자 선택(2026-12-22) · [B안](../assets/T21-home-src/B.png)과 [전체 보기](../assets/T21-home-src/B-full.png). 구매 조건과 행사 기간 아래 출처를 별도 줄로 둔다. 최근 조회는 스크롤로 이어진다. 데스크톱도 B의 정보 배치를 따른다. 시안의 합성 상품이나 가격은 제품에 연결하지 않는다.
  - 연결 계획 · F-01, SPEC 5절, PLAN 3.2·4절. 기존 공개 `/api/v1/regions`와 `/api/v1/categories`를 사용한다. 시드의 기본 지역은 `dasan-jigeum`이다. 매개변수가 없을 때의 기본값과 명시적으로 미지원인 지역을 구분한다. 지역 변경 뒤 이전 지역 가격이 남지 않아야 한다.
  - 계약 검토 · 현재 홈은 T02 예시 데이터다. 오늘 특가는 공개 가능한 활성 행사만 읽도록 구현 전에 공개 조회 계약과 T26 재사용 범위를 확정한다. 마트·규격·기간·출처·조건을 표시하고 종료·철회·미검수 가격과 공공 시세를 제외한다. 서버 근거 없는 비교율이나 가상 가격은 표시하지 않는다.
  - 범위 · 홈 검색·카테고리와 하단 5개 탭의 이동 및 선택 상태를 검증한다. 검색 결과는 T22, 상품 상세는 T23, 할인·마트 목록은 T26에서 완성한다. 최근 조회는 IndexedDB에서 읽고, 상세 조회 기록과의 연결을 T23과 맞춘다. 저장소 이용 불가·빈 목록·조회 실패를 구분한다.
  - 검증 계획 · 지역 전환 중 늦은 응답, 행사 종료 경계, 긴 상품명·단위·조건, 모바일 하단 고정 탭과 키보드 초점, 로딩·실패·재시도, 관리자 경로 회귀를 확인한다. 소비자 CSP는 T11 인계와 함께 검토한다.
  - 인계(2026-12-23) · PM codex-main → claude-main. 사용자 요청. codex-main이 사용량 한도로 반복해서 멈췄다. 인수 시점 구현 bca671e, 재리뷰 통과, 문서 마감 전. [인계](HANDOFF.md)
  - [개발 회고](learning/T21-consumer-home.md) · [ADR-0013 공개 행사 가격](adr/0013-consumer-offers.md) · [계약 5.14](api/contract.md)
  - 구현 · 7d20082·4bfb5d7·06fa4f9 → 781294c·133e061 → bca671e. [PR #48](https://github.com/Ddoobyddooby/ddooby-mart/pull/48), 시안 [PR #47](https://github.com/Ddoobyddooby/ddooby-mart/pull/47).
  - QA · 듀얼. [codex-review](../.codex-out/T21-review.md) 1차 **반영 보류**(S1 2건·S2 5건) → 재리뷰 1 해제, 새 S2 1건 → 재리뷰 2 **통과**. [claude-review](../.claude-out/T21-review.md) 1차 S3 1건 → 재리뷰 1·2 **통과**. 마지막 단가 수정은 [별도 세션](../.claude-out/T21-unit-independent.md)도 통과.
  - 검증 · 133e061 CI 4잡 성공(API 2,648건). bca671e 웹 639건·운영 빌드·Chrome 합성 13건 통과. 병합 전 최신 CI는 PR #48에서 확인한다.
  - B안과 다른 점 · 카테고리는 공개 목록 8종을 모두 보여 준다. 상품 그림은 카테고리 그림을 쓴다. 조건이 있으면 출처 위에 한 줄을 더한다.
  - 미확인 · 실기기·Safari·스크린리더, 실제 BFCache 복원, 로그인한 관리자 화면 회귀, 실제 데이터 규모의 응답 시간.
  - 넘김 · T22 검색 결과, T23 상품 상세와 직접 방문 기록, T26 행사 단위 조회와 기간 한쪽이 열린 가격의 문구, T28 오프라인(소비자 화면이 동적 렌더·no-store), R01 응답 시간. 새 웹은 `display_until`을 쓰므로 API를 먼저 또는 함께 배포한다.
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: UX 검증.

- [x] **T22** claude-1/2 — 검색/필터/빈 상태 및 상품 조회
  - 선행: T21,T07; 담당 경로 후보: `search UI/API`
  - 2026-12-23 PM claude-main · API claude-2 · 화면 claude-1 · 리뷰 claude-review(사용자 지정). [계약 5.16](api/contract.md)
  - 결정(2026-12-23 사용자): (1) 목록에는 지역 **일반가 최저와 마트 수**를 보이고 행사가 있으면 "행사 중"을 표시한다. (2) 최근 가격이 없는 상품은 "최근 가격 없음"으로 **뒤쪽에** 보인다. (3) 별도 시안 없이 **홈 B안 스타일**로 구현하고 완성 캡처로 확인받는다. (4) 리뷰는 당분간 claude-review에 맡긴다.
  - claude-main 확정: 오타 허용 검색과 DB 구조 변경 없음. 바코드 숫자를 입력하면 같은 검색창에서 찾는다. 카메라 스캔은 T24, 가격 비교 상세는 T23.
  - [개발 회고](learning/T22-product-search.md) · [ADR-0014 상품 검색](adr/0014-product-search.md) · [PR #51](https://github.com/Ddoobyddooby/ddooby-mart/pull/51)
  - QA · [claude-review](../.claude-out/T22-review.md) 반영 보류 없음, S2 2건·S3 5건 → d6c36dc·c3d2b5e·68bd296·3203dc0 수정과 계약 보충 → 재리뷰 1 **통과**. 9677232 CI 4잡 성공.
  - 넘김 · T23 상세 화면의 뒤로 가기 확인과 테스트 보강 3건(회고 5절), R01 상품 1만 건·운영 응답 시간. 후속 후보: 390px 관리자 검수 표의 수정 칸 왼쪽 잘림(기존 문제인지 `확인 필요`).
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 계약 검증.

- [x] **T22-F** claude-1 — 최근 검색어
  - 선행: T26; 담당 경로 후보: `web search`
  - 사용자 요청(2026-12-25, T26 실기기 확인 중): 검색창에서 최근에 입력한 검색어 몇 개를 보여 주고, 누르면 검색창에 입력되며, 목록에서 지울 수 있다.
  - 2026-12-25 PM claude-main · 구현 claude-1 · 리뷰 claude-review.
  - 결정(2026-12-25 사용자, 추천대로): T27보다 먼저 만든다. 최대 8개, 누르면 바로 검색, 하나씩·모두 지우기. 목록은 이 기기에만 저장하고 서버로 보내지 않는다.
  - claude-main 확정: 검색창에서 직접 검색했거나 최근 검색어를 눌렀을 때만 기록한다. 링크·주소로 연 검색은 기록하지 않는다. 검색창이 비었거나 지금 검색어 그대로일 때 보이고, 다른 글자를 입력하는 동안은 숨긴다. API·DB 변경 없음.
  - 함께: T26 재리뷰 2 nit(멈춘 카메라 화면을 지우는 판단을 순수 함수로 빼서 테스트)
  - 완료 기준: 위 동작의 성공·실패 검증 기록, 미확인 항목 명시.
  - [개발 회고](learning/T22-F-recent-searches.md) · 새 ADR 없음 · [PR #56](https://github.com/Ddoobyddooby/ddooby-mart/pull/56)
  - QA · [claude-review](../.claude-out/T22-F-review.md) 1차 **통과**(S3 5건) → a298bbe → 재리뷰 1 **통과**. 반영 보류 없음. 웹 992건 통과. 실기기 사용자 확인 완료(2026-12-26). 미확인: iPhone·Safari, 스크린리더 낭독, bfcache.

- [x] **T23** codex-main·claude-1 — 동일/단위/유사 분리, 가격·조건·출처 표시
  - 선행: T22,T09,Q01-F; 담당 경로 후보: `product detail/prices API`
  - 2026-12-23 PM claude-main · 시안 codex-design · 리뷰 claude-review(사용자 지정). API codex-main(사용자 명시 요청, Claude 주간 사용량 92%) · 화면 claude-1. [계약 5.17](api/contract.md)
  - 결정(2026-12-23 사용자): (1) **시안 2개를 먼저** 만들고 고른 것을 구현한다. (2) 일반가, 행사가, 조건부 가격을 **종류별로 나눠** 마트 목록으로 보인다. (3) 7일이 지난 일반가는 통계에서 빼고 "지난 가격 · 재확인 필요"로 **따로 흐리게** 보인다. (4) 용량이 다른 상품과 비슷한 상품은 구역을 나눠 **단위가격이 싼 순 3개씩** 보이고 더 보기로 펼친다. 비슷한 상품에는 다른 속성을 적는다.
  - 시안 결정(2026-12-23 사용자): **B안**(휴대폰 탭 3개, PC 3열)에 **탭 건수**를 붙인다("행사·조건부 6"). [시안 기록](../.codex-out/T23-image.md). HTML 원본과 글꼴은 저장소에 넣지 않고 제작 PC의 `.codex-out/T23-design/`에 둔다.
  - claude-main 확정: 다른 상품 구역에는 현재 일반가가 있는 상품만 싣는다. 가격 이력·참고 시세는 T27, 온라인 검색 링크는 T28, 마트 상세와 지도는 T26.
  - [개발 회고](learning/T23-product-prices.md) · [ADR-0015 상품 상세 비교](adr/0015-product-price-comparison.md) · [PR #52](https://github.com/Ddoobyddooby/ddooby-mart/pull/52)
  - QA · [claude-review](../.claude-out/T23-review.md) 반영 보류 없음, S2 1건·S3 4건 → 8a900e9·7779290·28d2d8a 수정 → 재리뷰 1 **통과**. cbe5d6b CI 4잡 성공. Q01 넘김(시간대 없는 입력 거부, UTC·Asia/Seoul 대조, EXPLAIN)도 처리했고 인덱스는 추가하지 않았다.
  - 넘김 · R01 운영 규모와 DB 통계가 빈 상태의 검색·행사 목록 응답 시간. 후속 후보: 비슷한 상품의 상품 유형 차이 표시.
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 가격 신뢰성.
  - Q01 넘김(S2-2): 비교 모듈 어댑터의 시간대 계약을 명시하고 시간대 없는 관측·기록 기간·행사 기간 입력을 계산 경계에서 일관되게 거부, `TZ=UTC`·`TZ=Asia/Seoul`에서 같은 결과 검사. 부분 인덱스 후보는 공개 쿼리의 `EXPLAIN (ANALYZE, BUFFERS)`로 판단(S3).

- [x] **T24** claude-1 — EAN/UPC 스캔, 수동 fallback, 카메라 종료
  - 선행: T22; 담당 경로 후보: `web price-check/scan`
  - 2026-12-24 PM claude-main · 화면 claude-1 · 리뷰 claude-review(사용자 지정). API·DB 변경 없음([계약 5.2](api/contract.md)의 공개 바코드 조회 사용)
  - 결정(2026-12-24 사용자): (1) 등록된 상품을 찍으면 확인 단계 없이 **바로 상품 상세**로 간다. 가격 체크 탭에서 찍은 경우의 도착지는 T25에서 가격 입력으로 바꾼다. (2) **시안 없이** 홈 B안 스타일로 구현하고 완성 캡처로 확인받는다. (3) 실기기 확인은 **안드로이드만** 한다. iPhone은 미확인으로 남긴다.
  - claude-main 확정: 스캔 버튼은 검색창과 가격 체크 탭에 둔다. 해독은 모든 브라우저에서 zxing-wasm 하나로 하고 wasm은 같은 출처에서 제공한다. 영상은 기기 안에서만 처리하고 서버로 보내지 않는다.
  - [개발 회고](learning/T24-barcode-scan.md) · [ADR-0016 바코드 스캔](adr/0016-barcode-scan.md) · [PR #53](https://github.com/Ddoobyddooby/ddooby-mart/pull/53)
  - QA · [claude-review](../.claude-out/T24-review.md) 1차 **통과**, 반영 보류 없음, S3 3건 → 테스트 공백은 f4568cd로 보강. 실기기에서 나온 카메라 선택 결함을 5a27800으로 고쳐 재리뷰 1 **통과**. 실기기(갤럭시 SM-A166L) 사용자 확인 완료. 1로 시작하는 8자리를 직접 입력하면 EAN-8로 읽는 규칙은 유지한다(드물게 카메라와 결과가 다름).
  - 넘김 · 검색창의 UPC-E 8자리 처리(검색 API 후속), 운영 빌드의 외부 요청 0건 자동 검사(E2E 후보), 가격 체크 탭에서 찍은 뒤의 도착지와 카메라 선택 테스트 보강 4건(재리뷰 1 참고 C03·C04·C06·C25, T25).
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 실기기 검증.

- [x] **T25** claude-1/2 — 입력 검증 및 0/1/2/3곳 판단 정책
  - 선행: T23,T24; 담당 경로 후보: `price-check UI/API`
  - 2026-12-24 PM claude-main · 시안 codex-design · 리뷰 claude-review(사용자 지정). 계산은 T09 `check_price`([계약 5.4](api/contract.md))를 그대로 쓴다. API 계약은 시안을 고른 뒤 화면의 숫자마다 응답 필드를 짝지어 확정한다(T23 회고)
  - 결정(2026-12-24 사용자): (1) 홈·가격비교 검색창에서 찍으면 지금처럼 **상품 상세**로 가고, 가격 체크 탭에서 찍으면 **가격 입력**으로 간다. 상세에는 "가격 체크" 버튼을 둔다. (2) 진행 중인 행사·조건부 가격은 판단에 섞지 않고 결과 아래에 **참고로 따로** 보인다. (3) **시안 2개를 먼저** 만들고 고른 것을 구현한다. (4) 판단 문구는 **사실만** 말한다("평균보다 싸요 · 최저가보다 300원 비싸요 · 마트 3곳 기준"). 구매를 권하지 않는다.
  - claude-main 확정: 규격이 없는 상품은 가격과 양을 함께 입력받는다(T09 `quantity_required`). 입력한 가격은 비교에만 쓰고 저장하지 않는다. 온라인 검색 링크는 T28.
  - 시안 결정(2026-12-24 사용자): **A안**(큰 스캔 버튼, 판단을 상자로 강조, 마트 목록에는 마트 가격만). [시안 기록](../.codex-out/T25-image.md). HTML 원본과 글꼴은 저장소에 넣지 않고 제작 PC의 `.codex-out/T25-design/`에 둔다.
  - 담당: API claude-2 · 화면 claude-1. [계약 5.18](api/contract.md)
  - T24 넘김: 카메라 선택 테스트 보강 4건(C03·C04·C06·C25) → 38aea70으로 보강.
  - [개발 회고](learning/T25-price-check.md) · 새 ADR 없음(T09·[ADR-0015](adr/0015-product-price-comparison.md)의 계산을 재사용) · [PR #54](https://github.com/Ddoobyddooby/ddooby-mart/pull/54)
  - QA · [claude-review](../.claude-out/T25-review.md) 1차 지적 S2 1건·S3 3건, 반영 보류 없음 → 2658349·3f955ac·32b91b4와 계약 5.18로 고쳐 재리뷰 1 **통과**. 웹 900·API 2,991 통과. PM이 운영 빌드와 실제 API로 시험 상품 8개 확인.
  - 넘김 · 안드로이드 실기기는 T26에서 확인 완료(2026-12-25). 당시 미확인 항목(스캔 뒤 도착지, 양을 받는 상품에서 자판이 올라왔을 때 비교 버튼이 보이는지). 테스트 공백 3건(재리뷰 1 R3·S01·S06).
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 핵심 경로.

- [x] **T26** claude-1/2 — 마트·행사 목록/상세, 종료 제외
  - 선행: T21,T08; 담당 경로 후보: `events/stores UI/API`
  - 2026-12-25 PM claude-main · API claude-2 · 화면 claude-1 · 리뷰 claude-review(사용자 지정). [계약 5.19](api/contract.md), DB 변경 없음
  - 결정(2026-12-25 사용자): (1) 할인 탭은 **상품별 목록**(종료 임박순)에 **마트 필터**를 두고, 행사 이름을 누르면 그 행사의 상품을 모은 상세로 간다. (2) 마트 상세에는 이름·주소·지도 버튼 아래 **진행 중인 할인**과 최근 7일 안에 확인한 **일반가 상품**을 나눠 보인다. 전화번호와 영업시간은 넣지 않는다. (3) 지도는 **네이버 지도** 검색(마트 이름과 주소)으로 연결한다. (4) **시안 없이** 기존 화면 스타일로 구현하고 완성 캡처로 확인받는다.
  - claude-main 확정: 전단지 이미지는 공개하지 않는다(SPEC 6절 비공개 저장). 기간의 한쪽만 아는 행사는 현재 행사에서 뺀다. 상품 상세의 마트 이름에서 마트 상세로 갈 수 있게 한다. 지도 링크의 실기기 확인은 T28.
  - 함께 고칠 것: 자정에 실패할 수 있는 KAMIS 테스트(T25 CI에서 발견), T25 재리뷰 1의 테스트 공백 R3·S01·S06, T25 안드로이드 실기기 확인. → 모두 처리(5289e58·f4396ba, 실기기 통과)
  - 실기기 의견(2026-12-25 사용자, 갤럭시 SM-A166L): 스캔이 되면 **찍힌 순간의 화면을 0.8초 멈춰** 보인 뒤 넘어간다. 자판 위 크롬 자동 입력 줄이 비교 버튼을 가리지 않게 한다. 행사 링크는 "행사 상품 모두 보기"로 쓴다. 고친 뒤 모두 통과.
  - [개발 회고](learning/T26-events-stores.md) · 새 ADR 없음([ADR-0013](adr/0013-consumer-offers.md)의 조회 단위를 재사용) · [PR #55](https://github.com/Ddoobyddooby/ddooby-mart/pull/55)
  - QA · [claude-review](../.claude-out/T26-review.md) 1차 **통과**(S3 2건) → fa62b2e·a0dc33e → 재리뷰 1 **통과**(S3 1건) → 735beb0 → 재리뷰 2 **통과**. 반영 보류 없음. 웹 959·API 3,039 통과.
  - 넘김 · 네이버 지도 검색어(T28), 멈춘 카메라 화면을 지우는 코드의 테스트(T22-F), 가로 화면 실기기 확인.
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 시간 경계.

- [ ] **T27** claude-1/2 — 관측 이력 및 별도 공공 시세, 빈 데이터 처리
  - 선행: 가격 이력은 T23, 공공 참고 시세는 T18,T18-F; 담당 경로 후보: `history/reference UI/API`
  - 결정(2026-12-25 사용자, 추천대로): (1) **가격 이력을 먼저** 만들고 참고 시세는 기관 키를 받아 T18-F를 마친 뒤 만든다. (2) 마트별 그래프와 날짜별 목록을 보이고 관측이 없는 날은 채우지 않는다. (3) 그래프는 **일반가만**, 행사·회원·카드 가격은 목록에서 따로 표시한다. (4) 처음에는 **최근 3개월**, 1년까지 넓힌다. (5) **시안 2개를 먼저** 만든다. (6) 공공 품목과 우리 상품은 관리자가 직접 연결한다.
  - 시안 결정(2026-12-25 사용자): **A안**(상품 상세의 네 번째 탭, 한 그래프에 모든 마트), **점을 선으로 잇지 않는다**. [시안 기록](../.codex-out/T27-image.md). 탭 건수(T23 결정)는 유지한다.
  - 2026-12-25 PM claude-main · 시안 codex-design · API claude-2 · 화면 claude-1 · 리뷰 claude-review. 가격 이력 [계약 5.20](api/contract.md). DB 변경 없음
  - 함께: 행사 속도 테스트가 드물게 8초로 실패한다(PR #56 CI 1회). 앞 테스트가 남긴 죽은 쪽만 있는 테이블이 ANALYZE되면 행 수를 0으로 추정해 느린 계획이 된다(claude-2 재현). 테스트가 적재 전에 `VACUUM (ANALYZE)`를 한다. 기준 시간은 늘리지 않는다
  - **가격 이력 완료(2026-12-26)** · [개발 회고](learning/T27-price-history.md) · 새 ADR 없음 · [PR #57](https://github.com/Ddoobyddooby/ddooby-mart/pull/57)
  - QA · [claude-review](../.claude-out/T27-review.md) API·화면 1차 **통과** → d88f927·76751ec·000fff0 → 재리뷰 2 **통과**. 반영 보류 없음. 웹 1,064·API 3,084건 통과. 실기기 사용자 확인 완료(2026-12-26). 미확인: iPhone·Safari, 스크린리더 낭독, bfcache.
  - **남음** · 공공 참고 시세(T18-F 뒤). 그래서 T27은 완료로 표시하지 않는다.
  - 후속 · 겹친 점 후보가 철회로 1개만 남았을 때의 문구(nit-R2-1), 이력 화면의 컴포넌트 테스트.
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 통계 검증.

- [ ] **T28** claude-1 — 상품 쇼핑 검색·마트 지도 연결 확인
  - 선행: T23,T26; 담당 경로 후보: `web external links`
  - T26 넘김: 네이버 지도 검색어. "이름+주소"로 찾은 서울역 1건에서 상위 결과가 근처 가게였다. 실제 마트 2~3곳으로 "이름+주소"와 "이름+지역 이름"을 비교해 정한다.
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 링크 검증.

- [x] **T29** claude-1 — 설치, 최신성·만료·오프라인 및 관리자 no-cache
  - 선행: T21,T23,T25,T26; 담당 경로 후보: `web PWA/cache`
  - 결정(2026-12-26 사용자, 추천대로): 오프라인에서는 최근에 본 상품 20개와 마지막으로 본 홈 할인을 보여 준다. 저장한 가격은 7일까지만 보여 주고 마지막 확인 시각을 크게 표시한다. 설치 안내는 설정 화면의 버튼만 둔다. 앱 아이콘은 시안 2개 중 A 과일 장바구니로 한다.
  - 2026-12-26 PM claude-main · 아이콘 시안 codex-design · 구현 claude-1 · 리뷰 claude-review. API·DB 변경과 새 의존성 없음
  - claude-main 확정: 서비스 워커는 API 응답과 관리자 화면을 저장하지 않는다. 가격은 화면이 응답을 검사한 뒤 IndexedDB에 따로 저장한 사본만 오프라인 화면에서 보인다. 끝난 행사는 숨기고, 그사이 가격이 바뀌거나 취소됐을 수 있다고 알린다. 가격 비교는 온라인에서만 된다.
  - [개발 회고](learning/T29-pwa-offline.md) · 새 ADR 없음 · [PR #58](https://github.com/Ddoobyddooby/ddooby-mart/pull/58)
  - QA · [claude-review](../.claude-out/T29-review.md) **통과**(S3 3건). 반영 보류 없음. 웹 1,092건 통과. 실기기 확인은 병합 뒤에 한다(2026-12-26 사용자: 리뷰 통과 뒤 병합). → 병합 뒤 확인(2026-12-26, Galaxy A16): 설치, 비행기 모드에서 저장한 우유 가격과 마지막 확인 시각 표시. T29-F 수정은 들어 있지 않은 빌드다.
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 캐시.

- [x] **T29-F** claude-1 — 오프라인 사본과 서비스 워커 보완
  - 선행: T29; 담당 경로 후보: `web PWA/cache`
  - T29 리뷰 S3: 온라인에서 없어진 것을 확인한 상품의 사본 지우기, 서비스 워커 테스트 보강, 잘못된 워커를 되돌리는 절차. 실기기 확인에서 나온 문제도 여기서 고친다.
  - 완료 기준: 위 동작의 성공·실패 검증 기록, 실기기 설치와 오프라인 확인.
  - 2026-12-26 PM claude-main · 구현 claude-1 · 리뷰 claude-review. [회고 6절](learning/T29-pwa-offline.md) · 새 ADR 없음 · [PR #60](https://github.com/Ddoobyddooby/ddooby-mart/pull/60)
  - QA · [claude-review](../.claude-out/T29-F-review.md) **통과**(S3 2건, 80d9ebf에서 반영). 반영 보류 없음. 실기기 설치와 오프라인은 T29 빌드로 확인했다. 이 수정분(사본 지우기, 비상용 워커)은 휴대폰에서 미확인.

- [x] **A01** claude-1 — 2026-12-26 전체 코드 점검에서 나온 문제 수정
  - 선행: T29-F, T05-F; [점검 결과](../.claude-out/audit-2026-12-26.md) S3-3~S3-6과 사소한 정리. S3-1·S3-2는 R01
  - 결정(2026-12-26 사용자): 네 건과 정리를 지금 고친다.
  - 2026-12-26 PM claude-main · 구현 claude-1 · 점검·리뷰 claude-review. [개발 회고](learning/A01-code-audit.md) · 새 ADR 없음 · [PR #62](https://github.com/Ddoobyddooby/ddooby-mart/pull/62)
  - QA · [claude-review](../.claude-out/audit-fix-review.md) **통과**(S3 이상 없음, nit 1~3 반영). 반영 보류 없음. 남은 것과 미확인은 회고 5절.

- [x] **A02** claude-TF — 저장소 공개 전환과 사전 보안 점검
  - 선행: 없음; 담당 경로: 저장소 설정, `README·AGENTS·CLAUDE`, 문서의 개인 경로와 외부 서비스 분석 자료
  - 결정(2026-12-27 사용자): 기존 저장소를 공개로 전환한다. 커밋의 이메일·계정명과 과거 이력에 남는 분석 자료를 수용한다. QA 기록도 공개하고, 라이선스는 "모든 권리 보유"로 둔다. 외부 PR은 받지 않는다(협업자만 PR 생성).
  - [개발 회고](learning/A02-public-repository.md) · 새 ADR 없음 · [PR #64](https://github.com/Ddoobyddooby/ddooby-mart/pull/64)
  - QA(2026-12-27): codex-main·claude-review 듀얼 검증, 둘 다 **조건부 가능**(S0·S1 0건). 상세 보고서는 저장소 밖에 둔다.
  - 완료 기준: 공개 후 main 보호·비밀 스캔·외부 기여자 Actions 승인을 설정하고 다시 조회해 확인, PR #63과 정리 PR의 CI 통과·병합.

- [ ] **T30** 사용자/개발팀 — 권한 확보된 실제 3~5개 마트 가격·행사 등록, 출처 확인
  - 선행: Q02; 담당 경로 후보: `관리자 운영 절차`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 데이터 실사.
  - 2026-12-31 PC 이동 인계 · claude-main(기존 PC) → claude-main(다른 PC), 기준 main `ac31e6a`. [인계](HANDOFF.md)

- [x] **T31-A** claude-2/1 — 관리자 화면 브라우저 자동 테스트
  - 선행: T05-F; 담당 경로 후보: `tests/e2e, CI`
  - 결정(2026-12-26 사용자): T31의 관리자 E2E(Q01 넘김 S2-3)를 먼저 만든다. 개발용 의존성으로 Playwright를 추가한다.
  - 2026-12-26 PM claude-main · 기반과 가격 흐름 claude-2 · 수집·검수·공개 흐름 claude-1(T29-F 뒤) · 리뷰 claude-review
  - 완료 기준: 2단계 로그인 → 상품·가격 입력 → 정정 → 철회가 실제 브라우저·API·DB로 통과하고 소비자 화면에 반영됨. CI에서 반복 실행해도 흔들리지 않음.
  - QA: 독립 리뷰: 테스트가 실제 결함을 잡는지.
  - [개발 회고](learning/T31-A-admin-e2e.md) · 새 ADR 없음 · [PR #61](https://github.com/Ddoobyddooby/ddooby-mart/pull/61)
  - QA · [claude-review](../.claude-out/T31-A-review.md) **통과**(재리뷰 1회, S3 4건 반영). 반영 보류 없음. 브라우저 테스트 10건, CI `e2e` 잡 추가. 미확인은 회고 5절.

- [ ] **T31** 개발팀 — 핵심 E2E 및 iOS/Android 실기기 검증 기록
  - 선행: T24,T25,T26,T27,T28,T29,T30; 담당 경로 후보: `tests/e2e`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 실기기/회귀.
  - Q01 넘김(S2-3): 관리자 로그인 → 등록 → 가격 입력·정정·철회 브라우저 E2E를 만들고 CI에 잡으로 연결(필수 검사 후보). → T31-A에서 완료.
  - T11 넘김: 수집 업로드(카메라 촬영 `capture`)를 Safari·Android Chrome 실기기에서 확인, 업로드·이어 올리기 E2E.

- [ ] **Q03** codex-main — SPEC 7절 전 항목 독립 검증·판정
  - 선행: Q02,T21,T22,T23,T24,T25,T26,T27,T28,T29,T30,T31,T32,T33; 담당 경로 후보: `.codex-out/Q03-review.md`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 필수 출시 게이트.

- [x] **R01-A** claude-1/2 — 배포 전 보강: 공개 계산 경로 빈도 제한, API 문서 페이지 끄기, 작은 화면 개선
  - 선행: T33; 담당 경로 후보: `core/rate limit, web proxy, basket, admin review`
  - 결정(2026-12-29 사용자): 전단지를 구하는 동안 R01의 보안 준비와 작은 개선을 먼저 한다.
  - 2026-12-29 PM claude-main · API와 웹 프록시 claude-2 · 화면 claude-1 · 리뷰 claude-review. [계약 5.23](api/contract.md), 5.22 `refresh_at`. DB 변경 없음
  - 화면 개선: 행사 시각의 초 표시, 장바구니 되돌리기 순서, 시작 전 행사가 시작될 때 갱신, 390px 관리자 검수 표의 수정 칸 잘림
  - Pillow CVE-2026-137940: 2026-12-29 기준 최신 13.0.0에도 수정판이 없다. 문제의 `ImageMath`를 쓰지 않고 여는 형식도 허용 목록으로 제한해 지금은 닿지 않는다. R01에서 수정판을 다시 확인한다
  - 완료 기준: 계약 5.23의 한도·위치 구분·헤더 위조 차단이 테스트로 확인되고, 화면 개선 4건이 390px·1280px에서 확인됨.
  - QA: 독립 리뷰: 보안(헤더 신뢰·우회)과 회귀.
  - **완료(2026-12-29)** · [개발 회고](learning/R01A-hardening.md) · 새 ADR 없음 · [PR #66](https://github.com/Ddoobyddooby/ddooby-mart/pull/66)
  - QA · [claude-review](../.claude-out/R01A-review.md) **지적 없음**, 반영 보류 없음. 실제 API와 화면 통합 확인 통과. 미확인: 로그인한 실제 검수 화면 390px, 실기기, 스크린리더
  - 넘김 · R01에서 `CLIENT_IP_HEADER`·`INTERNAL_API_KEY` 확인. 후속 후보: 좁은 검수 표에서 판매가 숫자가 줄 중간에서 나뉨

- [ ] **R01** claude-main — 사용자 승인, 배포/health/smoke 및 복구 기록
  - 선행: Q03; 담당 경로 후보: `승인된 배포 설정`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 게이트 확인.
  - 공개 전 확인(T05 넘김): 관리자 2단계 인증, 로그인 시도 제한, 운영 Auth 설정 점검 목록(docs/DEVELOPMENT.md).
  - 공개 전 확인(T06 넘김): 운영 DB가 PostgreSQL 17 이상이고 `pg_c_utf8` collation(provider `b`)이 있는지, 운영 이관 전 이름·주소 정규형 확인 쿼리 3종([스키마](db/schema.md)), `--include-seed` 금지.
  - 공개 전 확인(T07 넘김): 운영 데이터에 T07 migration을 적용하기 전에 [스키마](db/schema.md) "T07 이관 전 확인" 블록(begin → pg_temp 함수 → 확인 1)~5) → rollback)을 그대로 실행해 모두 0행인지 확인.
  - 공개 전 확인(T08 넘김): 운영 데이터에 T08 migration을 적용하기 전에 [스키마](db/schema.md) "T08 이관 전 확인" 1)~8)을 실행해 모두 0행인지 확인. 1)~7)은 정리 절차 A~D로 처리, 8)이 행을 내면 이관을 멈추고 결정.
  - 공개 전 확인(Q01 넘김): 운영 API 로그인 연결의 기본 트랜잭션 격리(READ COMMITTED 전제, 다르면 요청 트랜잭션 고정 + 동시 입력 회귀), 운영 MFA(TOTP·`aal2`)·로그인 시도 제한·가입 비활성·키/발급자·배포 프록시 forwarded-host 신뢰 설정, 이관 전 확인은 운영 대상 데이터에서 실행([Q01](../.codex-out/Q01-review.md) 4절).
  - 공개 전 확인(T11 넘김): 배포 메모리(50MP 디코드 약 0.4~0.6GB)·verify 동시성·대기 시간을 호스팅 시간 제한(웹 프록시 헤더 대기 15초)과 함께 재조정, 호스팅 Storage에서 서명 토큰 범위·upsert 금지·경로 고정·오류 응답 형식 재확인, `SUPABASE_STORAGE_PUBLIC_URL`과 웹 `NEXT_PUBLIC_SUPABASE_URL` 출처 일치, httpx2 로거 WARNING, 보안 강화 후보: HEIC 디코드를 자원 제한·환경 변수 비운 별도 프로세스로 격리, pillow-heif GPLv2는 배포 형태(앱·컨테이너 외부 배포)가 바뀌면 재검토.
  - 보안 강화 후보(T12 넘김): display 해시(`display_sha256` 열 + verify 기록)로 전단지·가격표 관문 경로도 해시 대조(지금은 구조 검사만 — 비밀 키로 display를 바꾸거나 스캔 끝 꼬리 바이트를 붙이면 통과, [계약](api/contract.md) 5.6.5 남은 위험). 운영 Storage에서 `redacted/` 경로 권한·upsert 금지 재확인.
  - 공개 전 확인(T05-F 넘김): 플랫폼이 덮어쓰는 접속 IP 헤더를 `CLIENT_IP_HEADER`에 지정(비우면 모두 한 위치로 세어 누구나 20번 틀려 관리자 로그인을 막을 수 있음), 운영 Supabase의 로그인·숫자 확인 한도(웹 서버 IP 기준), `INTERNAL_API_KEY`(32자 이상)를 웹·API에 같게, 소유자 연결이 `auth.sessions`·`auth.mfa_factors`를 지울 권한, 웹 서버가 여러 대면 마지막 인증 앱의 동시 삭제.
  - 공개 전 확인(2026-12-26 전체 점검 넘김): Pillow CVE-2026-137940 수정판이 나왔는지 확인하고 올리기(지금 코드에서는 닿지 않음), 운영 API에 `API_DOCS_ENABLED`가 없는지 확인(R01-A에서 기본 꺼짐).
  - 공개 전 확인(T33 넘김): 공개 POST의 요청 빈도 제한은 R01-A에서 넣었다. 운영에서 접속 위치가 사람마다 나뉘는지, 플랫폼의 대량 요청 방어가 있는지 확인한다.
  - 배포 뒤 확인(T27 넘김): 첫 운영 자료를 적재한 뒤 `ANALYZE`를 한 번 실행한다. 통계가 비어 있으면 행사·검색 조회가 느린 실행 계획을 고를 수 있다.
  - 배포 환경 확정 때(T10 넘김): API 요청·DB 쿼리·외부 API timeout 값과 readiness 확인 작업의 강제 정리 기한을 정한다([계약](api/contract.md) 6·7절).

## v0.4 — 스마트 장보기

- [x] **T32** claude-1 — 장바구니 작성·저장·수량 변경
  - 선행: T23,T25,T29(2026-12-28 사용자 결정으로 R01에서 변경, 첫 배포에 포함); 담당 경로 후보: `web basket, api if needed`
  - 결정(2026-12-28 사용자, 추천대로): (1) 이 기기에만 저장. (2) 합계는 진행 중인 일반 행사가, 없으면 일반가. 조건부 가격은 따로 알림. (3) 가격이 빠진 마트는 순위에서 빼고 부분 합계로 따로 표시. (4) 7일이 넘은 가격은 합계에서 빼고 참고로만. (5) 비슷한 상품으로 바꾸지 않음. (6) 한 마트에서 모두 사는 경우만. (7) 상단 아이콘과 개수로 열고, 상품 상세와 가격 체크 결과에 "담기". 하단 탭은 그대로. 시안 2개를 먼저 만든다. 규칙은 SPEC F-12·6절
  - 시안 결정(2026-12-28 사용자): **A안**(한 화면에 마트별 합계와 담은 상품, 마트를 누르면 아래에 내역). [시안 기록](../.codex-out/T32-image.md). 기간이 확정된 진행 중 행사가는 7일이 넘어도 합계에 넣는다
  - 2026-12-28 PM claude-main · 시안 codex-design · API claude-2 · 화면 claude-1(T32·T33 함께). [계약 5.22](api/contract.md). DB 변경 없음
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 데이터 보존.

- [x] **T33** claude-2 — 마트별 총액, 가격 누락 시 비교 불가
  - 선행: T32; 담당 경로 후보: `comparison/basket`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 계산.
  - 규칙 보강(2026-12-28): 조건 설명이 붙은 행사가와 수량 제한을 넘는 가격은 합계에서 뺀다. 최신 가격이 그렇게 빠지면 7일 안의 제한 없는 가격으로 계산한다(사용자). 규격이 없는 상품은 담지 않는다(claude-main)
  - **T32·T33 완료(2026-12-28)** · [개발 회고](learning/T32-basket.md) · 새 ADR 없음 · [PR #65](https://github.com/Ddoobyddooby/ddooby-mart/pull/65)
  - QA · [claude-review](../.claude-out/T32-review.md) **통과**, 반영 보류 없음. S3-1은 사용자 결정으로 유지, S3-2는 R01. 실제 API와 화면 통합 확인 통과. 미확인: 실기기, 스크린리더
  - 넘김 · 되돌리기 순서 동률, 시작 전 행사의 시작 시각에 맞춘 갱신, 행사 종료 시각의 초 표시(리뷰 nit 1~3)

- [x] **T34** 개발팀 — 관심 상품·마트 저장 및 조회
  - 선행: T22,T23,T26,T32(2026-12-29 사용자 결정으로 R01에서 변경, 첫 배포에 포함); 담당 경로 후보: `web favorites, product lookup`
  - 결정(2026-12-29 사용자, 추천대로): (1) 홈에 관심 상품 5개와 전체 보기 화면, 하단 탭은 그대로. (2) 최저 일반가와 행사 표시를 함께 보임. (3) 관심 마트는 마트 탭 맨 위, 가격 비교와 장바구니에서는 하트 표시만 하고 순서는 그대로. (4) 시안 없이 구현. 기기에만 저장, 상품 50개·마트 20곳, 알림 없음(claude-main). 규칙은 SPEC F-13·6절
  - 2026-12-29 PM claude-main · API claude-2 · 화면 claude-1. [계약 5.24](api/contract.md). DB 변경 없음
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 저장 검증.
  - **완료(2026-12-29)** · [개발 회고](learning/T34-favorites.md) · 새 ADR 없음 · [PR #67](https://github.com/Ddoobyddooby/ddooby-mart/pull/67)
  - QA · [claude-review](../.claude-out/T34-review.md) **통과**(재리뷰 1회), 반영 보류 없음. 실제 API와 화면 통합 확인 통과. 미확인: 실기기, Safari, 스크린리더

- [ ] **T35** 개발팀 — 지도 탐색 및 위치 권한 fallback
  - 선행: R01; 담당 경로 후보: `web map`
  - 사용자 아이디어(2026-12-25, T26 실기기 확인 중): 마트 지도 연결을 사용자의 다른 프로젝트 ddooby-navigator와 결합. 착수 때 범위와 방법을 확인한다.
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 실기기.

- [ ] **Q04** codex-main — 장바구니 및 회귀 검증
  - 선행: T32,T33,T34,T35; 담당 경로 후보: `.codex-out/Q04-review.md`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 필수 게이트.

## v0.5 — 자동화 및 개인화

- [ ] **T36** 개발팀 — 선택적 사용자 인증·동기화 및 권한 분리
  - 선행: Q04; 담당 경로 후보: `auth/profile`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 인증.

- [ ] **T37** 개발팀 — 가격 알림·목표 가격 및 수신 설정
  - 선행: T34,T36; 담당 경로 후보: `notifications`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 개인정보/중복.

- [ ] **T38** 개발팀 — 독립 실행·재시작·잠금·재시도
  - 선행: Q04; 담당 경로 후보: `jobs/worker`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 장애.

- [ ] **T39** 개발팀 — 정기 수집 및 장애 대응
  - 선행: T38,T18; 담당 경로 후보: `reference scheduler`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 멱등성.

- [ ] **T40** 개발팀 — 사용자 승인한 평가 기준 충족 시 부분 자동 승인
  - 선행: T38,T20; 담당 경로 후보: `review automation`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 공개 안전성.

- [ ] **Q05** codex-main — 자동화·인증·회귀 검증
  - 선행: T36,T37,T38,T39,T40; 담당 경로 후보: `.codex-out/Q05-review.md`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 필수 게이트.

## v1.0 — 지역 장보기 플랫폼

- [ ] **T41** 개발팀 — 이용 조건 확인, 배송/수량/조건 분리 가격 비교
  - 선행: Q05; 담당 경로 후보: `online provider`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 계약/가격 검증.

- [ ] **T42** 개발팀 — 지역 확장 및 격리된 검색
  - 선행: Q05; 담당 경로 후보: `region modules`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 지역 경계.

- [ ] **T43** 개발팀 — 제보·검수 및 개인정보 보호
  - 선행: T36,Q05; 담당 경로 후보: `user reports`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 권한.

- [ ] **T44** 개발팀 — 사업자 권한 및 등록·검수
  - 선행: T36,Q05; 담당 경로 후보: `merchant modules`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 독립 리뷰: 권한.

- [ ] **T45** 개발팀 — 운영 지표·비용·복구·확장 검증
  - 선행: T41,T42,T43,T44; 담당 경로 후보: `infra/ops`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 성능/복구.

- [ ] **Q06** codex-main — 정식 버전 통합 검증
  - 선행: T41,T42,T43,T44,T45; 담당 경로 후보: `.codex-out/Q06-review.md`
  - 완료 기준: 위 동작 및 관련 SPEC/BR의 성공·실패 검증 기록, 미확인 항목 명시.
  - QA: 필수 게이트.
