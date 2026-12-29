# ddooby-mart PLAN (v0.3 MVP)

> 상태: 기술 결정 반영 초안 · 기준: ../SPEC.md · 기술 책임: claude-main. 구현 전 상세 설계와 실제 저장소를 대조한다.

## 1. 전제와 기술 선택
확정: Next.js App Router + React + TypeScript + Tailwind + shadcn/ui, FastAPI + Python + Pydantic + uv, Monorepo, 독립 배포, Modular Monolith Backend. Supabase PostgreSQL/Auth/Storage, SQLAlchemy 2.x + psycopg, Supabase SQL Migration 단일 기준(Alembic 및 운영 create_all 금지). REST /api/v1, OpenAPI 생성 타입 및 동일 출처 Next.js 프록시. OpenAI Python SDK/Structured Outputs/Pillow, Manifest/Service Worker/IndexedDB/ZXing. Vercel frontend, Render backend 우선 후보. Node LTS/pnpm, Supabase CLI/Docker. 세부 라이브러리 버전은 호환성 확인 후 lockfile 고정. 후보: TanStack Query, React Hook Form, Zod, Zustand(필요 시), Recharts, Dexie, openapi-typescript/openapi-fetch, HTTPX, PyJWT, Ruff, Pyright. 이유: 독립 API 및 Python AI 처리 확장, SEO/PWA, 운영 단순성. 대안 Next.js 풀스택은 초기 운영은 단순하나 Python 파이프라인 분리 비용 발생. 별도 MSA/Redis/Celery/Vector DB/OCR 엔진은 MVP 제외, 필요성 검증 후 추가.

## 2. 시스템 구조
```text
Browser PWA/Admin → Next.js same-origin proxy → FastAPI → PostgreSQL
Next.js Server Components ────────────────────→ FastAPI
FastAPI → Supabase Auth/Storage, OpenAI, KCA/KAMIS adapters
```
| 영역 | 책임·경계 | 경로 |
|---|---|---|
| Web | 렌더링, 카메라, 캐시, 입력 검증, 인증 전달; 가격 계산 중복 구현 금지 | apps/web/src/{app,features,components,lib,hooks} |
| API | router/Pydantic, JWT·권한, 서비스·트랜잭션 | apps/api/app/{api,core,db} |
| Domain | region/store/product/pricing/promotion/comparison/collection/review/reference; 프레임워크 독립 순수 계산 | apps/api/app/modules/ |
| Infrastructure | SQLAlchemy repository, 외부 adapter, 작업 실행 | apps/api/app/{integrations,jobs} |
| Contract | OpenAPI snapshot 및 생성 TS 타입, CI drift 검사 | packages/api-client/ |
| DB | SQL migrations, seed, DB 테스트 | supabase/ |
| QA | 통합 E2E, AI 평가, 독립 산출물 | tests/e2e/, tests/ai-evaluation/, .codex-out/ |
각 모듈 router→service, service가 domain/repository 조율; domain은 DB/API에 의존하지 않는다. API 및 SQL이 동일 규칙을 중복 구현하는 경우 계약 테스트로 일치 검증. DB/비밀 키는 서버 전용. UI에서 Supabase Auth만 직접 사용 가능; 도메인 데이터는 FastAPI 경유.

## 3. 주요 흐름과 데이터
### 3.1 논리 ERD
```mermaid
erDiagram
 REGION ||--o{ STORE : contains
 CATEGORY ||--o{ PRODUCT_GROUP : classifies
 PRODUCT_GROUP ||--o{ PRODUCT : contains
 PRODUCT ||--o{ PRODUCT_BARCODE : identifies
 PRODUCT ||--o{ PRODUCT_ALIAS : has
 PRODUCT ||--o{ STORE_PRODUCT : maps
 STORE ||--o{ STORE_PRODUCT : sells
 STORE_PRODUCT ||--o{ PRICE_RECORD : tracks
 STORE ||--o{ PROMOTION : offers
 PROMOTION o|--o{ PRICE_RECORD : applies
 STORE o|--o{ COLLECTION : originates
 COLLECTION ||--o{ COLLECTION_ITEM : extracts
 PRODUCT o|--o{ COLLECTION_ITEM : matches
 COLLECTION_ITEM ||--o{ REVIEW_LOG : reviewed
 COLLECTION_ITEM o|--o{ PRICE_RECORD : generates
 CATEGORY ||--o{ REFERENCE_ITEM : classifies
 REFERENCE_ITEM ||--o{ REFERENCE_PRICE : tracks
 ADMIN_USER ||--o{ REVIEW_LOG : performs
```
테이블은 복수형 snake_case. products: UUID, group_id, product_type, name, brand, manufacturer, origin, quantity NUMERIC, quantity_unit, pack_count, attributes JSONB, active, timestamps. price_records: UUID, store_product_id, promotion_id nullable, price_type, sale_price/regular_price(nullable) KRW integer, quantity/unit, conditions JSONB, observed_at, valid_from/until, collection_item_id nullable, published_at, supersedes_id, revoked_at, created_at. 직접 입력에도 출처 연결 필수. 운영 테이블 processing_jobs, job_attempts, ai_usage_logs, source_sync_logs, audit_logs. reference_items ↔ 표준 상품 매핑은 상세 설계 필요. 가격 타입 REGULAR/PROMOTION/MEMBER/CARD/BULK/MULTIBUY/CLEARANCE, 복합 조건 별도 속성. 증정 수량과 실결제 금액 의미 명시. 상태 UPCOMING/ACTIVE/EXPIRED/STALE/REVOKED는 기준 시각에 따라 파생. 제약: FK, positive 가격·수량, 기간 순서, 정규화 바코드 unique, store/product unique, 멱등성 키 unique, 검수 승인과 공개 원자적 트랜잭션. 이력 및 정정 체인 보존, 동시 공개 경합 테스트. 인덱스 후보 store/product/observed_at/validity, barcode, 검색 정규화. 대표가 선정 및 상충 관측값 정책은 SPEC 8절 확인 후 확정.

### 3.2 API 계약

소비자 홈의 `GET /api/v1/promotions`는 [계약 5.14](api/contract.md)에 따라 판매 조건별 가격을 종료 임박순으로 조회한다. [ADR-0013](adr/0013-consumer-offers.md)의 표시 기한을 사용하며 T26의 행사 상세와 식별자를 구분한다.

공개 GET /api/v1/{regions,stores,categories,products,promotions}; 상세 /stores/{id}, /products/{id}, /promotions/{id}; /products/barcode/{code}, /products/{id}/{prices,history,reference}; POST /price-check, POST /basket-comparison, POST /products/lookup. 관리자 prefix /api/v1/admin: POST/PATCH stores/products/categories, POST prices, POST prices/{id}/{correct,revoke}, POST collections, POST collections/{id}/analyze, GET jobs/{id}, GET reviews, PATCH reviews/{id}, POST reviews/{id}/publish 및 reviews/bulk-publish, POST sources/{type}/sync, GET usage. 관리자 조회·비활성화·반려·보류 계약은 상세 설계에서 보완. /health/live, /health/ready, /openapi.json, /docs. 목록 pagination, 오류 schema, HTTP status, timeout, idempotency 및 breaking change 정책을 T03/T10에서 확정. 가격 체크 응답은 비교유형, 입력가, min/max/avg, 매장 수, 차액/비율, 판단 코드, 표본 경고, 기준 시각 및 출처. Decimal 연산, 표시 반올림만 수행. 금액·단가·비율은 JSON에서 문자열(숫자만, 지수·NaN·쉼표·전각 숫자 금지; 입력도 같은 규칙으로 검증, DB는 정수/NUMERIC 유지). 오프라인은 저장된 결과만 참고 표시.

### 3.3 인증·권한
Supabase Auth 공개 가입 비활성화, 관리자 allowlist/활성 매핑, JWT 서명/issuer/audience/만료 검증. API마다 권한 검증. SQLAlchemy 연결은 JWT/RLS 자동 연동 아님: 마이그레이션 역할과 최소 권한 실행 역할 분리, RLS 실제 역할 검증, 불필요 Data API 노출 차단. 프록시 인증 전달 및 쿠키 사용 시 CSRF, CORS 제한, 요청 크기/빈도 제한. 관리자 응답/이미지 캐시 금지. 비밀 키와 원본/토큰 로그 금지. 연결 풀 크기와 직접/세션 풀러 선택은 배포 환경 검증 후 확정.

### 3.4 AI/수집
관리자 업로드 → 검증/개인정보 마스킹 → private storage → DB job → OpenAI structured extraction → Pydantic → 정규화/매칭 → 검수 → 공개 트랜잭션. 출처 이미지/영수증 권리 및 개인정보 검토. 마스킹은 외부 전송 전 검증, 불확실하면 전송 보류. private originals/sanitized, 공개 이미지는 권리 확보분만. 파일 형식·크기는 SPEC 수집 이미지 규칙을 따른다. AI 추출은 DocumentExtractor protocol + OpenAI/Mock 구현. 모델은 환경변수 및 실제 평가로 선택. 추출 불확실 필드는 null/검수 대상으로 유지. 바코드→브랜드/이름/규격→정규화/별칭→유사 문자열→AI 후보 추천; 속성 충돌 시 자동 확정 금지. 문서/job/개별 item 상태 분리, UPLOADED/PROCESSING/PENDING_REVIEW/APPROVED/PUBLISHED/FAILED/REJECTED 및 보류. 승인·공개 원자성, 작업 잠금/만료/재시도 제한, 중복 해시, 부분 승인, 감사 이력. 초기 HTTP 요청 시간 내 실행 및 DB 상태 보존; 응답 이후 프로세스 실행 보장 가정 금지. 한계 초과 시 독립 Worker 검토. 외부 API 참가격/KAMIS provider 및 Mock, 수동 수집→DB 저장→참고 시세, 외부 장애 시 이전 기준일 표시. API 키·이용 조건·필드 매핑 검증 필요.

관리자가 [정리 API](api/contract.md) 5.9절에 따라 수동으로 실행한다. 검수 완료 후 30일이 되면 영수증은 현재 가린 본만 남기고 전단지·가격표 이미지는 모두 삭제한다. 보관 기한과 변형별 삭제 완료를 구분한다([ADR-0007](adr/0007-image-retention.md)). 업로드 만료와 고아 정리는 각각 24시간 초과 기준을 적용하며 취소된 수집은 세 경로를 즉시 정리 대상으로 본다.

## 4. 화면·디자인 구현
Consumer routes: /, /region, /search, /categories/[id], /products/[id], /price-check, /price-check/scan, /events, /events/[id], /stores, /stores/[id], /basket, /favorites, /settings, /sources. Admin: /admin/{login,stores,products,categories,prices,collections,collections/new,reviews,reviews/[id],sources,logs,usage}. 홈/상품·마트 상세 SSR+client, 검색/카메라 client. 공개 가격 네트워크 우선, 정적 자산 cache-first, 최근 조회 IndexedDB 및 동기화 시각; 오프라인 만료 행사 제외 및 철회 여부 확인 불가 안내. 관리자 network-only/no-store. ZXing EAN/UPC 후보, 앞자리 0 보존, 체크섬, 카메라 종료, 수동 fallback. UI 디자인 사용자 승인 후 assets 원본 연결. 작은 화면, 접근성, 로딩/오류/빈 상태 검증.

## 5. 검증·품질 위험
후보 명령(T01 확정 결과와 미구현 명령은 DEVELOPMENT.md 3절): pnpm install; uv sync (apps/api); supabase start; pnpm db:reset (격리 로컬만); pnpm api:generate; pnpm lint; pnpm typecheck; pnpm test; pnpm test:e2e; pnpm build. Python: uv run ruff check ., uv run ruff format --check ., uv run pyright, uv run pytest. CI는 lockfile, lint/type/build, Vitest, pytest/Hypothesis, 실제 격리 PostgreSQL migration 및 제약/RLS, API contract drift, Playwright 핵심 E2E. 필수 명령 종료 0 및 실패 없음; 실행 못한 항목 미확인. CI 실제 AI/공공 API 호출 기본 금지, Mock 사용. 실기기 Android/iOS 브라우저/설치 PWA 카메라·권한 거부·오프라인·종료 경계 확인.
테스트 전략: BR-001~018 추적, kg/g·L/mL, 1+1/2+1, 조건부 제외, 0/1/2/3 매장, 같은 매장 중복, 종료 시각, 정정, 미승인, 다른 원산지, 누락 단위, 0/음수, 반올림 전 순위, 입력 순서 불변. Hypothesis: 양수·스케일 불변·min≤avg≤max·중복 매장 가중치 불변. 독립 QA T04 스키마, T05 인증, T09 계산(사전 전략+리뷰), T13 AI, T17 공개, Q01~06. AI Golden Dataset 전단지/영수증/가격표 1장씩 시험 → 5장씩 15장(2026-12-22 사용자, 주변 마트 2~3곳이라 이전 제안 60장에서 축소), 개인정보 제거·사용 권한, 정답 데이터, precision/recall, 가격/규격/기간/조건/매칭 정확도, 수정률, 처리시간/비용 평가; 수치 기준은 모델 평가 후 승인. 자동 승인 전 별도 검증 기준 필요. WORKFLOW 8절 반영 보류.

## 6. 배포·복구
Local + 격리 Test/Preview + Production. Vercel web, Render 우선 API Docker 후보(실제 지역/비용/cold start 검증 필요), Supabase 운영 DB. 테스트와 운영 키/DB/Storage 분리, 운영 DB reset 금지. 무료 인프라 개발·테스트, AI 월 $5 예산 정책(2026-12-21 사용자, 이전 $10; OpenAI 대시보드 한도도 $5로 설정. 실행 전 예상비용 예약/동시성/재시도 제한 및 사용량 기록; 절대 상한 보장 아님), 실사용 backend 유료 전환 검토. 배포: 승인/QA→백업·호환 migration→API health→web→smoke. 실패 시 이전 앱 버전 복구와 DB 별도 복구 계획, 데이터 오류 정정·철회. 원격 변경은 사용자 승인 절차. 환경변수 후보 web: NEXT_PUBLIC_SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY(서버 전용), INTERNAL_API_KEY, CLIENT_IP_HEADER, API_BASE_URL, NEXT_PUBLIC_DEFAULT_REGION_CODE. api: DATABASE_URL, SUPABASE_URL, SUPABASE_SECRET_KEY, SUPABASE_JWT_ISSUER/AUDIENCE, OPENAI_API_KEY, AI_EXTRACTION_MODEL, AI_FALLBACK_MODEL, AI_MONTHLY_BUDGET_USD, KCA_API_KEY, KAMIS_API_KEY/ID, CORS_ALLOWED_ORIGINS. 실제 값은 Git 금지, .env.example만.

## 7. 순서와 오픈 이슈
T01 기반 및 실제 명령 확인 → T02/03 병렬 및 계약 → T04/05 DB·권한 → T06~09 도메인 → Q01 → T11~20 AI → Q02 → T21~31 PWA/실데이터 → Q03/R01. T10 CI는 초기부터 점진 적용. claude-main: 버전, API 계약, migration 역할, 인덱스, 포트 충돌, job timeout, 모델 평가, hosting 검증. 사용자: 데이터 확보/권리, 브랜드/시안, 예산 변경, 정책 모호성 및 위험 수용. 실제 저장소/외부 서비스/비용/호환성 미검증. 자세한 태스크는 TASKS 참조.
