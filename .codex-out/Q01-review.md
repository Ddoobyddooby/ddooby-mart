조건부 통과

# Q01 v0.1 도메인·권한·DB·계약 독립 검증

- 기준 `main 33583af02f42f00023e5c7d9a8b5f865d54b775c` (T01~T10), 2026-12-13, codex-main.
- 검증 범위에서 S0·S1은 발견하지 않았다. v0.2 착수 게이트는 아래 S2·S3의 담당과 완료 조건을 claude-main이 후속 작업에 기록하는 조건으로 통과한다. R01의 운영 보안·이관 점검은 공개 전 조건으로 유지한다.
- 기준 커밋의 별도 로컬 복제본과 별도 Supabase 프로젝트(55421·55422)를 사용했다. 공유 DB에서는 `ddooby_api_me` 속성을 읽기 전용 트랜잭션으로 조회했다. 추가 테스트 4개와 Next 프록시 확인용 프로그램은 격리 경로에서만 실행했다. 임시 DB·테스트 로그인 역할·Auth 사용자·가격 기록 잔류가 각 0건임을 확인한 뒤 격리 프로젝트만 종료했다.

## 1. SPEC 추적

### 기능 요구사항

| SPEC | v0.1 구현 및 직접 검증 위치 | 후속 범위 |
|---|---|---|
| F-01 | T02 홈과 기본/미지원 지역 화면. `apps/web/src/app/(consumer)/page.tsx`, `src/mocks/home.ts`, `docs/design/T02-home/README.md`. 웹 빌드·Vitest | 실데이터·최근 조회 T21, 실제 데이터 T30 |
| F-02 | T07 공개 상품 상세와 바코드 조회 및 입력 검증. `product/router.py:50`, `test_product_api.py`, 계약 §5.2 | 이름·카테고리 검색 T22, 카메라·수동 대체 T24 |
| F-03 | T09 `comparison/{engine,loader,output}.py`. EXACT/UNIT/SIMILAR, 가격 묶음·대표가·표본은 `tests/comparison/`, `test_comparison_loader.py`, 계약 §5.4 | 공개 가격 API·상품별 가격/조건/출처 표시 T23 |
| F-04 | T09 `comparison/price_check.py`, `test_price_check.py`, 계약 §5.4. 0/음수, 0/1/2/3곳, 차액·비율·반올림 | 입력·결과 화면과 HTTP 연결 T25, 바코드 T24 |
| F-05 | T06 공개 마트 목록·상세 및 T08 관리자 행사 등록/확정. `store/router.py:21`, `promotion/router.py:25`, `test_catalog_api.py`, `test_price_api.py`, `test_comparison_loader.py`. 계약 §5.1·5.3·5.4 | 소비자 행사·마트 흐름 T26, 지도 T28, 원본 권리 T30 |
| F-06 | T08 가격 정정/철회와 관리자 상세 chain. `price/router.py:54`, `test_price_history.py`, `test_price_api.py`, 계약 §5.3 | 공공 수집 T18, 관측 이력·별도 참고 시세 T27, 온라인 검색 링크 T28 |
| F-07 | T05 `admin/{router,dependencies,repository}.py`, `test_admin_auth.py`, `test_privileges.py`, 계약 §5. 로컬 Auth로 관리자 37동작 권한 대조 | 원본 접근 T11, 운영 Auth R01 |
| F-08 | T06~T08 지역·마트·카테고리·상품·바코드·가격/출처/행사. `apps/api/app/modules/`의 해당 라우터 및 DB migrations, `test_{catalog,product,price}_api.py`, `test_t08_rules.py`, 계약 §5.1~5.3, 스키마 §3~6 | 실데이터 등록 T30, 화면 E2E T31 |
| F-09 | 현재 수동 가격 입력이 이후 공개 경로의 기반. 가격·이력 동작은 F-08 검증 근거와 동일 | 업로드·추출·검수·복구 T11~T17 |
| F-10 | 운영 대시보드와 수집은 후속 범위 | T18·T19 |
| F-11 | v0.1 홈과 관리자 응답 `no-store` 확인 | 설치·오프라인·최신성 T29, 실기기 T31 |

### 데이터·운영 규칙

| BR | v0.1 직접 검증 근거 | 후속 범위 |
|---|---|---|
| 001 | 상품 식별·바코드 정규형/고유성 T07, EXACT에서 기준 상품 id 및 규격 일치 T09. `test_product_api.py`, `test_examples.py`, 계약 §5.2·5.4 | 공개 표시 T23 |
| 002 | T07 상품 단위 및 T08 가격 입력 호환 검증, T09 상품/기록 양쪽 차원 검사. `test_product_api.py`, `test_price_api.py`, `test_comparison_upgrade.py`, 계약 §5.2~5.4 | T23·T25 |
| 003 | T09 `engine.py:142`, `test_examples.py`의 상품 분류와 독립 통계, 계약 §5.4 | T23 |
| 004 | T08 행사 기간·대체 규칙, T09 시작 포함·종료 제외와 기간 불명/비활성 제외. `test_price_api.py`, `test_comparison_loader.py:179`, Q01 교차 검증, 계약 §5.3~5.4 | 소비자 행사·오프라인 T26·T29 |
| 005 | 미검수 AI 데이터·승인 모델은 후속 범위 | 검수 T16·공개 원자성 T17 |
| 006 | DB 양수 CHECK, API 문자열·상한 검증, 엔진 무효값 제외. `test_price_values.py`, `test_money.py`, `test_examples.py`, 계약 §1.1·5.4 | T23·T25 |
| 007 | T08 조건·수량 계약, T09 REGULAR/PROMOTION/조건부 분리 및 묶음 계산. `test_t08_rules.py`, `test_examples.py`, 계약 §5.3~5.4 | T23 |
| 008 | T04 FK·권한·트리거, T08 정정/철회·상세와 T09 최신본 제외. `test_price_history.py`, `test_price_api.py`, `test_comparison_loader.py:138`, 계약 §5.3 및 스키마 §4 | 공개 관측 이력 T27 |
| 009 | 수동 가격은 KST 관측일 중복 방지·재사용 키 확인. `test_t08_rules.py`, `test_price_api.py`, 계약 §5.3 | 수집 건·일괄 공개는 T14·T17 |
| 010 | 비교 로더가 지역 마트의 `app.price_records`에서만 입력을 읽는 경계 확인. `comparison/loader.py`, 계약 §5.4 | 공공 수집·별도 참고 시세 T18·T27 |
| 011 | 관리자 게이트의 JWT/활성 매핑과 DB 권한. API 37동작 중 쓰기 23개와 Data API 비노출 확인 | 원본 접근 T11, 운영 Auth R01 |
| 012 | 오프라인 동기화 시각은 후속 범위 | T29 |
| 013 | 가격의 필수 출처 FK, 교차 마트 출처 거부, 관리자 상세의 출처. `test_reference_integrity.py`, `test_price_api.py`, 계약 §5.3 및 스키마 §3~4 | 소비자 가격 출처 T23 |
| 014 | 한 마트 한 대표, 매장 수/표본 부족 분리. `test_properties.py`, `test_price_check.py`, Q01 교차 검증, 계약 §5.4 | 실제 화면 표시 T23·T25 |
| 015 | 유리수·정확한 경계·결정적 순서. `test_properties.py`와 실제 DB 시각대 테스트, 계약 §5.4. 순수 함수에 시간대 없는 값을 직접 전달하는 기존 공백은 아래 참조 | T23 어댑터 |
| 016 | 관측 가격은 age/status로 분리되고 확정 행사만 별도 기간 판정. `test_comparison_loader.py`, 계약 §5.4 | 소비자 표시·재고 무보장 문구 T23·T26·T27 |
| 017 | 영수증 개인정보 제거는 후속 범위 | T12 |
| 018 | 가격 입력·정정·기간 확정의 멱등 재시도. `test_price_api.py:712`, 계약 §5.3 | 수집 작업 재시도와 공개 경로 T14·T17 |

위 테스트 파일은 각각 `apps/api/tests/db/` 또는 `apps/api/tests/comparison/`에 있다. 도메인 모듈은 `apps/api/app/modules/`, 절 번호는 `docs/api/contract.md` 또는 `docs/db/schema.md` 기준이다.

## 2. 직접 실행 결과

| 구분 | 직접 확인한 결과 |
|---|---|
| 웹 | 잠금 파일 설치, `pnpm lint`, `pnpm typecheck`, `pnpm test` **320 passed / 13 files**, `pnpm build` 종료 0. Node 24.22.2, pnpm 12.28.0 |
| API | `pnpm api:lint` Ruff 검사·128개 파일 포맷 통과, `pnpm api:typecheck` 오류 0. 격리 로컬 Supabase Auth·DB·Data API를 연결하고 `CI_FORBID_SKIPS=1`로 기존 pytest **1,554 passed / skip 0 / 경고 0** (118.78초) |
| 계약 | `pnpm contract:check` 종료 0. 별도 Git 인덱스에 생성 스냅숏과 다른 내용이 들어 있으면 최종 비교 스크립트가 종료 1을 반환. 7.1절의 diff 검토·호환성 판정·승인 절차를 적용할 수 있다. 자동 검사는 생성 결과 일치만 판정하고, 코드를 유지한 의미 변경이나 실제 응답 범위는 리뷰와 응답 검증이 필요하다 |
| 기존 원격 CI | `33583af` main push [run 49088605778](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/49088605778)의 `web`·`api-static`·`contract`·`api-db` 성공을 읽기 전용으로 확인. 원격 재실행 없이 결과를 조회했다 |
| 교차 검증 | 격리 복제본에 추가한 검증 **4 passed**. 실제 Auth 권한 전수, API→DB→T09 가격 계산, 공통 HTTP 응답·금액 문자열, 기존 데이터 동반 순차 이관을 아래에 기술했다 |

### 관리자·웹 경계

- OpenAPI와 FastAPI 실제 라우트 집합이 일치했다. 관리자 동작 **37개(GET 14·POST 14·PATCH 7·DELETE 2)**에 세션 없음, 실제 비관리자 JWT, 활성일 때 발급받고 이후 비활성화한 관리자의 실제 JWT를 붙여 **111개 응답**을 확인했다. 각각 401/403/403이고 공통 오류·요청 ID·`no-store`가 일치했다. 401에는 `WWW-Authenticate: Bearer`가 있었다. 기존 진짜 관리자 `/me` 200과 서명·issuer·audience, 공개 가입 비활성 검사도 통과했다. `apps/api/tests/test_admin_me.py:251`, `apps/api/tests/db/test_admin_auth.py:164`, `apps/api/app/modules/admin/router.py:34`.
- 실제 Next 프로덕션 서버와 루프백 모의 API 사이 HTTP 시험에서 공개 경로·쿼리와 요청 ID 전달, 웹 클라이언트 `Authorization`·`Cookie` 제거, 무세션 관리자 401의 `no-store`·`WWW-Authenticate`, 교차 출처 POST의 업스트림 도달 전 403을 확인했다. `apps/web/src/app/api/v1/[...path]/route.ts:38`, `apps/web/src/lib/api-proxy.ts:55`.
- 소스에서 관리자 프록시·서버 액션이 서버 쿠키의 access token을 관리자 API에만 전달하고 FastAPI가 검증하는 경로를 확인했다. 응답 파싱 결과에 세션을 싣지 않으며, 관리자 API 호출은 `no-store`와 수동 리다이렉트를 사용한다. 쿠키 설정은 `HttpOnly`·`SameSite=Lax`·프로덕션 `Secure`다. `apps/web/src/lib/supabase/{server,cookies}.ts`, `apps/web/src/lib/admin/{api,catalog-server}.ts`, `apps/web/src/app/admin/*actions.ts`.
- 공개 환경 변수 목록은 Supabase URL·publishable key와 예제의 기본 지역 코드다. 서버 전용 API 주소, Supabase secret/service-role, DB 암호, OpenAI 키 자리에 가짜 식별 값을 주고 빌드했다. `.next/static` 121개 파일 및 서버 앱의 JS·HTML·RSC·body에서 서버 전용 식별 값 일치 0건이었다. 공개 식별 값은 서버 번들에서 확인했다. `apps/web/src/lib/env.ts`, `.env.example`.

### DB·이관·가격

- 별도 Supabase CLI 3.1.0과 PostgreSQL 17.11을 사용했다. 빈 도메인에 T04 `20261211090000` → T06 `20261211120000` → T07 `20261212090000` → T08 `20261213090000` 순으로 적용된 시작 로그와 migration 이력 레코드 4개를 모두 확인했다.
- 별도 임시 DB에서 T04 도메인에 출처·상품·원본 120원·정정본 1,200원을 만든 뒤 T06·T07·T08을 같은 DB에 순차 적용했다. T08 도입 전 문서의 1)~8)에서 모두 0행이었다. 적용 후 원본·superseded 표시와 정정본을 보존했고, `app_api` 로그인으로 최신 정정본만 100g당 1,000원에 포함됐다. 기존 T06/T07/T08 이관 테스트는 개별 데이터 위반, 정리 절차, 시간 표현 불가 행을 검증했다.
- 격리 도메인 표 **12/12 RLS**. 실제 `app_api` 상속 로그인 역할, 표·함수 권한, 비공개 스키마 및 실제 Data API HTTP 3건을 확인했다. 공유 로컬에서 `ddooby_api_me`는 LOGIN/INHERIT 및 `app_api` 멤버십, 두 역할 모두 SUPERUSER/BYPASSRLS/CREATEROLE/CREATEDB/REPLICATION 및 `app` CREATE 권한이 없는 상태였다. `apps/api/tests/db/test_privileges.py:132`, `:171`, `:257`, `supabase/config.jsonc:15`.
- 직접 SQL에서도 실행 역할에 가격 이력 DELETE/TRUNCATE·불변 열 UPDATE 권한이 없고, 소유자 UPDATE에도 불변 트리거가 적용됐다. 원본과 정정본의 동일 마트별 상품·한 번만 정정·철회 최종성·서버 시각·같은 출처 마트 관계를 검증했다. 소유자의 정리·DDL 권한은 별도 운영 권한이다. 실효 활성 및 카탈로그와 가격의 규격 일치는 API 잠금/검증 경계, 정정 이력 불변과 참조·금액·조건·중복은 DB 경계에 있다. `test_price_history.py:129`, `:174`, `test_t08_rules.py`, `price/service.py:160`, `:212`.
- API에서 120g 상품을 2개 마트에 등록해 일반가의 100g당 평균 **1,150원 → 정정 후 1,250원 → 최신 정정본 철회 후 1곳 1,500원**을 독립 손계산과 대조했다. 철회 후 이전 가격은 복귀하지 않았다. 관측 10일 전 행사가를 기간 불명에서 확정으로 바꾼 뒤 시작 시각에 **700원/100g**, 종료 시각에는 **0곳**을 확인했다. 기존 자동 검사는 KST 관측일 중복, 168시간 경계, DST, 조건부, 마트·지역 비활성, 교차 차원 레거시 입력도 확인한다.

## 3. 지적 및 해제 조건

### S2-1 · 실제 가격 응답이 생성 계약에서 빠진다

- 위치 `apps/api/app/modules/price/router.py:61`, `:78`, `apps/api/app/modules/promotion/router.py:61`, `packages/api-client/src/schema.ts:2696`, `:2841`, `:4046`. 기준 문서 `docs/api/contract.md:77`, `:313`, `:526`.
- 재현. 관리자 가격 입력에서 원 단위 문자열 `"0001290"`을 보내면 201의 `sale_price`가 `"1290"`으로 반환된다. 같은 멱등 키·내용은 같은 JSON의 200을 반환했다. JSON 숫자는 422, 키의 내용 변경은 409, 없는 id는 404, 필터를 준 뒤 잘못된 커서는 400이다. 공통 오류 본문과 요청 ID는 실제 응답에서 확인했다. 가격 정정·행사 확정의 200도 처리 코드가 정상 응답 모델을 직렬화하지만 스냅숏과 생성 타입에는 세 재시도 응답 모두 본문 타입이 없고, 대표 경로의 400/404/409 응답 선언도 빠져 있다.
- 해제 조건. claude-main이 T10 계약 후속을 배정해 세 재시도의 200에 `PriceAdmin` 또는 `PeriodConfirmed`를 선언하고, 해당 동작에 실제 발생하는 도메인 오류 상태와 `ErrorResponse`를 명시한다. 런타임 200/201 및 대표 4xx와 생성 스냅숏을 대조하는 회귀를 추가한다. 웹 생성 타입을 연결하는 T23 전에 반영한다. 계약 §3의 204 공통 설명에는 이미 명시된 T07 바코드·별칭 삭제 예외(§5.2, `product/router.py:105`, `:126`)도 기록한다.

### S2-2 · 기록에 시간대 없는 시각을 직접 전달하면 계산이 호스트 시간대에 의존한다

- 위치 `apps/api/app/modules/comparison/engine.py:336`, `:359`, `comparison/loader.py:135`, `:239`, `docs/api/contract.md:437`, `docs/TASKS.md:83`.
- 재현. 같은 시간대 있는 `now`에 시간대 없는 `2026-12-06 03:00:00` 관측값을 직접 구성해 비교했다. `TZ=UTC`에서는 168시간 경계로 `ACTIVE`, `TZ=Asia/Seoul`에서는 `STALE`이었다. DB 로더와 T08 HTTP는 시간대 있는 값을 사용하며 그 흐름은 통과했다.
- 해제 조건. T23에서 어댑터의 시간대 계약을 명시하고, 시간대 없는 관측·기록 기간·행사 기간 입력은 계산 경계에서 일관되게 거부하도록 정한다. UTC·서울에서 동일한 거부 결과를 검사한다.

### S2-3 · DB 이관의 전체 연속성 및 브라우저 흐름이 CI 필수 검사로 묶여 있지 않다

- 위치 `.github/workflows/ci.yml:30`, `:94`, `:115`, `:148`, `docs/PLAN.md:63`, `docs/TASKS.md:94`, `:211`.
- 재현. 기존 main CI의 DB 잡은 빈 Supabase에 4개를 전부 적용한다. 같은 잡의 pytest가 T04→T06, T06→T07, T07→T08 개별 업그레이드와 T09 레거시 회귀도 돌린다. T04부터 적재한 데이터가 모든 마이그레이션을 연속 통과하는 사례는 Q01 격리 검증에서만 실행했다. 웹 잡은 Vitest·빌드까지 수행하며 세션 로그인 → 등록 → 정정·철회 브라우저 E2E는 연결돼 있지 않다. 브랜치 조회는 `protected=false`, 규칙 상세 조회는 GitHub 요금제 제약으로 HTTP 403이었다.
- 해제 조건. claude-main이 T10 후속에 데이터 동반 연속 이관 회귀를 `api-db`에 연결한다. T31에 핵심 관리자 브라우저 E2E와 CI 연결을 명시한다. 브랜치 보호는 기존 사용자 승인 절차를 따르며, 승인 후 저장소 요금제에서 필요한 검사 강제가 가능한지 확인하고 네 잡의 적용 여부를 검증한다.

### S3 · 알려진 T07 스레드 경고 재발 가능성

- 위치 `apps/api/tests/db/test_product_api.py:395`, `:407`, `docs/TASKS.md:85`. 전체 실행 경고 0건. 스레드 예외 경고를 오류로 승격한 해당 경합 테스트 8회도 모두 통과했다. 기존 경고는 이번에 재현되지 않았다. 작업 스레드 안에서 두 앱을 동시에 생성하는 구조는 남아 있다.
- 해제 조건. T07 테스트 후속에서 앱과 클라이언트를 스레드 시작 전에 준비하고 각 스레드의 예외가 본 테스트에 전달되게 한다. 201·409 경합 기대값과 무경고 반복을 확인한다.

## 4. 알려진 운영·후속 항목 재판정

| 항목 | v0.1 판단 및 후속 완료 조건 |
|---|---|
| R01 이관 전 확인 1)~8) | **S2, 공개·실데이터 이관 전 필수**. 문서의 8개 검사를 현재 DB가 아닌 운영 대상 데이터에서 수행하고 1~7 위반은 승인된 정리 후 0행을 확인한다. 8) 1행 이상이면 가격 상세·이력을 읽을 때 500 위험이 있으므로 이관을 중지하고 보존·표현 방법을 결정한다. 이번 격리의 정상 T04 데이터·기존 위반 테스트에서만 확인했다. PostgreSQL ≥17, `pg_c_utf8` 및 실제 역할·Data API 설정도 확인한다. `docs/db/schema.md:264`, `:331`, `docs/TASKS.md:226` |
| R01 DB 격리·timeout | **S2**. 직접 실행 DB의 기본은 READ COMMITTED였다. 중복 거부가 이 전제에 의존하고 연결 코드는 DB 기본 격리를 사용한다. 운영 API 실제 로그인 연결에서 기본을 확인하고, 환경이 다르면 요청 트랜잭션을 명시 고정한 뒤 동시 입력 회귀를 확인한다. API/DB/외부 timeout 및 readiness 작업 정리 기한은 실제 호스팅에서 측정해 배포 기준으로 확정한다. `app/db/connection.py:38`, `docs/db/schema.md:258`, 계약 §6~7 |
| R01 공개 Auth | **S2, 공개 전 필수**. 운영 MFA(TOTP·`aal2` 확인), 관리자 로그인 시도 제한·가입 비활성·키/발급자와 배포 프록시의 forwarded-host 신뢰 설정을 운영 경계에서 확인한다. `docs/DEVELOPMENT.md:166`, `docs/TASKS.md:225` |
| T23 인덱스 후보 | **S3, T23 측정**. 앞선 22,000행 측정은 문서에 있는 수치다. 이번 Q01에서는 정확성과 읽기 권한을 검증했다. 공개 API 쿼리와 기대 데이터 분포에서 `EXPLAIN (ANALYZE, BUFFERS)`를 비교해 부분 인덱스의 필요성을 판단한다. `docs/TASKS.md:83`, 계약 §5.4 |
| T17 관리자 POST 멱등성 | **S2, T17**. 기존 가격 작성·정정·기간 확정은 멱등 테스트가 있다. 출처 생성·행사 등록 등 새 레코드를 만드는 나머지 관리자 POST는 같은 본문의 재전송 처리 계약을 T17에서 확정하고, 승인/공개 재시도에서 중복이 생기지 않는지 검증한다. `docs/TASKS.md:137`, 계약 §7 |

## 5. 확인 필요

- 운영 Supabase 이관 데이터·권한·Auth·호스팅 프록시·네트워크 timeout, 실데이터 규모 조회 비용, 실제 브라우저의 관리자 로그인·세션 갱신부터 가격 등록/정정/철회까지의 UI 및 Android/iOS 흐름. Next 프록시 확인은 격리 프로덕션 빌드와 모의 API를 사용했고, 실제 Auth·권한은 격리 FastAPI 경로에서 확인했다.
- 로컬 Supabase CLI 3.1.0/PG 17.11을 사용했다. 저장소의 CLI 3.6.0 경로는 기준 main의 기존 CI 성공으로 교차 확인했다. 운영용 구성·비밀값·규칙 상세 및 GitHub 수동 실행의 동시성은 이번 실행 범위 밖이다.
- 위 후속 배정과 완료 조건 확정은 claude-main에 전달한다. 제품 변경·병합·배포 승인은 각 태스크 절차를 따른다.
