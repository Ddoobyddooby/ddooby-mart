# DB 스키마 (T04)

> 상태: 2026-12-11 T04 · 작성 claude-2 · 근거 [PLAN 3.1·3.3절](../PLAN.md), [SPEC 6·8절](../../SPEC.md), T04 사전 테스트 전략(`.claude-out/T04-test-plan.md`)
> migration: [`supabase/migrations/20261211090000_t04_domain_schema.sql`](../../supabase/migrations/20261211090000_t04_domain_schema.sql) · 상수: `apps/api/app/db/schema.py` · 테스트: `apps/api/tests/db/`

## 1. 원칙

| 항목 | 규칙 | 근거 |
|---|---|---|
| 스키마 위치 | 도메인 표는 전용 스키마 **`app`**. Data API(`config.jsonc` `api.schemas`)에 넣지 않는다. `public`은 쓰지 않는다 | Supabase가 `public`에 새로 만드는 표마다 anon·authenticated에 전체 권한(TRUNCATE 포함)을 주는 기본 권한이 걸려 있다. 테스트 전략 R1, claude-main 결정 1 |
| 접근 | `anon`·`authenticated`·`service_role`·`PUBLIC`에 `app` 스키마 USAGE부터 없다. 표·열·함수 권한도 없다 | PLAN 2절 "도메인 데이터는 FastAPI 경유" |
| 실행 역할 | API는 묶음 역할 **`app_api`**(NOLOGIN)를 받은 로그인 역할로 접속한다. NOBYPASSRLS, 비소유자, CREATE 없음 | PLAN 3.3절, claude-main 결정 2 |
| RLS | 모든 표에서 켠다. 정책은 `app_api` 전용 `app_api_all` 하나. 주 방어선은 스키마 권한이고 RLS는 추가 방어선이다. 행 단위 규칙(관리자별 제한 등)은 없다 | 테스트 전략 5절 1 |
| 제약 이름 | 모든 PK·FK·UNIQUE·CHECK에 명시적 이름. 트리거 오류도 `CONSTRAINT` 이름을 붙인다. API(T08)는 **SQLSTATE + 제약 이름**으로 HTTP 오류에 매핑한다 | R16 |
| 삭제 | 모든 FK `ON DELETE RESTRICT`(CASCADE·SET NULL 없음). 지역·마트·카테고리·상품군·상품·마트별 상품·행사는 삭제 대신 `active=false` | R11 |
| 시각 | 전부 `timestamptz`. 기간은 **시작 포함·종료 제외** `[valid_from, valid_until)`. "13일까지"는 `valid_until = 14일 00:00+09:00`(변환은 T08) | SPEC 6절, R10 |
| 금액 | KRW `integer`. **0 < 금액 ≤ 99,999,999**. 정상가가 있으면 정상가 ≥ 판매가. 정상가를 모르면 NULL | 2026-12-11 사용자 결정 |
| 수량 | `numeric(12,3)`. `> 0` **그리고 `<> 'NaN'`**(PostgreSQL에서 `'NaN' > 0`은 참이다) | claude-main 결정 3, R7 |
| migration | 전진 전용. down migration 없음. 잘못은 새 migration으로 고친다 | 테스트 전략 3.2절 |

## 2. ERD (T04 범위)

```mermaid
erDiagram
  REGIONS ||--o{ STORES : contains
  CATEGORIES ||--o{ PRODUCT_GROUPS : classifies
  PRODUCT_GROUPS ||--o{ PRODUCTS : contains
  PRODUCTS ||--o{ PRODUCT_BARCODES : identifies
  PRODUCTS ||--o{ PRODUCT_ALIASES : has
  PRODUCTS ||--o{ STORE_PRODUCTS : maps
  STORES ||--o{ STORE_PRODUCTS : sells
  STORES ||--o{ PROMOTIONS : offers
  STORES o|--o{ PRICE_SOURCES : "observed at"
  PRICE_SOURCES ||--o{ PROMOTIONS : documents
  PRICE_SOURCES ||--o{ PRICE_RECORDS : documents
  STORE_PRODUCTS ||--o{ PRICE_RECORDS : "tracks (store_product_id, store_id)"
  PROMOTIONS o|--o{ PRICE_RECORDS : "applies (promotion_id, store_id)"
  PRICE_RECORDS o|--o| PRICE_RECORDS : "supersedes (same store_product)"
  AUTH_USERS ||--o| ADMIN_USERS : "maps"
  ADMIN_USERS ||--o{ PRICE_SOURCES : created_by
  ADMIN_USERS ||--o{ PRICE_RECORDS : "created_by / revoked_by"
```

미룬 표(다음 태스크가 자기 migration에서 만든다): collections·collection_items·review_logs(T11~T17), processing_jobs·job_attempts·ai_usage_logs·source_sync_logs(T13~T19), audit_logs(T19), reference_items·reference_prices(T18). `price_records.collection_item_id`는 **지금 만들지 않는다**. collection_items를 만드는 migration에서 FK와 함께 추가한다(데이터가 있으면 `NOT VALID` → `VALIDATE CONSTRAINT`).

## 3. 표

모든 표: `id uuid` PK(`gen_random_uuid()`), `created_at timestamptz not null default now()`. 수정 가능한 표는 `updated_at`(트리거 `app.touch_updated_at`이 갱신).

| 표 | 주요 열 | 주요 제약 |
|---|---|---|
| `admin_users` | `user_id`, `display_name`, `active` | `user_id` UNIQUE, FK `auth.users(id)` RESTRICT. JWT 검증·비활성 거부는 T05 |
| `regions` | `code`, `name`, `active` | `code` UNIQUE, `^[a-z0-9][a-z0-9-]{0,63}$` |
| `stores` | `region_id`, `name`, `address`, `active` | FK regions. 이름 중복 여부는 정하지 않았다(T06) |
| `categories` | `code`, `name`, `base_quantity`, `base_unit`, `sort_order`, `active` | 기준 단위 `g`·`mL`·`ea`, 기준량 > 0 (NaN 거부) |
| `product_groups` | `category_id`, `name`, `active` | `(category_id, name)` UNIQUE |
| `products` | `group_id`, `product_type`, `name`, `brand`, `manufacturer`, `origin`, `quantity`, `quantity_unit`, `pack_count`, `base_quantity`, `base_unit`, `attributes`, `active` | `product_type` STANDARD·FRESH. STANDARD는 수량 필수, FRESH는 생략 가능. 수량·단위 짝, 기준 단위 재정의 짝, `attributes`는 JSON 객체 |
| `product_barcodes` | `product_id`, `raw_code`, `gtin`(생성 열) | 5절 |
| `product_aliases` | `product_id`, `alias` | `(product_id, alias)` UNIQUE. 정규화·검색 인덱스는 T07 |
| `store_products` | `store_id`, `product_id`, `store_label`, `active` | `(store_id, product_id)` UNIQUE, `(id, store_id)` UNIQUE(복합 FK 대상) |
| `price_sources` | `source_type`, `label`, `store_id`, `created_by` | `source_type` MANUAL·BULK_IMPORT·FLYER·RECEIPT·PRICE_TAG. 공공 API 값은 넣지 않는다(BR-010, reference_prices로 분리) |
| `promotions` | `store_id`, `source_id`, `title`, `description`, `valid_from`, `valid_until`, `active` | 출처 필수, `valid_from < valid_until`(둘 다 있을 때), `(id, store_id)` UNIQUE |
| `price_records` | 4절 | 4절 |

단위 코드: `g`, `kg`, `mL`, `L`, `ea`(개), `bunch`(단), `net`(망), `pack`(팩). kg→g, L→mL 환산, 단·망·팩은 실제 내용량을 확인했을 때만 환산한다(환산은 T09).

## 4. 가격 기록 `price_records`

| 열 | 의미 |
|---|---|
| `store_id`, `store_product_id` | `store_id`를 중복 보관하고 복합 FK `(store_product_id, store_id) → store_products(id, store_id)` |
| `promotion_id` | NULL 가능. 복합 FK `(promotion_id, store_id) → promotions(id, store_id)`로 **다른 마트 행사를 붙일 수 없다**. `price_type = 'PROMOTION'`이면 필수 |
| `source_id` | 필수(BR-013). 직접 입력도 MANUAL 출처 행을 만든다 |
| `price_type` | REGULAR·PROMOTION·MEMBER·CARD·BULK·MULTIBUY·CLEARANCE |
| `sale_price` | 실결제액. MULTIBUY는 `buy_count`개를 살 때 내는 금액이고 `buy_count + free_count`개를 받는다(1+1 = buy 1, free 1) |
| `regular_price` | 같은 수량을 정상가로 살 때 금액. 모르면 NULL |
| `quantity`, `quantity_unit`, `pack_count` | 이 가격이 적용되는 수량 |
| `buy_count`, `free_count` | MULTIBUY일 때만, 둘 다 필수·양수. 다른 타입이면 둘 다 NULL |
| `conditions` | 회원·카드 등 조건. JSON 객체만 |
| `observed_at` | 관측 시각(필수) |
| `valid_from`, `valid_until` | 유효 기간. 하나 또는 둘 다 NULL 허용(기간 불명) |
| `published_at` | 공개 시각. 수정 불가(아래). 공개 흐름이 바뀌면 T17이 새 migration으로 정한다 |
| `idempotency_key` | 필수, UNIQUE. `^[A-Za-z0-9._:-]{8,128}$`, **대소문자 구분**, 공백 불가 |
| `supersedes_id` | 정정 대상. UNIQUE(한 기록은 한 번만 정정), 자기 자신 금지, 복합 FK `(supersedes_id, store_product_id)`로 **같은 마트별 상품만** |
| `created_by` | 입력한 관리자(FK admin_users) |
| `revoked_at`, `revoked_by`, `revoke_reason` | 철회. 셋 다 NULL이거나 셋 다 값(사유 1~500자) |

불변 이력 규칙(트리거 `app.price_records_guard_*`, 소유자 역할에도 적용):

| 규칙 | 제약 이름 (SQLSTATE 23000) |
|---|---|
| 철회 열 말고는 어떤 열도 수정할 수 없다(`supersedes_id` 포함, 그래서 순환이 생길 수 없다) | `price_records_immutable` |
| 철회는 최종 상태다. 되돌리기·다시 철회 불가 | `price_records_revoked_is_final` |
| 철회된 가격은 정정할 수 없다. 다시 올리려면 새 가격 기록을 만든다(2026-12-11 사용자 결정) | `price_records_supersedes_not_revoked` |
| 이미 정정된 원본은 철회할 수 없다. 최신 정정본을 철회한다 | `price_records_revoke_not_superseded` |
| 새 기록은 철회 상태로 시작할 수 없다 | `price_records_insert_not_revoked` |

정정 INSERT는 원본 행을 `FOR UPDATE`로 잠근다. 그래서 철회와 정정이 동시에 와도 하나만 성공한다(테스트 X4).

## 5. 바코드

- `raw_code`: 입력·스캔한 원본 숫자열. ASCII 숫자 **8·12·13·14자리**만(`product_barcodes_raw_code_format`). 앞자리 0을 보존하려고 `text`. 하이픈·공백 제거 같은 입력 정리는 API(T07) 책임
- `gtin`: `app.normalize_gtin(raw_code)`로 만드는 생성 열. **GTIN-14로 왼쪽 0 채움**. UNIQUE(`product_barcodes_gtin_key`). 그래서 UPC-A `012345678905`와 EAN-13 `0012345678905`는 같은 `00012345678905`가 되어 두 번 들어가지 않는다
- 체크 숫자: `app.gtin_check_digit_valid(gtin)` CHECK(`product_barcodes_gtin_check_digit`)로 **DB에서 거부**한다. API도 같은 규칙으로 먼저 422를 낼 수 있다(T07)
- 한 상품에 바코드 여러 개 허용

## 6. 역할과 권한

| 대상 | anon · authenticated · service_role · PUBLIC | `app_api` |
|---|---|---|
| 스키마 `app` | 없음 | USAGE |
| `regions`, `stores`, `categories`, `product_groups`, `products`, `store_products`, `promotions` | 없음 | SELECT, INSERT, UPDATE (DELETE 없음 → 비활성화) |
| `product_barcodes`, `product_aliases` | 없음 | SELECT, INSERT, UPDATE, DELETE |
| `price_sources` | 없음 | SELECT, INSERT |
| `price_records` | 없음 | SELECT, INSERT, UPDATE(`revoked_at`, `revoked_by`, `revoke_reason`만) |
| `admin_users` | 없음 | SELECT (쓰기 경로는 T05에서 정한다) |
| 함수 `normalize_gtin`, `gtin_check_digit_valid` | 없음 | EXECUTE |
| TRUNCATE · REFERENCES · TRIGGER, CREATE(스키마·DB) | 없음 | 없음 |
| `auth`·`storage` 스키마 | (Supabase 기본) | 없음 |

- 표 소유자는 migration 역할(로컬·운영 모두 `postgres`). 소유자는 RLS를 적용받지 않으므로 API가 `postgres`로 접속하면 안 된다
- `ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA app`에서 anon·authenticated·service_role 권한을 거둬 두었다. 다만 새 표에 `app_api` 권한은 자동으로 붙지 않는다. **새 표를 만드는 migration은 GRANT와 RLS·정책을 직접 넣는다**(테스트 `test_rls_enabled_on_every_domain_table`·`test_domain_tables_match_catalog`가 빠뜨림을 잡는다)
- 로그인 역할과 비밀번호는 migration·Git에 넣지 않는다. 로컬 만드는 법은 [DEVELOPMENT 3절](../DEVELOPMENT.md)
- `app_api`는 migration이 만든다. 역할은 클러스터 전역 객체라 `db:reset` 뒤에도 남는다(2026-12-11 확인: reset 전후 OID 같음). migration은 있으면 속성만 확인하고, 위험 속성(LOGIN·SUPERUSER·BYPASSRLS 등)이 있으면 실패한다

## 7. API(T06~T09)가 이어받는 것

| 항목 | 담당 |
|---|---|
| 제약 이름 → HTTP 409/422 매핑. 예: `*_key` UNIQUE → 409, CHECK·FK·트리거(23000) → 422/409 | T08(가격), T06·T07(카탈로그) |
| 금액 상한 `MAX_PRICE_WON`(`app/db/schema.py`)을 가격 입력 검증에 적용. API `Won`은 40자리까지 받으므로 상한을 넘는 값은 DB가 아니라 API에서 422로 막는다 | T08 |
| 소수 금액: `integer` 열은 `1290.5`를 **오류 없이 1291로 반올림**한다(테스트로 기록). 소수 거부는 `Won` 타입이 한다 | T08 |
| "13일까지" → `14일 00:00+09:00` 변환 | T08 |
| 바코드 입력 정리(공백·하이픈), 상품 중복 판정 기준, 별칭 정규화 | T07 |
| 비활성 마트·상품에 새 가격 입력 거부(DB는 막지 않는다) | T06·T08 |
| 상태(UPCOMING/ACTIVE/EXPIRED/STALE/REVOKED) 파생, 대표가, 정정·철회된 가격 통계 제외 | T09 |

## 8. 미확인

- 운영(cloud) Supabase의 실제 기본 권한·`postgres` 역할 속성. 로컬과 같다고 가정했다. Preview·운영 반영 때 `tests/db/test_privileges.py`를 그 DB에 다시 돌린다(T10)
- 운영에서 API 로그인 역할을 만들고 비밀번호를 보관하는 절차(Render 환경변수 예정). 운영 반영은 사용자 승인 절차
- Supabase CLI 3.6.0이 migration 파일을 한 트랜잭션으로 실행하는지. 그래서 운영 인덱스 추가에 `CREATE INDEX CONCURRENTLY`를 쓸 수 있는지(현재 표는 비어 있어 해당 없음)
- 연결 풀러(Supavisor) 사용 시 로그인 역할 이름 형식
- 상품 중복 기준(정규화 키 열)은 두지 않았다(T07이 정하면 열을 더한다)
