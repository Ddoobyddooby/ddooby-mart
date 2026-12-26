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

미룬 표(다음 태스크가 자기 migration에서 만든다): collections·collection_images(T11, 5.1절)·collection_items(T13, 5.3절)·extraction_attempts·ai_budget_months·ai_usage_logs(T14a, 5.4절)·review_logs(T16, 5.7절)·collection_publications(T17, 5.8절), login_attempts(T05-F, 5.9절), processing_jobs·job_attempts(T13~T19), audit_logs(T19), source_sync_logs·reference_items·reference_prices(T18, 5.6절). `price_records.collection_item_id`는 collection_items를 만드는 migration(T13, 5.3절)에서 FK와 함께 추가했다(기존 행은 null이라 바로 유효).

## 3. 표

모든 표: `id uuid` PK(`gen_random_uuid()`), `created_at timestamptz not null default now()`. 수정 가능한 표는 `updated_at`(트리거 `app.touch_updated_at`이 갱신).

| 표 | 주요 열 | 주요 제약 |
|---|---|---|
| `admin_users` | `user_id`, `display_name`, `active` | `user_id` UNIQUE, FK `auth.users(id)` RESTRICT. JWT 검증·비활성 거부는 T05 |
| `regions` | `code`, `name`, `active` | `code` UNIQUE, `^[a-z0-9][a-z0-9-]{0,63}$`. `code` 불변(`regions_immutable_columns`), 이름 정규형(`regions_name_canonical`) (T06) |
| `stores` | `region_id`, `name`, `address`, `active` | FK regions. 같은 지역 안 이름 중복 금지(비활성 포함, `stores_region_name_key` = `(region_id, app.store_name_key(name))` 고유 인덱스). `region_id` 불변(`stores_immutable_columns`). 이름·주소 정규형(`stores_name_canonical`, `stores_address_canonical`) (T06) |
| `categories` | `code`, `name`, `base_quantity`, `base_unit`, `sort_order`, `active` | 기준 단위 `g`·`mL`·`ea`, 기준량 > 0 (NaN 거부). `code`·`base_unit` 불변(`categories_immutable_columns`), `sort_order` 0~9999(`categories_sort_order_range`), 이름 정규형(`categories_name_canonical`) (T06) |
| `product_groups` | `category_id`, `name`, `active` | 같은 카테고리 안 이름 중복 금지(비활성 포함, `product_groups_category_id_name_key` = `(category_id, app.product_text_key(name))` 고유 인덱스, T04 원문 UNIQUE를 같은 이름으로 교체). `category_id` 불변(`product_groups_immutable_columns`), 이름 정규형 1~100자(`product_groups_name_canonical`) (T07) |
| `products` | `group_id`, `product_type`, `name`, `brand`, `manufacturer`, `origin`, `quantity`, `quantity_unit`, `pack_count`, `base_quantity`, `base_unit`, `attributes`, `active` | `product_type` STANDARD·FRESH. STANDARD는 수량 필수, FRESH는 생략 가능. 수량·단위 짝, 기준 단위 재정의 짝, `attributes`는 JSON 객체. T07: 아래 "상품 규칙(T07)" |
| `product_barcodes` | `product_id`, `raw_code`, `gtin`(생성 열) | 5절 |
| `product_aliases` | `product_id`, `alias` | 같은 상품 안 키 중복 금지(`product_aliases_product_id_alias_key` = `(product_id, app.product_text_key(alias))` 고유 인덱스, T04 원문 UNIQUE 교체), 정규형 1~200자(`product_aliases_alias_canonical`) (T07). 검색 인덱스는 T22 |
| `store_products` | `store_id`, `product_id`, `store_label`, `active` | `(store_id, product_id)` UNIQUE, `(id, store_id)` UNIQUE(복합 FK 대상). **`store_id`·`product_id` 불변**(트리거 `store_products_immutable_columns`, 실행 역할은 `store_label`·`active`만 UPDATE). 다른 상품이면 새 매핑을 만들고 기존 매핑을 비활성화한다. `store_label` 정규형 1~200자(`store_products_store_label_canonical`, T07) |
| `price_sources` | `source_type`, `label`, `store_id`, `created_by` | `source_type` MANUAL·BULK_IMPORT·FLYER·RECEIPT·PRICE_TAG. 공공 API 값은 넣지 않는다(BR-010, reference_prices로 분리). 출처-마트 규칙은 아래. 라벨 정규형 1~200자(T08). `collection_id`(T17, 5.8절): 수집에서 공개한 가격의 출처 |
| `promotions` | `store_id`, `source_id`, `title`, `description`, `valid_from`, `valid_until`, `active` | 출처 필수, `valid_from < valid_until`(둘 다 있을 때), `(id, store_id)` UNIQUE. **`store_id`·`source_id`·`valid_from`·`valid_until` 항상 불변**(트리거 `promotions_immutable_columns`, 실행 역할은 `title`·`description`·`active`만 UPDATE). 기간·출처를 고치려면 새 행사를 만들고 기존 행사를 비활성화한다. 기간 확정 열 `replaces_id`·`confirm_key`와 정규형은 4절 "가격 규칙 (T08)" |
| `price_records` | 4절 | 4절 |

행사 불변 범위 판단(리뷰 1차): "가격이 연결된 뒤에만 불변"은 연결 여부를 확인하는 트리거와 연결 직전·직후 경합 처리가 더 필요하다. "항상 불변"은 열 권한 + 단순 트리거로 끝나고, 가격이 붙기 전 오타도 새 행사 등록으로 고칠 수 있어 잃는 것이 작다. 그래서 항상 불변을 택했다.

**출처와 마트**(리뷰 1차 S1, 재리뷰 1 S1): RECEIPT·PRICE_TAG·FLYER는 마트 필수(`price_sources_store_required`). 마트가 지정된 출처는 **같은 마트의 가격·행사에만** 붙는다(`price_records_source_store_match`, `promotions_source_store_match`, SQLSTATE 23000). MANUAL·BULK_IMPORT는 마트를 비우면 어느 마트에나 붙는 공유 출처이고, 지정하면 그 마트 전용이다. 출처의 `store_id`·`source_type`은 소유자도 바꿀 수 없다(`price_sources_immutable_columns`), 실행 역할은 출처 UPDATE 권한이 없다.

가격·행사 INSERT 트리거가 출처를 **찾지 못하면** 공유 출처로 넘기지 않고 23503 `price_records_source_id_fkey`/`promotions_source_id_fkey`로 끝낸다. 이전에는 아직 커밋 안 된 다른 마트 출처가 트리거에는 안 보이고(공유로 통과), 다른 잠금을 기다리는 사이 커밋되어 뒤의 FK 검사만 통과하는 경합이 있었다. 방식 선택: 복합 FK는 "출처 마트가 NULL이거나 가격 마트와 같다"를 표현할 수 없고, 출처 행 잠금(`FOR KEY SHARE`)은 실행 역할에 출처 UPDATE 권한을 줘야 해서 택하지 않았다. 대신 (1) 안 보이면 거부, (2) 보인 출처의 마트·유형은 불변, (3) 삭제는 FK RESTRICT로 판정이 바뀔 수 없게 했다. 테스트 `test_*_with_concurrently_committed_foreign_source_rejected`(출처 커밋을 다른 잠금 대기 중에 끼워 넣는 결정적 재현).

### 상품 규칙 (T07, 2026-12-12 사용자 결정 + claude-main 계약)

migration `20261212090000_t07_product_rules.sql`. API(`app/modules/product`)가 같은 규칙으로 먼저 422·409를 내고, DB는 API 밖 입력까지 막는다.

| 제약 | 규칙 |
|---|---|
| `products_name_canonical`·`_brand_`·`_manufacturer_`·`_origin_canonical` | `app.is_canonical_text(값, 200·100)`: 공백 정리(`app.clean_text`) 결과와 같고 1~N자. 공백 문자뿐인 값도 거부. 선택 열은 NULL 허용 |
| `products_pack_count_range` | 입수 1~999 |
| `products_ea_single_pack` | `ea`이면 입수 1(계란 30구 = 30 ea × 1) |
| `products_fresh_only_units` | 단·망·팩은 FRESH만 |
| `products_attributes_allowed` | 키는 `grade`·`variety`(정규형 1~50자 문자열)·`storage`(`REFRIGERATED`·`FROZEN`·`ROOM_TEMPERATURE`)만 |
| `products_identity_key` | 바코드 없는 상품 중복 판정. 고유 인덱스 `(group_id, 이름 키, 브랜드 키, 환산 수량, 환산 단위, pack_count, 원산지 키, 등급 키, 품종 키, storage) NULLS NOT DISTINCT`. 키 = `app.product_text_key`(NFKC → 공백 문자 모두 제거 → **NFKC 다시** → lower → NFKC. 공백 유무·개수 무시, 공백이 끼어 합성되지 못한 분해형 자모도 공백을 지운 뒤 다시 합성해 `ᄉ ᅵᆫ라면` = `신라면`. 원문이 완성형·분해형·호환 문자이거나 어느 자리에 공백이 있어도 같은 키, T07 리뷰 1·2차). 환산 = kg→g·L→mL ×1000(numeric 비교는 자릿수 무관). 비활성 포함. 제조사·기준 재정의는 넣지 않는다 |
| 트리거 `products_unit_compatible` (BEFORE INSERT, 23000) | 실효 기준 단위(상품 `base_unit` 또는 카테고리)와 단위 호환: g·kg→g, mL·L→mL, ea→ea. 단·망·팩·수량 없음은 검사 제외. 기존 행은 migration이 같은 규칙으로 검사해 위반이 있으면 같은 이름(`products_unit_compatible`, 23514)으로 실패한다 |
| 트리거 `products_group_same_category` (BEFORE UPDATE OF group_id, 23000) | 같은 카테고리의 상품군으로만 이동 |
| 트리거 `products_immutable_columns` | `product_type`·`quantity`·`quantity_unit`·`pack_count`·`base_quantity`·`base_unit`·`origin`·`attributes` 불변(소유자 포함). 실행 역할은 `name`·`brand`·`manufacturer`·`group_id`·`active`만 UPDATE |

- 단위 호환을 DB에서도 막는 근거: 카테고리 `base_unit`(T06)·상품 단위와 기준(위 불변)·상품군의 카테고리(`product_groups_immutable_columns`)가 모두 불변이고 상품은 같은 카테고리 안에서만 옮기므로, INSERT에서 한 번 보면 이후에도 지켜진다. 트리거 이름 = 올리는 제약 이름(API 오류 매핑 `RULES`와 테스트가 이 이름으로 맞춘다)
- BEFORE 트리거는 CHECK보다 먼저 돈다. 그래서 단위 트리거는 허용되지 않는 기준 단위(예: `kg`)를 넘기고 `products_base_unit_allowed`가 거부하게 한다. CHECK는 이름순으로 평가되므로 `products_attributes_allowed`·`products_fresh_only_units`는 객체가 아닌 값·모르는 단위를 통과시켜 T04 제약(`_attributes_object`·`_quantity_unit_allowed`)이 이름을 달고 거부하게 했다
- 실행 역할(`app_api`) 권한: `product_groups`는 `name`·`active`, `products`는 위 다섯 열만 UPDATE. `product_barcodes`·`product_aliases`는 UPDATE 회수(수정 API 없음, 바코드 원문을 바꾸는 것은 다른 상품으로의 재연결이라 DELETE 후 POST). 새 함수(`app.clean_text`·`app.is_canonical_text`·`app.gtin_is_restricted`)는 PUBLIC EXECUTE 회수, CHECK 식에서 쓰므로 `app_api`에 EXECUTE

### T07 이관 전 확인

T07 migration은 정규형 제약 전에 상품군 이름·상품 이름·브랜드·제조사·원산지·별칭·마트 표기를 API 정리 규칙대로 고친다(값이 바뀌는 행만, 선택 열은 정리 뒤 비면 NULL). 정리로 고칠 수 없는 행은 이름 붙은 제약으로 migration 전체가 실패한다(조용히 합치거나 지우지 않는다. `tests/db/test_t07_migration_upgrade.py`). 기존 행의 단위 호환 위반(3)도 같다: 트리거 `products_unit_compatible`는 새 INSERT를 막고, 기존 행은 migration 안의 검사 블록이 같은 규칙으로 보아 위반이 있으면 같은 이름(23514)으로 실패한다(T07 리뷰 1차). 운영 데이터에 적용하기 전에 아래 블록을 **그대로 한 번에** 실행해(예: `psql -f`) 확인 쿼리 1)~5)가 모두 0행인지 본다. 모두 0행이면 그다음에 T07 migration을 적용한다.

- 4)에 필요한 키 함수는 아직 없으므로(T07 migration이 `app.product_text_key`를 만든다) 블록 안에서 **세션 임시 스키마 `pg_temp`**에 같은 본문으로 만들고, 블록은 `rollback`으로 끝난다. 임시 함수는 세션이 끝나면 사라지고 롤백으로도 남지 않으므로 운영 DB에 영구 객체가 생기지 않는다. `app` 스키마에 미리 만들면 migration의 `create function`이 42723(이미 존재)으로 실패한다(T07 재리뷰 2 codex)
- 함수 본문은 migration과 글자 그대로 같아야 한다(공백 제거 뒤 재정규화까지 같아야 결과가 같다). `tests/db/test_t07_migration_upgrade.py`가 이 블록을 문서에서 그대로 꺼내 본문 일치를 확인하고, T06 상태 DB에서 실행 → 0행 → T07 적용 성공, 잘못된 행은 각 쿼리가 잡는 것을 검사한다

```sql
-- T07 이관 전 확인 블록: 읽기만 하고 rollback으로 끝난다
begin;

-- 4)에 쓰는 키 함수. T07 migration의 app.product_text_key와 본문이 같다(세션 임시, 롤백으로 사라짐)
create function pg_temp.product_text_key(value text)
returns text
language sql
immutable
strict
parallel safe
set search_path = ''
as $$
  select normalize(
    pg_catalog.lower(
      normalize(
        pg_catalog.regexp_replace(
          normalize(value, nfkc) collate pg_catalog.pg_c_utf8,
          '[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]', '', 'g'),
        nfkc) collate pg_catalog.pg_c_utf8),
    nfkc)
$$;

-- 1) 정리해도 고칠 수 없는 텍스트(정리 뒤 빈 값·길이 초과). 결과가 있으면 migration이 *_canonical에서 실패한다
with t(col, id, raw, max_len, required) as (
  select 'product_groups.name', id, name, 100, true from app.product_groups
  union all select 'products.name', id, name, 200, true from app.products
  union all select 'products.brand', id, brand, 100, false from app.products where brand is not null
  union all select 'products.manufacturer', id, manufacturer, 100, false from app.products where manufacturer is not null
  union all select 'products.origin', id, origin, 100, false from app.products where origin is not null
  union all select 'product_aliases.alias', id, alias, 200, true from app.product_aliases
  union all select 'store_products.store_label', id, store_label, 200, false from app.store_products where store_label is not null
), c as (
  select col, id, required, max_len, btrim(regexp_replace(raw, '[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+', ' ', 'g'), ' ') as cleaned from t
)
select col, id from c
where (cleaned = '' and required) or char_length(cleaned) > max_len;

-- 2) 규격·속성. 결과가 있으면 products_pack_count_range·ea_single_pack·fresh_only_units·attributes_allowed에서 실패한다
select id, product_type, quantity_unit, pack_count, attributes from app.products
where pack_count not between 1 and 999
   or (quantity_unit = 'ea' and pack_count <> 1)
   or (product_type = 'STANDARD' and quantity_unit in ('bunch', 'net', 'pack'))
   or (attributes - array['grade', 'variety', 'storage']) <> '{}'::jsonb
   or (attributes ? 'grade' and (jsonb_typeof(attributes -> 'grade') <> 'string'
       or char_length(attributes ->> 'grade') not between 1 and 50))
   or (attributes ? 'variety' and (jsonb_typeof(attributes -> 'variety') <> 'string'
       or char_length(attributes ->> 'variety') not between 1 and 50))
   or (attributes ? 'storage' and attributes ->> 'storage' not in ('REFRIGERATED', 'FROZEN', 'ROOM_TEMPERATURE'));

-- 3) 단위 호환. 결과가 있으면 migration이 products_unit_compatible(23514)로 실패한다. 이관 전에 새 상품으로 바꾼다
select p.id, p.quantity_unit, coalesce(p.base_unit, c.base_unit) as effective_base_unit
from app.products p join app.product_groups g on g.id = p.group_id join app.categories c on c.id = g.category_id
where case p.quantity_unit when 'g' then 'g' when 'kg' then 'g' when 'mL' then 'mL' when 'L' then 'mL' when 'ea' then 'ea' end
      <> coalesce(p.base_unit, c.base_unit);

-- 4) 키 중복(상품군·상품·별칭). 결과가 있으면 고유 인덱스 생성에서 실패한다. 키가 공백을 모두 지우므로 정규화와 무관하다
select 'product_groups' as tbl, category_id::text as scope, pg_temp.product_text_key(name) as k, count(*)
  from app.product_groups group by 1, 2, 3 having count(*) > 1
union all
select 'products', group_id::text, concat_ws('|', pg_temp.product_text_key(name), pg_temp.product_text_key(brand),
    case quantity_unit when 'kg' then quantity * 1000 when 'L' then quantity * 1000 else quantity end,
    case quantity_unit when 'kg' then 'g' when 'L' then 'mL' else quantity_unit end, pack_count,
    pg_temp.product_text_key(origin), pg_temp.product_text_key(attributes ->> 'grade'),
    pg_temp.product_text_key(attributes ->> 'variety'), attributes ->> 'storage'), count(*)
  from app.products group by 1, 2, 3 having count(*) > 1
union all
select 'product_aliases', product_id::text, pg_temp.product_text_key(alias), count(*)
  from app.product_aliases group by 1, 2, 3 having count(*) > 1;

-- 5) 매장 내·회사 내부용·쿠폰 바코드. 결과가 있으면 product_barcodes_not_restricted에서 실패한다(app.gtin_is_restricted와 같은 판정)
select id, product_id, raw_code, gtin from app.product_barcodes
where case when substr(gtin, 1, 6) = '000000' then substr(gtin, 7, 1) in ('0', '2')
           when substr(gtin, 2, 1) = '0' and substr(gtin, 3, 6) between '001000' and '007999' then true
           else substr(gtin, 2, 3) ~ '^(02|04|05|2|99)' or substr(gtin, 2, 3) between '980' and '984' end;

rollback;
```

- 1)의 공백 집합은 API(Python `\s`)와 같다(T06 "이름·주소 정규형"). `app.product_text_key`도 같은 명시 목록을 지우므로(U+001C~001F 포함) 공백 정리로 키가 바뀌지 않는다

단위 코드: `g`, `kg`, `mL`, `L`, `ea`(개·봉 등 낱개), `bunch`(단), `net`(망), `pack`(팩). kg→g, L→mL 환산, 단·망·팩은 실제 내용량을 확인했을 때만 환산한다(환산은 T09).

## 4. 가격 기록 `price_records`

| 열 | 의미 |
|---|---|
| `store_id`, `store_product_id` | `store_id`를 중복 보관하고 복합 FK `(store_product_id, store_id) → store_products(id, store_id)` |
| `promotion_id` | NULL 가능. 복합 FK `(promotion_id, store_id) → promotions(id, store_id)`로 **다른 마트 행사를 붙일 수 없다**. `price_type = 'PROMOTION'`이면 필수 |
| `source_id` | 필수(BR-013). 직접 입력도 MANUAL 출처 행을 만든다 |
| `price_type` | REGULAR·PROMOTION·MEMBER·CARD·BULK·MULTIBUY·CLEARANCE |
| `sale_price` | 실결제액. MULTIBUY는 `buy_count`개를 살 때 내는 금액이고 `buy_count + free_count`개를 받는다(1+1 = buy 1, free 1) |
| (MULTIBUY 정상가) | `regular_price`는 `sale_price`와 **같은 수량(산 수량 `buy_count`개)**을 정상가로 살 때 금액이다. 예: 1+1 1,000원, 1개 정상가 1,000원 → `sale_price=1000`, `regular_price=1000`. 받는 총량으로 나눈 단위가격·할인 효과는 T09가 계산한다 |
| `regular_price` | 같은 수량을 정상가로 살 때 금액. 모르면 NULL |
| `quantity`, `quantity_unit`, `pack_count` | 구매 단위 1개의 내용량(예: 120 g × 5입이면 `quantity=120`, `pack_count=5`). 받는 총량 = `quantity × pack_count × (buy_count + free_count)`, BULK는 `× bundle_quantity`(T08), 그 밖에는 × 1 |
| `buy_count`, `free_count` | MULTIBUY일 때만, 둘 다 필수·양수. 다른 타입이면 둘 다 NULL |
| `conditions` | 회원·카드 등 조건. JSON 객체만. 허용 키·유형별 필수는 "가격 규칙 (T08)" |
| `observed_at` | 관측 시각(필수) |
| `valid_from`, `valid_until` | 유효 기간. 하나 또는 둘 다 NULL 허용(기간 불명) |
| `published_at` | 공개 시각. NOT NULL. **서버가 정한다**(아래 "시각의 의미"). 가격 행은 공개 시점에만 만든다. 검수 흐름(T17)도 공개할 때 행을 만들므로 그대로다 |
| `idempotency_key` | 필수, UNIQUE. `^[A-Za-z0-9._:-]{8,128}$`, **대소문자 구분**, 공백 불가 |
| `supersedes_id` | 정정 대상. UNIQUE(한 기록은 한 번만 정정), 자기 자신 금지, 복합 FK `(supersedes_id, store_product_id)`로 **같은 마트별 상품만**. 대상은 이 행보다 **먼저 존재**해야 한다(같은 문장의 앞 행 포함). 없으면 23503 `price_records_supersedes_fkey` |
| `superseded_at` | 이 기록을 정정한 새 기록의 `published_at`과 같은 값. 정정 INSERT의 AFTER 트리거가 원본에 설정한다. 직접 설정·변경 불가 |
| `created_by` | 입력한 관리자(FK admin_users). 값의 정당성(JWT의 관리자인지)은 API 책임(T05·T08) |
| `created_at` | `published_at`과 같은 사건 시각(서버가 정함) |
| `revoked_at`, `revoked_by`, `revoke_reason` | 철회. 셋 다 NULL이거나 셋 다 값(사유 1~500자). 철회 요청은 `revoked_at`에 아무 값이나 넣고, 서버가 원본 잠금 뒤 시각으로 덮어쓴다 |

불변 이력 규칙(트리거 `app.price_records_guard_*`, 소유자 역할에도 적용):

| 규칙 | 제약 이름 (SQLSTATE 23000) |
|---|---|
| 철회 열·`superseded_at` 말고는 어떤 열도 수정할 수 없다(`supersedes_id` 포함) | `price_records_immutable` |
| `superseded_at`은 정정 행이 있을 때 NULL → 정정본 `published_at` 한 번만 | `price_records_superseded_requires_correction` |
| 철회·정정 표시 시각은 공개 시각 이후 | `price_records_revoked_after_published`, `price_records_superseded_after_published`(CHECK) |
| 철회는 최종 상태다. 되돌리기·다시 철회 불가 | `price_records_revoked_is_final` |
| 철회된 가격은 정정할 수 없다. 다시 올리려면 새 가격 기록을 만든다(2026-12-11 사용자 결정) | `price_records_supersedes_not_revoked` |
| 이미 정정된 원본은 철회할 수 없다. 최신 정정본을 철회한다 | `price_records_revoke_not_superseded` |
| 새 기록은 철회·정정된 상태로 시작할 수 없다 | `price_records_insert_not_revoked`, `price_records_insert_not_superseded` |

순환이 없는 이유: 정정 대상은 정정 행보다 먼저 있어야 하고 `supersedes_id`는 바꿀 수 없다. 그래서 정정 그래프는 삽입 순서를 따른다. 한 INSERT 문장에서 두 행이 서로를 가리키면 앞 행의 대상이 아직 없어 거부된다(리뷰 1차 S1).

**시각의 의미**(재리뷰 1 S2): `created_at`·`published_at`·`superseded_at`·`revoked_at`은 클라이언트가 정하지 않는다. 실행 역할은 이 열들의 INSERT 권한이 없고(42501), 소유자가 값을 넣어도 트리거가 덮어쓴다. 값은 **정정 대상·철회 대상 행 잠금을 얻은 뒤의 `clock_timestamp()`**다. 트랜잭션 시작 시각(`now()`)을 쓰면, 먼저 시작한 READ COMMITTED 트랜잭션이 뒤에 커밋된 원본을 정정·철회할 때 정정본·철회 시각이 원본 공개 시각보다 앞섰다. 지금은 원본이 잠금 전에 커밋돼 있어야 하므로 `원본.published_at ≤ 정정본.published_at = 원본.superseded_at`, `published_at ≤ revoked_at`이 성립한다(테스트 `test_correction_and_revocation_never_precede_original`).
- 이 시각은 **커밋 시각이 아니다.** 시각이 더 이른 행이 더 늦게 커밋될 수 있다. 그래서 `published_at > 마지막 동기화 시각` 같은 증분 동기화 커서로 쓰면 늦게 커밋된 행을 영구히 놓친다. 표시·감사용으로만 쓴다(T09·F-11 넘김)
- 한 트랜잭션 안 여러 행은 서로 다른 시각을 갖는다(행마다 `clock_timestamp()`)

철회·정정 경합(리뷰 1차 S2): 정정 INSERT는 원본을 `FOR UPDATE`로 잠그고, 끝나면 원본의 `superseded_at`을 **갱신**한다. 철회도 원본 행을 갱신하므로 두 작업은 언제나 같은 행의 쓰기 충돌이다.

| 격리 수준 | 진 쪽의 결과 |
|---|---|
| READ COMMITTED(기본) | 잠금을 기다린 뒤 최신 행을 보고 `price_records_revoke_not_superseded` 또는 `price_records_supersedes_not_revoked`(23000) |
| REPEATABLE READ · SERIALIZABLE | 스냅샷 이후 다른 트랜잭션이 갱신한 행을 쓰려 해서 `40001`(serialization failure) |

어느 수준이든 한쪽만 커밋된다(테스트 `test_x4_*`, 세 수준 × 두 순서 × 잠금 대기/먼저 읽은 스냅샷). T08은 40001을 재시도 가능한 충돌(409)로 다룬다. `FOR UPDATE`를 빼면 READ COMMITTED에서 진 쪽의 오류가 `price_records_revoked_is_final`로 바뀌어 `test_x4_blocked_second_transaction_loses[read_committed-revoke]`가 실패한다(2026-12-11 확인).

### 가격 규칙 (T08, 2026-12-12 claude-main 계약 + 보완 1·2·3)

migration `20261213090000_t08_price_rules.sql`. T04 이력 트리거(불변·정정·철회)는 그대로 두고 그 위에 더한다. API 계약은 [contract 5.3절](../api/contract.md).

| 제약·객체 | 내용 |
|---|---|
| `price_sources_label_canonical` | 라벨 정규형 1~200자(T07 `app.is_canonical_text`) |
| `promotions_title_canonical`, `promotions_description_canonical` | 제목 1~200자, 설명 null 또는 1~1000자 정규형 |
| `promotions.replaces_id`, `promotions.confirm_key` | 기간 확정으로 만든 새 행사만 갖는다. `promotions_replaces_id_key`(한 행사는 한 번만 대체), `promotions_confirm_key_key`, `promotions_replaces_fkey`(`(replaces_id, store_id)` → 같은 마트 행사), `promotions_replaces_not_self`, `promotions_confirm_key_format`(가격 멱등 키와 같은 형식), `promotions_confirm_pair`(둘 다 null이거나 둘 다 값 + 기간 양쪽 있음). 두 열도 `promotions_immutable_columns`로 불변이고 실행 역할에 UPDATE 권한이 없다 |
| `price_records_revoke_reason_canonical` | 철회 사유 null 또는 1~500자 정규형 |
| `price_records_observed_at_min` | `observed_at >= 2020-01-01 00:00+09`. 미래 상한(서버 시각 + 5분)은 시각에 따라 바뀌어 CHECK에 둘 수 없으므로 API가 막는다 |
| `price_records_buy_free_max` | 구매·증정 수 ≤ 99(하한은 T04 `*_positive`) |
| `price_records_pack_count_range`, `price_records_quantity_range` | 입수 1~999, 내용량 < 10^9(상품과 같은 형식) |
| `price_records_conditions_allowed` | 키는 `description`(정규형 문자열 ≤200)·`card_issuer`(≤50)·`bundle_quantity`(정수 2~99)·`purchase_limit`(정수 1~99)만 |
| `price_records_conditions_by_type` | `MEMBER`·`CARD`는 `description` 필수, `REGULAR`는 `description` 금지, `card_issuer`는 `CARD`만, `bundle_quantity`는 `BULK`와 필요충분 |
| `price_records_promotion_iff_type` | **현재 기록**(정정·철회되지 않음)에서 `(price_type = 'PROMOTION') = (promotion_id IS NOT NULL)`(리뷰 1차 codex S2-2, 범위는 재리뷰 1 결정). T04는 행사가 → 행사 필수만 막아 비행사가에 행사가 붙을 수 있었고, 기간 확정이 그런 행을 행사 가격처럼 정정했다. 이제 행사에 연결된 현재 가격은 모두 행사가다. CHECK는 이름순으로 평가되어 행사 없는 행사가도 T04 `price_records_promotion_type_requires_promotion`보다 이 이름으로 먼저 잡힌다 |
| `price_records_period_range`, `promotions_period_range`, `price_records_observed_at_max` | 현재 기록·활성 행사의 비어 있지 않은 **각** 기간 끝값이 `2000-01-01T00:00Z` 이상 `2100-01-01T00:00Z` 미만(NULL 허용, 재리뷰 2에서 한쪽 기간도 양쪽 경계를 보도록 고침). 현재 기록의 `observed_at < 2100-01-01T00:00Z`(하한은 `price_records_observed_at_min`, 모든 행). API가 받는 시각 범위와 같아서, 현재 기록의 기간을 그대로 다시 보내는 정정이 막히지 않는다(재리뷰 1 S2-R3). 비활성 행사를 PATCH로 다시 활성화할 때도 걸린다(422 `["body","active"]` type `range`) |
| 트리거 `promotions_replaced_stays_inactive` (BEFORE UPDATE, `new.active`일 때) | 기간 확정으로 대체된 행사(다른 행사의 `replaces_id`가 가리킴)는 활성화할 수 없다. 23000, DETAIL `new_promotion_id`(리뷰 1차 codex S1-1). 재활성화가 기간 확정의 행 잠금을 기다린 뒤 실행되면 트리거의 조회는 READ COMMITTED 문장 단위 새 스냅숏이라 막 커밋된 새 행사를 본다(테스트 `test_reactivation_waiting_on_confirm_sees_replacement`). API PATCH도 행사 행을 `FOR UPDATE`로 잠근 뒤 대체 관계를 본다 |
| 트리거 `price_records_duplicate_current` (AFTER INSERT) | 같은 관측일·같은 내용의 현재 가격 거부. 23505, 제약 이름 `price_records_duplicate_current`, DETAIL `existing_price_id=<uuid>` |
| 인덱스 `price_records_current_observed_day_idx` | `(store_product_id, KST 관측일)`, 현재 기록만. 위 트리거 조회용(고유 아님) |

**BULK·MULTIBUY 금액과 받는 양**(4절 보완): `BULK`의 `sale_price`·`regular_price`는 `conditions.bundle_quantity`개 묶음 전체 금액이고, 받는 총량 = `quantity × pack_count × bundle_quantity`. `MULTIBUY`는 4절 그대로(`buy_count`개 지불, `buy_count + free_count`개 수령). 나머지 유형은 1개 금액(× 1). T09 단위가격 계산이 이 정의를 쓴다

**중복 판정을 고유 인덱스가 아니라 트리거로 한 이유**(보완 2 Q1)
- 키: 마트별 상품, 유형, 판매가, 정상가, 행사, 구매·증정 수, 내용량·단위·입수, 조건(jsonb 같음), 기간, KST 관측일. null끼리 같다. 출처·관측 시분초·작성자는 보지 않는다. 비교 대상은 현재 기록(철회·정정 안 됨)뿐이다
- 부분 고유 인덱스는 행을 넣는 즉시 검사하고 지연할 수 없다. 정정 INSERT 시점에 원본은 아직 현재 기록이다(원본의 `superseded_at`은 T04 AFTER 트리거가 나중에 채운다). 그래서 출처·시각만 고치는 정정이 원본과 충돌한다. 트리거는 정정 대상(`new.supersedes_id`)을 비교에서 빼므로 같은 시점 AFTER 트리거의 실행 순서(이름순)와 무관하다. 테스트 `test_duplicate_check_does_not_depend_on_trigger_order`가 트리거 이름을 바꿔 두 순서를 모두 확인한다
- 경합: 마트별 상품 단위 advisory 트랜잭션 잠금(`hashtextextended('price_records:'||store_product_id, 0)`)을 얻은 뒤 조회한다. **READ COMMITTED 전제**: 문장마다 새 스냅숏이므로 나중에 잠금을 얻은 쪽은 먼저 커밋된 상대를 본다(API는 READ COMMITTED만 쓴다). REPEATABLE READ에서는 스냅숏이 고정돼 보장하지 않는다. SERIALIZABLE은 읽기·쓰기 의존으로 40001(API 409 `retry`)이 된다. 테스트 `test_concurrent_duplicates_one_wins`
- **관측일 = `(observed_at at time zone interval '+09:00')::date`**: `timezone(interval, timestamptz)`는 IMMUTABLE이라 인덱스 식에 쓸 수 있고 시간대 DB 갱신에 영향받지 않는다. 한국은 1988년 이후 일광 절약 시간이 없고 2020년 이전 관측은 CHECK로 막으므로 `Asia/Seoul`과 결과가 같다
- 함수 `app.price_records_reject_duplicate_current()`는 `revoke all … from public`. 트리거 함수라 직접 호출할 일이 없다

**출처 행은 잠그지 않는다**(보완 2 승인): `FOR SHARE`에는 UPDATE 권한이 필요한데 실행 역할은 출처 UPDATE 권한이 없다. 출처의 마트·유형은 불변이고 삭제는 FK RESTRICT이므로, 한 번 본 출처의 판정이 커밋 전에 바뀌지 않는다(3절 "출처와 마트"). 다른 행 잠금 순서: 지역 → 마트 → 카테고리 → 상품군 → 상품 → 마트별 상품 → 행사(`apps/api/app/db/locks.py`)

### T08 이관 전 확인

T08 migration은 출처 라벨·행사 제목·설명을 API 정리 규칙(`app.clean_text`)으로 고친 뒤 제약을 건다. 철회 사유·가격 값은 고치지 않는다(철회된 행은 최종, 가격 행은 불변). 고칠 수 없는 행이 있으면 해당 이름의 제약으로 migration 전체가 실패하고, 같은 관측일 중복인 현재 가격이 이미 있으면 `price_records_duplicate_current`(23505)로 실패한다(합치거나 지우지 않는다). 운영 데이터에 적용하기 전에 T07 상태 DB에서 아래 쿼리가 모두 0행인지 본다(읽기만 한다).

```sql
-- 1) 정리해도 정규형이 아닌 출처 라벨·행사 제목·설명
select 'price_sources.label' c, id from app.price_sources
  where not app.is_canonical_text(coalesce(app.clean_text(label), label), 200)
union all select 'promotions.title', id from app.promotions
  where not app.is_canonical_text(coalesce(app.clean_text(title), title), 200)
union all select 'promotions.description', id from app.promotions
  where app.clean_text(description) is not null
    and not app.is_canonical_text(app.clean_text(description), 1000);
-- 2) 정규형이 아닌 철회 사유, 범위 밖 값(모든 행)
select id from app.price_records
  where (revoke_reason is not null and not app.is_canonical_text(revoke_reason, 500))
     or observed_at < timestamptz '2020-01-01 00:00:00+09'
     or buy_count > 99 or free_count > 99
     or pack_count not between 1 and 999
     or quantity >= 1000000000;
-- 3) 조건 키·형식·유형 위반
select id, price_type, conditions from app.price_records
  where jsonb_typeof(conditions) = 'object' and (
    (conditions - array['description', 'card_issuer', 'bundle_quantity', 'purchase_limit']) <> '{}'::jsonb
    or (conditions ? 'description' and (jsonb_typeof(conditions -> 'description') <> 'string'
        or not app.is_canonical_text(conditions ->> 'description', 200)))
    or (conditions ? 'card_issuer' and (jsonb_typeof(conditions -> 'card_issuer') <> 'string'
        or not app.is_canonical_text(conditions ->> 'card_issuer', 50)))
    or (conditions ? 'bundle_quantity' and not (jsonb_typeof(conditions -> 'bundle_quantity') = 'number'
        and conditions ->> 'bundle_quantity' ~ '^[0-9]{1,2}$'
        and (conditions ->> 'bundle_quantity')::int between 2 and 99))
    or (conditions ? 'purchase_limit' and not (jsonb_typeof(conditions -> 'purchase_limit') = 'number'
        and conditions ->> 'purchase_limit' ~ '^[0-9]{1,2}$'
        and (conditions ->> 'purchase_limit')::int between 1 and 99))
    or (price_type in ('MEMBER', 'CARD') and not conditions ? 'description')
    or (price_type = 'REGULAR' and conditions ? 'description')
    or (price_type <> 'CARD' and conditions ? 'card_issuer')
    or ((price_type = 'BULK') <> (conditions ? 'bundle_quantity')));
-- 4) 같은 관측일(KST)·같은 내용의 현재 가격 묶음
select store_product_id, (observed_at at time zone interval '+09:00')::date d, count(*)
  from app.price_records
  where revoked_at is null and superseded_at is null
  group by store_product_id, price_type, sale_price, regular_price, promotion_id, buy_count,
    free_count, quantity, quantity_unit, pack_count, conditions, valid_from, valid_until,
    (observed_at at time zone interval '+09:00')::date
  having count(*) > 1;
-- 5) 현재 기록 중 행사 연결 위반(비행사가에 행사, 행사가에 행사 없음)·기간 범위 밖
--    (비어 있지 않은 각 끝값마다 하한·상한 모두. 한쪽만 있는 기간도 잡는다)
select id, price_type, promotion_id, valid_from, valid_until from app.price_records
  where revoked_at is null and superseded_at is null
    and ((price_type = 'PROMOTION') <> (promotion_id is not null)
         or valid_from < timestamptz '2000-01-01 00:00:00+00'
         or valid_from >= timestamptz '2100-01-01 00:00:00+00'
         or valid_until < timestamptz '2000-01-01 00:00:00+00'
         or valid_until >= timestamptz '2100-01-01 00:00:00+00');
-- 6) 기간이 범위 밖인 활성 행사(같은 조건)
select id, valid_from, valid_until from app.promotions
  where active
    and (valid_from < timestamptz '2000-01-01 00:00:00+00'
         or valid_from >= timestamptz '2100-01-01 00:00:00+00'
         or valid_until < timestamptz '2000-01-01 00:00:00+00'
         or valid_until >= timestamptz '2100-01-01 00:00:00+00');
-- 7) 현재 기록 중 관측 시각이 2100년 이후이거나 지금 기준 미래(정정 때 그대로 다시 보내면 API가 거부)
select id, observed_at from app.price_records
  where revoked_at is null and superseded_at is null
    and (observed_at >= timestamptz '2100-01-01 00:00:00+00'
         or observed_at > now() + interval '5 minutes');
-- 8) 모든 행(정정·철회·비활성 포함)의 시각 중 API(Python datetime)가 읽을 수 없는 값.
--    ±infinity와 연도 1 미만·9999 초과. 세션 시간대 오프셋(최대 ±24시간)을 고려해 양쪽에 하루 여유를 둔다.
--    시각 값 자체는 꺼내지 않는다(꺼내는 쪽 드라이버가 같은 이유로 실패한다)
select 'price_records' as table_name, r.id, v.col from app.price_records r
  cross join lateral (values ('observed_at', r.observed_at), ('valid_from', r.valid_from),
    ('valid_until', r.valid_until), ('published_at', r.published_at),
    ('created_at', r.created_at), ('superseded_at', r.superseded_at),
    ('revoked_at', r.revoked_at)) v(col, t)
  where not isfinite(v.t)
     or v.t < timestamptz '0001-01-02 00:00:00+00'
     or v.t >= timestamptz '9999-12-31 00:00:00+00'
union all
select 'promotions', p.id, v.col from app.promotions p
  cross join lateral (values ('valid_from', p.valid_from), ('valid_until', p.valid_until),
    ('created_at', p.created_at), ('updated_at', p.updated_at)) v(col, t)
  where not isfinite(v.t)
     or v.t < timestamptz '0001-01-02 00:00:00+00'
     or v.t >= timestamptz '9999-12-31 00:00:00+00';
```

**8)이 1행이라도 내면 이관을 멈추고 claude-main에 보고한다.** 아래 B·C 정리로 끝내지 않는다: 정정·철회해도 원본 행은 이력으로 남고, 가격 상세·`state=all` 목록·정정본 상세가 정정 체인의 원본 시각을 읽다가 500이 된다(재리뷰 3 codex S2-R4). 원본을 보존하면서 읽히게 하는 표현 방식은 그때 정한다. 8)은 1)~7)과 달리 현재 기록으로 한정하지 않는다.

**5)·6) 범위를 현재 기록으로 한정한 이유**(재리뷰 1, claude-main 결정): 가격 기록은 불변 이력이라 정정·철회된 과거 행은 원래 모양 그대로 둔다. 그래서 `price_records_promotion_iff_type`·`price_records_period_range`·`price_records_observed_at_max`는 정정·철회되지 않은 행에만 적용하고, 5)·7)도 같은 범위만 본다. 기간 범위는 비어 있지 않은 **각 끝값마다** 하한·상한을 모두 본다(재리뷰 2 codex S1-R2: 시작만 2100년이거나 종료만 1999년인 한쪽 기간을 놓쳤다). 위반한 현재 기록은 아래 절차로 정정하거나 철회하면 과거 행이 되어 migration이 통과한다. 정정·철회 UPDATE(`superseded_at`·`revoked_at` 설정)는 행을 과거로 만들 뿐이라 이 CHECK에 걸리지 않는다. 행사는 정정 이력이 없고 기간이 불변(`promotions_immutable_columns`, 소유자에게도 적용)이라 "현재" = 활성 행사로 본다. 범위 밖 기간의 활성 행사는 비활성화하고, 필요하면 올바른 기간으로 새 행사를 등록한다.

처리 방법(아래 SQL 블록과 같은 순서)
- 5) 비행사가에 붙은 행사 → A(행사 연결을 뗀 정정) 또는 C(철회)
- 5) 비행사가의 범위 밖 기간 → B(범위 밖 끝값을 모름으로 바꾼 정정) 또는 C. **B는 비행사가 전용**이다(SQL이 `price_type <> 'PROMOTION'`인 행만 정정한다)
- 5) 행사 연결과 범위 밖 기간을 **함께** 가진 비행사가 → A를 적용한 뒤, A가 만든 새 기록 id로 B를 이어서 적용한다(재리뷰 3 claude-review 참고)
- 5)·6) **범위 밖 행사와 거기 연결된 현재 행사가** → 행사가를 C(철회)한 뒤 행사를 D(비활성화). 필요하면 API로 올바른 기간의 새 행사를 등록하고 새 행사가를 다시 입력한다. 행사가에 B를 쓰지 않는 이유: 비활성 행사에 연결된 채 행사와 다른 기간을 갖게 되어 "행사가 기간 = 행사 기간" 불변식이 깨진다(재리뷰 2 claude S3-R2-1)
- 7) 관측 시각 → C(철회)한 뒤 실제 관측 시각으로 API에서 다시 입력한다(올바른 시각을 서버가 알 수 없다)
- 8) → 정리하지 않고 이관을 멈춘다(위 굵은 글씨)

**이관 전 정리 절차**(소유자 연결, psql 변수 `bad`=문제 가격 id, `admin`=처리하는 관리자의 `admin_users.id`, `promotion`=문제 행사 id. 문 하나씩 필요한 것만 실행한다)

```sql
-- A) 정정: 행사 연결을 뗀 새 기록(비행사가에 붙은 행사)
insert into app.price_records (store_id, store_product_id, promotion_id, source_id, price_type,
  sale_price, regular_price, quantity, quantity_unit, pack_count, buy_count, free_count,
  conditions, observed_at, valid_from, valid_until, idempotency_key, created_by, supersedes_id)
select store_id, store_product_id, null, source_id, price_type,
  sale_price, regular_price, quantity, quantity_unit, pack_count, buy_count, free_count,
  conditions, observed_at, valid_from, valid_until, 't08-migrate:' || id, :'admin'::uuid, id
from app.price_records where id = :'bad'::uuid;
-- B) 정정(비행사가 전용): 범위 밖 기간 끝값을 모름(null)으로 바꾼 새 기록. 실제 기간을 알면 그 값을 넣는다
insert into app.price_records (store_id, store_product_id, promotion_id, source_id, price_type,
  sale_price, regular_price, quantity, quantity_unit, pack_count, buy_count, free_count,
  conditions, observed_at, valid_from, valid_until, idempotency_key, created_by, supersedes_id)
select store_id, store_product_id, promotion_id, source_id, price_type,
  sale_price, regular_price, quantity, quantity_unit, pack_count, buy_count, free_count,
  conditions, observed_at,
  case when valid_from < timestamptz '2000-01-01 00:00:00+00'
         or valid_from >= timestamptz '2100-01-01 00:00:00+00' then null else valid_from end,
  case when valid_until < timestamptz '2000-01-01 00:00:00+00'
         or valid_until >= timestamptz '2100-01-01 00:00:00+00' then null else valid_until end,
  't08-migrate:' || id, :'admin'::uuid, id
from app.price_records where id = :'bad'::uuid and price_type <> 'PROMOTION';
-- C) 철회(값을 살릴 수 없을 때, 범위 밖 행사에 연결된 행사가, 관측 시각 문제)
update app.price_records
  set revoked_at = now(), revoked_by = :'admin'::uuid, revoke_reason = 'T08 이관 전 정리'
  where id = :'bad'::uuid;
-- D) 범위 밖 기간의 활성 행사 비활성화
update app.promotions set active = false where id = :'promotion'::uuid;
```

T04 정정 트리거가 원본을 잠그고 `superseded_at`을 채운다. 철회된 원본은 정정할 수 없다(T04). 테스트 `tests/db/test_t08_migration_upgrade.py`가 이 블록을 문서에서 그대로 꺼내 T07 상태 DB에서 실행하고, 정정·철회·비활성화 뒤 migration이 성공하는 것과 그대로 두면 이름 붙은 제약으로 실패하는 것을 확인한다.

4)가 행을 내면 관리자가 같은 묶음에서 하나만 남기고 나머지를 철회한 뒤 적용한다(T04 철회는 migration 전에도 가능). 1)~3)은 모든 행에 걸리는 제약이라 정정·철회로 피할 수 없다. 출처·행사 텍스트(1)는 소유자가 직접 고치고, 가격 값(2·3)이나 철회된 행의 사유처럼 고칠 수 없는 값이면 claude-main과 상의한다. 5)·6)은 위 절차를 따른다.

## 5. 바코드

- `raw_code`: 입력·스캔한 원본 숫자열. ASCII 숫자 **8·12·13·14자리**만(`product_barcodes_raw_code_format`). 앞자리 0을 보존하려고 `text`. 하이픈·공백 제거 같은 입력 정리는 API(T07) 책임
- `gtin`: `app.normalize_gtin(raw_code)`로 만드는 생성 열. **GTIN-14로 왼쪽 0 채움**. UNIQUE(`product_barcodes_gtin_key`). 그래서 UPC-A `012345678905`와 EAN-13 `0012345678905`는 같은 `00012345678905`가 되어 두 번 들어가지 않는다
- 체크 숫자: `app.gtin_check_digit_valid(gtin)` CHECK(`product_barcodes_gtin_check_digit`)로 **DB에서 거부**한다. API도 같은 규칙으로 먼저 422를 낸다(T07, type `invalid_check_digit`)
- 입력 정리(T07 API): 앞뒤 공백 제거 → 안쪽 공백(U+0020)·하이픈 제거 → 8·12·13·14자리 ASCII 숫자. 전각 숫자·탭·밑줄은 422
- **매장 내 유통·쿠폰 번호 거부**(2026-12-12 사용자 결정, `product_barcodes_not_restricted` = `not app.gtin_is_restricted(gtin)`, API type `restricted_barcode`). 저울 라벨처럼 마트마다 같은 번호가 다른 상품이라 전역 UNIQUE 바코드로 받으면 오매칭이 된다. 판정은 GTIN-14 정규화 값 기준이라 같은 GTIN은 원문 길이와 관계없이 같은 판정이다
  - GTIN-14의 앞 6자리가 0이면 GTIN-8이다(GTIN-8을 14자리로 채우면 `000000` + 8자리. GS1 Prefix 표에서 GTIN-13의 `00000`으로 시작하는 범위는 GTIN-8과 겹치지 않게 비워 두었다). 이때 GTIN-8 첫 자리(14자리 중 **7번째**)가 `0`·`2`이면 RCN-8(회사·지역 내 번호)이라 거부한다
  - GTIN-12 부분(14자리 중 2번째가 `0`)의 **U.P.C. Company Prefix(3~8번째 자리)가 `001000`~`007999`**이면 회사 내부용 RCN-12(LAC·RZSC)라 거부한다. `000000`은 앞 6자리가 0이라 위 GTIN-8 규칙에서 함께 걸린다
  - 그 밖에는 2~4번째 자리(GTIN-13의 GS1 Prefix 세 자리. 지시 숫자 1~9인 묶음 코드도 같은 자리)로 판정한다: `020`~`029`(지역 내 RCN, 저울 라벨 등), `040`~`049`(회사 내 RCN), `050`~`059`(쿠폰), `200`~`299`(지역 내 RCN), `980`(환불 영수증), `981`~`984`(공통 통화 쿠폰), `99x`(쿠폰). UPC-A는 앞에 0이 붙어 number system 2·4·5가 `02x`·`04x`·`05x`로 걸린다. ISBN·ISSN(`977`~`979`)과 `985`~`989`는 허용한다
  - 근거: **GS1 General Specifications Release 26.0(2026-01 승인)** §2.1.11 "Fixed measure trade items – restricted distribution applications"(p.113~117)와 GS1 Prefix 목록. T07 리뷰 1차에서 원문을 직접 읽고 대조했다(codex S1-1)

    | GTIN-14 판정 위치 | 거부 범위 | 원문 근거 | 용도 |
    |---|---|---|---|
    | 앞 6자리 `000000` + 7번째 | `0`·`2` (GTIN-8 `0xxxxxxx`·`2xxxxxxx`) | §2.1.11.1 "RCN-8 Prefix 0 or 2", Table 2-27 | 회사 내부용 |
    | 2번째 `0` + 3~8번째 | `001000`~`007999` (RCN-12 `0 01000 …`~`0 07999 …`) | §2.1.11.3 "U.P.C. Company Prefixes 000000 and 001000 to 007999 are used in this feature", Figure 2-1(p.115) | 회사 내부용 LAC·RZSC(UPC-E로 표시) |
    | 2~4번째 | `040`~`049` (RCN-13 `04`, RCN-12 U.P.C. Prefix 4) | §2.1.11.2, Table 2-28 | 회사 내부용 |
    | 2~4번째 | `020`~`029`, `200`~`299` (RCN-13 `02`·`20`~`29`, RCN-12 Prefix 2) | §2.1.11.4 | 지역 내(저울 라벨 등) |
    | 2~4번째 | `050`~`059`, `99x`, `981`~`984`, `980` | GS1 Prefix 목록 | 쿠폰·환불 영수증 |

    Figure 2-1의 예시 값(LAC `001000000052`~`007999000097`, RZSC `001000001004`~`005000009992`, Velocity `000000000000`~`000000009997`)은 모두 거부된다. 경계값(`000999`·`001000`·`007999`·`008000`)·Python↔DB 판정 일치는 `tests/db/test_product_api.py`
- 한 상품에 바코드 여러 개 허용

## 5.1 수집·수집 이미지 (T11, 2026-12-14)

> 상태: 구현(2026-12-14), 리뷰 1차 수정 반영(미병합 migration을 고쳐 공유 DB에 재적용 — 표 2개·함수만 다시 만듦, 사전·사후 공지). API 계약은 [contract 5.5절](../api/contract.md). migration [`20261214090000_t11_collections.sql`](../../supabase/migrations/20261214090000_t11_collections.sql). 테스트 `tests/db/test_collection_api.py`·`test_collection_storage_privacy.py`, 카탈로그는 `test_privileges.py`·`test_contract.py`·`test_migration_chain.py`(T04 → T06 → T07 → T08 → T11, 임시 DB에는 `storage.buckets` 최소 대역을 만든다)

PLAN ERD의 `COLLECTION_ITEM`은 AI가 뽑은 **가격 항목**(T13~)이라 이미지는 별도 표 `collection_images`로 둔다. `price_records.collection_item_id`는 여전히 만들지 않는다(collection_items migration에서).

**`collections`** — 수집 1건(이미지 1~10장)

| 열 | 타입 | 규칙 |
|---|---|---|
| `id` | uuid PK | |
| `collection_type` | text | `FLYER`·`RECEIPT`·`PRICE_TAG`(`collections_type_known`) |
| `store_id` | uuid | FK `stores` RESTRICT, NOT NULL |
| `status` | text | `UPLOADING`·`UPLOADED`·`CANCELLED`(`collections_status_known`). T13·T14가 이 CHECK를 새 migration에서 넓힌다 |
| `image_count` | smallint | 1~10(`collections_image_count_range`) |
| `idempotency_key` | text | UNIQUE(`collections_idempotency_key_key`), 8~128자 `[A-Za-z0-9._:-]`(`collections_idempotency_key_format`) |
| `created_by` | uuid | FK `admin_users` RESTRICT, NOT NULL |
| `uploaded_at` | timestamptz | `status = UPLOADED`(이후 상태 포함)면 NOT NULL |
| `cancelled_at`, `cancelled_by` | timestamptz, uuid | 둘 다 있거나 둘 다 없음. `status = CANCELLED` ⇔ 있음(`collections_cancelled_consistent`). `cancelled_by` FK `admin_users` |
| `review_completed_at` | timestamptz | 검수가 끝난 시각(`COMPLETED`·`REJECTED`). 전이 트리거가 쓴다(T17, 5.8절) |
| `originals_delete_after` | timestamptz | 보관 판단 = `review_completed_at` + 30일(30 × 24시간). `review_completed_at`과 둘 다 있거나 둘 다 없음, 있으면 `>` 검수 완료(`collections_retention_consistent`). 열로 저장하는 이유: 건별 보류·연장이 생겨도 T14 쿼리는 이 열만 본다 |
| `created_at`, `updated_at` | timestamptz | `updated_at`은 `app.touch_updated_at` |

- 불변: `collection_type`·`store_id`·`image_count`·`idempotency_key`·`created_by`(열 권한으로 막고, 소유자 수정은 트리거 `collections_immutable_columns`로 막는다 — T06~T08과 같은 방식)
- 상태 전이 트리거 `collections_status_transition`: `UPLOADING → UPLOADED | CANCELLED`만. `CANCELLED`는 끝. 같은 상태로의 UPDATE는 허용(멱등). `UPLOADED`로 바꿀 때 슬롯이 `image_count`개이고 모두 `VERIFIED`인지 DB도 확인한다(API가 먼저 409 `images_not_verified`). T14가 전이 표를 넓힌다
- 인덱스: 목록 `collections_created_idx (created_at desc, id desc)`, 필터 `collections_store_created_idx (store_id, created_at desc, id desc)`, FK `collections_created_by_idx`·`collections_cancelled_by_idx`

**`collection_images`** — 이미지 슬롯(생성 때 `image_count`개를 한 트랜잭션에서 만든다)

| 열 | 타입 | 규칙 |
|---|---|---|
| `id` | uuid PK | |
| `collection_id` | uuid | FK `collections` RESTRICT |
| `position` | smallint | 1~10, `(collection_id, position)` UNIQUE(`collection_images_position_key`) |
| `status` | text | `PENDING`·`VERIFIED`(`collection_images_status_known`) |
| `upload_id` | uuid | 현재 업로드 시도. 검증 거부·다시 올리기(replace) 때 새 값 |
| `original_path` | text | `originals/{collection_id}/{id}/{upload_id}`와 같아야 함(`collection_images_original_path_format`) |
| `display_path` | text | `VERIFIED`면 `display/{collection_id}/{id}/{upload_id}.jpg`, 아니면 null |
| `format` | text | `JPEG`·`PNG`·`WEBP`·`HEIC` |
| `byte_size` | integer | 1~15,728,640 |
| `sha256` | text | `^[0-9a-f]{64}$` |
| `width`, `height` | integer | 둘 다 있거나 둘 다 없음. 있으면 > 0, `width::bigint * height` ≤ 50,000,000(`collection_images_pixels_range` — 한쪽만 NULL이면 범위 식이 UNKNOWN으로 통과하므로 따로 막는다, 리뷰 1차 S2-3) |
| `verified_at` | timestamptz | |
| `last_rejection` | text | null 또는 contract 5.5.3의 verify 거부 type |
| `released_at` | timestamptz | 수집 취소 때 DB 트리거가 기록. 중복 판정에서 뺀다 |
| `created_at`, `updated_at` | timestamptz | |

- `collection_images_verified_consistent`: `VERIFIED` ⇔ `format`·`byte_size`·`sha256`·`width`·`height`·`display_path`·`verified_at`이 모두 있음. `PENDING`이면 모두 null
- **중복 방지**: 부분 고유 인덱스 `collection_images_sha256_key` = `(sha256) where sha256 is not null and released_at is null`. 동시 verify 경합도 DB가 막는다(23505 → 409 `duplicate_image`). 보관 기한 삭제(T14) 뒤에도 행이 남아 같은 이미지를 다시 받지 않는다. 반려한 수집의 이미지는 취소처럼 푼다(T16, 5.7절)
- 슬롯 수 = `image_count`는 API가 생성 트랜잭션에서 지킨다. DB는 `UPLOADED` 전이 때 확인한다
- 취소 전이와 중복 해제는 한 규칙(리뷰 1차 S2-3): 트리거 `collections_release_images`(AFTER UPDATE OF status, `CANCELLED`가 될 때)가 같은 트랜잭션에서 그 수집의 이미지 `released_at`을 채운다. `collection_images_status_rules`는 `released_at`이 수집이 `CANCELLED`일 때만 null → 값으로 바뀌게 하고 되돌리지 못하게 한다. 새 슬롯은 `PENDING`·미해제로만 넣는다(INSERT도 검사)
- 트리거 `collection_images_status_rules`: `PENDING → VERIFIED`는 수집이 `UPLOADING`일 때만. `VERIFIED`가 된 검증 결과(경로·형식·크기·sha256·픽셀·시각·`last_rejection`)는 바꿀 수 없고 `released_at`만 바뀐다(보관 기한 삭제 표시는 T14가 넓힌다). `collection_id`·`position`은 불변(`collection_images_immutable_columns`)
- 행은 지우지 않는다(취소도 상태로 남긴다)

**권한**(6절 표에 추가): `anon`·`authenticated`·`service_role`·PUBLIC 없음. `app_api`:
- `collections`: SELECT, INSERT, UPDATE(`status`, `uploaded_at`, `cancelled_at`, `cancelled_by`). 보관 열은 전이 트리거만 쓰므로 UPDATE 권한을 주지 않는다(T17)
- `collection_images`: SELECT, INSERT, UPDATE(`status`, `upload_id`, `original_path`, `display_path`, `format`, `byte_size`, `sha256`, `width`, `height`, `verified_at`, `last_rejection`, `released_at`). DELETE 없음
- RLS 켬, 정책 `app_api_all`. 새 트리거 함수는 `revoke all … from public`

**Storage**(DB 밖이지만 같은 migration): 버킷 `collection-images` 행을 `storage.buckets`에 넣는다(`public = false`, `file_size_limit = 15728640`, `allowed_mime_types` 5개). `storage.objects`에 이 버킷 정책을 두지 않는다. 테스트: (1) 버킷 설정값, (2) `storage.objects`·`storage.buckets`에 anon·authenticated가 이 버킷 행을 보거나 쓰게 하는 정책이 없음(`pg_policies`), (3) publishable key·로그인 사용자 토큰으로 Storage REST 목록·다운로드·업로드·서명 발급이 모두 실패, (4) 서버 비밀 키로는 됨. 테스트 객체는 끝에 지운다

## 5.2 가린 영수증 (T12, 2026-12-20)

> 상태: 구현(2026-12-20, 공유 DB 적용 — 사전·사후 공지). API 계약은 [contract 5.6절](../api/contract.md). migration [`20261220090000_t12_redaction.sql`](../../supabase/migrations/20261220090000_t12_redaction.sql). 테스트 `tests/db/test_redaction_api.py`(DB 규칙·API·차단), 카탈로그는 `test_privileges.py`·`test_contract.py`·`test_migration_chain.py`(T04 → … → T11 → T12)

`collection_images`에 **가린 본**(검은 상자로 가린 사본) 열을 더한다. 새 표는 없다. 가린 본 1개 = 이미지 1행의 열 묶음이다(이미지마다 최신 1개만, 옛 것은 DB에 남기지 않는다).

| 열 | 타입 | 규칙 |
|---|---|---|
| `redaction_id` | uuid | 현재 가린 본의 id. 경로 일부. 가릴 때마다 새 값(5.5의 `upload_id`와 같은 역할 — 낙관적 대조의 기준) |
| `redaction_path` | text | `redacted/{collection_id}/{id}/{redaction_id}.jpg`와 같아야 함(`collection_images_redaction_path_format`) |
| `redaction_boxes` | jsonb | 배열 0~50개. 각 요소 `{x, y, width, height}` 숫자, display 기준 0~1 정규화(`collection_images_redaction_boxes_shape`) |
| `redaction_no_pii` | boolean | "개인정보 없음 확인". 상자 0개 ⇔ true(`collection_images_redaction_no_pii_consistent`) |
| `redaction_sha256` | text | 가린 본 바이트의 `^[0-9a-f]{64}$`. 외부 전송 전 재확인용(contract 5.6.5) |
| `redacted_at` | timestamptz | |
| `redacted_by` | uuid | FK `admin_users` RESTRICT, 인덱스 `collection_images_redacted_by_idx` |

- **전부 있거나 전부 없음**(`collection_images_redaction_all_or_none`): 7열 모두 null이거나 모두 값이 있다. 일부만 채워 "가렸다고 표시만" 하는 상태를 DB가 거부한다
- `redaction_boxes` 요소 검사(`collection_images_redaction_boxes_shape`)는 DB에서도 API와 같은 규칙을 본다: 배열 0~50개, 요소는 객체이고 키는 `x`·`y`·`width`·`height`만, 네 값 모두 숫자, 0 ≤ `x`·`y` < 1, `width`·`height` > 0, `x+width`·`y+height` ≤ 1.000000001. `jsonb_path_exists`(lax)로 "규칙을 어기는 요소가 있는가"를 묻는다 — 키가 없거나 타입이 다르면 비교가 거짓이 되어 위반으로 잡힌다. lax는 원소가 배열이면 풀어서 보므로(`[[상자]]`·`[[]]`가 통과했다) 원소가 모두 객체인지는 `strict $[*] ? (@.type() != "object")`로 따로 본다(리뷰 1차 S2-3, 미병합 migration을 고쳐 공유 DB에서 이 제약만 다시 만듦 — 사전·사후 공지). 합 비교는 numeric(JSON 십진 표현 그대로)이고 API도 같은 십진 값으로 비교한다
- **트리거**: 이 7열은 `collection_images_status_rules`가 **이미지 `VERIFIED`·미해제이고 수집이 `UPLOADED`일 때만** 바뀌게 한다(null → 값, 값 → 다른 값, 값 → null 모두). 다른 상태에서는 거부(23000). T13이 `UPLOADED` 뒤 상태(`PROCESSING` 등)를 추가할 때 이 허용 상태를 같이 정한다 — 처리 시작 뒤에는 변경 불가가 기본(T13 처리: 5.3절, 수집 행 `FOR SHARE`). 기존 불변 규칙(검증 결과 열 불변, `released_at` 전이)은 그대로
- 수집 취소(`UPLOADING` → `CANCELLED`)는 가린 본이 없는 상태에서만 일어난다(가림은 `UPLOADED`에서만). `UPLOADED` 이후의 취소는 T14·T16이 정하고 `redacted/` 객체 삭제를 포함한다
- 행·열은 지우지 않는다. DELETE(해제)는 7열을 null로 되돌리는 UPDATE다
- 인덱스: FK `collection_images_redacted_by_idx`. 가린 본으로 조회하지 않는다(이미지 id로 접근)

**권한**: `app_api`에 `collection_images`의 UPDATE 열 7개를 추가한다(`redaction_id`·`redaction_path`·`redaction_boxes`·`redaction_no_pii`·`redaction_sha256`·`redacted_at`·`redacted_by`). INSERT(생성)는 이 열들을 채우지 않는다(null만). RLS·정책(`app_api_all`)·`revoke` 기존 방식 그대로. 새 함수는 `revoke all … from public`.

**Storage**: 버킷 `collection-images`(T11)에 `redacted/` 접두사를 쓴다. 새 버킷·정책은 없다(정책 없음 유지, `anon`·`authenticated`는 여전히 접근 불가). 가린 본 객체는 `image/jpeg`만.

**T14로 넘김**: contract 5.6.6의 보관·고아·취소 규칙. 이 migration은 객체를 지우지 않는다.

## 5.3 AI 추출: 수집 처리 상태·추출 후보 (T13, 2026-12-21)

> 상태: 구현(2026-12-21, claude-2). CI api-db 통과(run 50712887729), 듀얼 리뷰·재리뷰 반영 후 main 병합. 공유 DB에는 적용하지 않았다. API 계약은 [contract 5.7절](../api/contract.md). migration [`20261221090000_t13_extraction.sql`](../../supabase/migrations/20261221090000_t13_extraction.sql). 테스트 `tests/db/test_extraction_api.py`, 카탈로그 `test_privileges.py`(표 목록)·`test_migration_chain.py`(T04 → … → T12 → T13)

**수집(`collections`) 상태 확장**: `UPLOADING`·`UPLOADED`·`CANCELLED` + `PROCESSING`·`PENDING_REVIEW`·`FAILED`(`collections_status_known`).

| 열 | 타입 | 규칙 |
|---|---|---|
| `processing_started_at` | timestamptz | `PROCESSING`·`PENDING_REVIEW`·`FAILED` ⇔ 값 있음 |
| `processed_at` | timestamptz | `PENDING_REVIEW`·`FAILED` ⇔ 값 있음, ≥ `processing_started_at` (`collections_processing_consistent`) |
| `failure_reason` | text | `FAILED` ⇔ 값 있음(`collections_failure_consistent`). 열거: AI 사유 11개 + 관문 차단 사유 14개(`collections_failure_reason_known`, contract 5.7.2·5.6.5) |
| `extraction_model` | text | `PENDING_REVIEW`면 필수, `FAILED`면 선택(부르기 전에 막혔으면 null), 그 밖 null(`collections_extraction_model_consistent`) |
| `extracted_store_name`·`extracted_observed_at`·`extracted_promotion_start`·`extracted_promotion_end` | text | 문서에서 읽은 원문(형식 오류도 그대로). `PENDING_REVIEW` 밖에서는 null(`collections_extracted_consistent`) |

**상태 전이**(`collections_status_transition` 교체): `UPLOADING → UPLOADED | CANCELLED`(기존), `UPLOADED → PROCESSING`, `PROCESSING → PENDING_REVIEW | FAILED`. 그 밖은 23000. `PENDING_REVIEW`로 바꾸려면 후보가 1개 이상이어야 한다(빈 결과는 `FAILED no_items`). `PENDING_REVIEW`·`FAILED`·`CANCELLED`는 T13에서 끝(재시도·되돌리기는 T14a가 넓혔다 — 5.4절, 승인·반려는 T16).

**처리 열 고정**(`collections_extraction_columns`, 새 트리거): 위 8열은 상태가 바뀌는 UPDATE에서만 바뀐다(결과·사유·시각을 나중에 고쳐 쓰지 못함). `PROCESSING`에서 나갈 때 `processing_started_at`은 그대로여야 한다.

**가린 본 고정**(`collection_images_status_rules` 교체): T12 규칙 그대로 + 가린 본 7열이 바뀔 때 수집 행을 **`FOR SHARE`로 읽어** `UPLOADED`인지 본다. 그래서
- `PROCESSING` 이후에는 가린 본 설정·교체·해제가 거부된다(23000, API는 409 `not_redactable`)
- 전이(`UPLOADED → PROCESSING` UPDATE)가 커밋되기 전에 시작한 가린 본 변경은 전이의 행 잠금을 기다린 뒤 READ COMMITTED 재확인으로 바뀐 상태를 보고 거부된다. 반대로 가린 본 변경이 먼저 잠그면 전이가 그 커밋을 기다린다. 결과: **전이 커밋 뒤 관문(`load_ai_inputs`)이 읽는 가린 본은 더 바뀌지 않는다**(T12 남은 경합의 해소, contract 5.6.5)
- 잠금은 가린 본 열이 바뀔 때만 잡는다(검증·취소 UPDATE에는 더하지 않는다)

**추출 후보 `collection_items`**(새 표, 검수 전 후보 — 공개 가격이 아니다, BR-005):

| 열 | 타입 | 규칙 |
|---|---|---|
| `id` | uuid PK | |
| `collection_id` | uuid | FK `collections` RESTRICT. 인덱스는 `unique (collection_id, item_no)`가 맡는다 |
| `item_no` | smallint | 1~500, 수집 안 순서 |
| `status` | text | `PENDING_REVIEW`로만 넣는다. 검수 상태는 5.7절(T16) |
| `product_name`·`brand`·`quantity_unit`·`barcode`·`condition_description` | text | 원문. 알 수 없는 단위·틀린 바코드도 그대로 |
| `quantity` | numeric | 0·음수도 그대로 |
| `pack_count`·`buy_count`·`free_count`·`bundle_quantity` | integer | 범위 밖도 그대로 |
| `price_type` | text | null 또는 7종(`collection_items_price_type_known`) |
| `sale_price`·`regular_price` | bigint | 0·음수·상한 초과도 그대로(범위는 검수 오류, contract 5.7.4) |
| `evidence_images` | smallint[] | 1~10개, null 없음, 각 1~10(`collection_items_evidence_shape`). 수집의 장 수 이내는 트리거 |
| `uncertain_fields` | text[] | 품목 필드 이름 13개의 부분집합(`collection_items_uncertain_known`) |
| `created_at` | timestamptz | |

- **값 범위 CHECK를 두지 않는다**: 사용자 결정(2026-12-21) "범위 위반은 버리지 않고 검수 오류로 표시". 모양(타입·근거 번호·열거)만 DB가 막는다
- **삽입 규칙**(`collection_items_insert_rules`): 수집이 `PROCESSING`일 때만(수집 행 `FOR SHARE` — 결과 저장과 상태 전이의 순서를 맞춤), `status = 'PENDING_REVIEW'`, 근거 번호 ≤ `image_count`
- `app_api`: SELECT + INSERT(위 열, `status`·`created_at` 제외). DELETE 없음(UPDATE는 T16이 열 단위로 줬다, 5.7절). RLS·정책 `app_api_all`

**`price_records.collection_item_id`**(1절 약속): uuid null, FK `collection_items` RESTRICT, 인덱스 `price_records_collection_item_id_idx`(T17에서 유일 인덱스 `price_records_collection_item_id_key`로 교체). 기존 행은 null. `app_api` INSERT 권한은 공개(T17, 5.8절)가 준다. `price_records_guard_update`가 `to_jsonb` 비교라 새 열도 불변이다.

**권한**: `collections` UPDATE 열 8개 추가. 새 함수 `collection_items_insert_rules`·`collections_extraction_columns`는 `revoke all … from public`.

## 5.4 AI 추출 안정화: 시도·재시도·만료·비용 원장 (T14a, 2026-12-22)

> 상태: 구현(2026-12-22, claude-2). CI api-db 통과(run 50738132022), 듀얼 리뷰 1차 수정 중. 공유 DB에는 적용하지 않았다. API 계약은 [contract 5.8절](../api/contract.md). migration [`20261222090000_t14a_extraction_recovery.sql`](../../supabase/migrations/20261222090000_t14a_extraction_recovery.sql). 테스트 `tests/db/test_extraction_recovery_api.py`·`test_extraction_api.py`, 단위 `tests/test_extraction_budget.py`·`test_extraction_provider.py`

**시도 `extraction_attempts`**(새 표): `PROCESSING` 전이 1회 = 1행.

| 열 | 타입 | 규칙 |
|---|---|---|
| `id` | uuid PK | 시도 식별자(앱이 만든다). `unique (id, collection_id)` — 아래 복합 FK용 |
| `collection_id` | uuid | FK `collections` RESTRICT, 인덱스 `(collection_id, started_at)` |
| `started_at` | timestamptz | 기본 now() |
| `created_at` | timestamptz | 기본 now()(모든 표 공통 규칙, `test_contract`) |
| `budget_month` | date | 시도 시작의 KST 달력 월 1일(`extraction_attempts_month_first_day`). 예약·정산 귀속 월(대체 호출 포함) |
| `called` | boolean | 관문을 통과해 외부 호출까지 감. **수집당 `called` 3회가 한도** |
| `key_fingerprint` | text | 호출에 쓴 키의 sha256 앞 12자(16진, `extraction_attempts_fingerprint_shape`). 키는 저장하지 않는다. Mock은 null |
| `finished_at`·`outcome`·`failure_reason`·`extraction_model` | | 끝나면 함께 채운다(`extraction_attempts_finished_consistent`: 끝남 ⇔ outcome, 사유 ⇔ `FAILED`, 끝 ≥ 시작). 사유 열거는 수집과 같다. 처리 중·결과 불명은 모두 null |

**수집 열 추가** `current_attempt_id`: 지금(또는 마지막) 시도. 복합 FK `(current_attempt_id, id)` → `extraction_attempts (id, collection_id)` — 다른 수집의 시도를 가리킬 수 없다. 시도 → 수집 FK와 서로 물려 있어 **NO ACTION·`deferrable initially deferred`**(테스트 정리가 한 트랜잭션에서 둘 다 지울 수 있게. 실행 역할은 DELETE 권한이 없다, `test_contract`는 NO ACTION을 허용). `collections_current_attempt_consistent`: `UPLOADING`·`UPLOADED`·`CANCELLED`에서는 null. `PROCESSING`에서 null을 막지는 않는다(T13 테스트가 실행 역할로 직접 전이하는 경로, 앱은 항상 채운다 — 결과 저장 조건에서 null은 어떤 시도와도 맞지 않는다). 인덱스 `(current_attempt_id, id)`.

**`failure_reason` 열거 확장**: + `expired`(수집·시도 모두).

**상태 전이 확장**(`collections_status_transition` 교체):
- `FAILED → PROCESSING`(재시도): 직전 사유가 `timeout`·`rate_limit`·`upstream_error`·`network_error`·`auth_error`·`save_failed`·`expired`·`invalid_structure`·`no_items`일 때만. `auth_error`의 키 교체 확인은 API가 한다(키 지문은 서버 설정)
- `FAILED → UPLOADED`(되돌리기): 직전 사유가 관문 차단 사유 14종일 때만
- `→ PROCESSING`은 그 수집의 `called` 시도가 3회 미만일 때만(API 판정을 DB가 한 번 더 막는다)
- `PENDING_REVIEW` 다음은 수집 반려뿐(T16, 5.7절), `CANCELLED`는 끝. `refusal`·`incomplete`·`empty_response`의 `FAILED`도 끝

**처리 열 고정**(`collections_extraction_columns` 교체): 같은 상태 UPDATE에서 바뀔 수 없는 열에 `current_attempt_id`를 더했다. `current_attempt_id`는 새 상태가 `PROCESSING`(새 시도)·`UPLOADED`(되돌리기, 비움)일 때만 바뀐다 — 처리 중·끝난 뒤 다른 시도로 바꿔 끼우지 못한다.

**비용 원장 `ai_budget_months`**(새 표): `month` date PK(1일), `reserved_micro`·`used_micro` bigint ≥ 0(micro-USD), `created_at` 기본 now(). 예약·정산은 이 행을 `FOR UPDATE`로 잠가 줄을 선다.

**호출별 기록 `ai_usage_logs`**(새 표, PLAN의 `ai_usage_logs`):

| 열 | 규칙 |
|---|---|
| `attempt_id`·`call_no` | FK 시도 RESTRICT, `unique (attempt_id, call_no)`, `call_no` 1(기본)·2(대체) |
| `budget_month` | FK `ai_budget_months` RESTRICT, 인덱스 |
| `model`·`reserved_micro` | 예약한 모델·최대 예상액 |
| `status` | `RESERVED` → (`APPROVED`: 대체 호출 송신 승인, 수집 행 잠금 안에서) → `SETTLED`(비용 확정) 또는 `RELEASED`(호출 안 함·보내지 않음). 조건부 갱신이라 같은 정산이 두 번 반영되지 않는다 |
| `input_tokens`·`output_tokens`·`cost_micro`·`settled_at` | `cost_micro` ⇔ `SETTLED`, `settled_at` null ⇔ `RESERVED`·`APPROVED`(`ai_usage_logs_status_consistent`). 키·이미지·응답은 저장하지 않는다 |

- 원장 불변식(앱이 지킨다, 같은 트랜잭션): `reserved_micro` = 그 달 `RESERVED`·`APPROVED` 행 예약액 합, `used_micro` = `SETTLED` 행 비용 합. DB 트리거로 강제하지는 않았다
- 시도 행의 끝 4열을 한 번만 채우는 것, `PROCESSING`에서 `current_attempt_id`를 채우는 것도 트리거가 아니라 **앱 트랜잭션이 지킨다**(실행 역할의 열 권한으로 범위만 좁힘)
- `budget_month`는 앱이 넘긴 시각(운영은 DB `now()`)을 `at time zone 'Asia/Seoul'`로 바꿔 계산한다. 세션 시간대와 무관
- 만료(수집 행 잠금 안)는 보내지 않은 것이 확실한 예약을 같은 트랜잭션에서 해제한다: `called = false` 시도는 전부, 호출한 시도는 `RESERVED` 대체 예약. 보냈을 수 있는 기본 예약·`APPROVED` 대체 예약은 남는다(사용으로 본다). 늦게 온 응답의 정산은 만료 뒤에도 허용
- 잠금 순서: 수집 → 호출 기록 → 월 원장(만료·승인), 호출 기록 → 월 원장(정산·해제). 순환 없음

**권한**: `collections` UPDATE `current_attempt_id`. 시도: SELECT, INSERT(`id`·`collection_id`·`budget_month`), UPDATE(`called`·`key_fingerprint`·끝 4열). 원장: SELECT, INSERT(`month`), UPDATE(두 금액). 호출 기록: SELECT, INSERT(시도·호출·월·모델·예약액), UPDATE(상태·토큰·비용·정산 시각). DELETE 없음. 세 표 RLS·정책 `app_api_all`.

**기존 행 이관**: T13 migration은 공유 DB에 적용된 적이 없어(5.3절) 시도 기록 백필은 하지 않았다. 혹시 남은 `PROCESSING`·`FAILED` 행은 `current_attempt_id` null·시도 0회로 보인다(만료·재시도는 동작, 시도 한도는 그 뒤부터 셈).

## 5.5 저장소 정리: 만료 취소 사유·보관 기한 삭제 기록 (T14b, 2026-12-21)

migration `20261223090000_t14b_storage_cleanup.sql`. 동작은 [API 계약 5.9절](../api/contract.md). 테스트 `apps/api/tests/db/test_storage_cleanup_api.py`(DB 규칙 포함)

**`collections`**:

| 열·규칙 | 내용 |
|---|---|
| `cancel_reason` text null | 취소 사유. null = 관리자 취소(`cancelled_by` 있음), `'expired'` = 정리 실행의 `UPLOADING` 24시간 초과 만료(`cancelled_by` null). CHECK `collections_cancel_reason_known`(null 또는 `'expired'`) |
| CHECK `collections_cancelled_consistent`(바꿈) | `CANCELLED` ⇔ `cancelled_at` 있음. 취소 전에는 `cancelled_by`·`cancel_reason` 둘 다 null. 취소 뒤에는 둘 중 **정확히 하나**(취소자 또는 사유). T11의 "취소자 필수"를 넓혔다 |
| 트리거 `collections_cancellation_fixed`(BEFORE UPDATE, 함수 `app.collections_cancellation_fixed()`) | `cancelled_at`·`cancelled_by`·`cancel_reason`은 `UPLOADING` → `CANCELLED` 전이에서만 바뀐다(그 뒤 고치기·되돌리기 거부) |
| 인덱스 | `collections_uploading_created_idx (created_at, id) where status = 'UPLOADING'`(만료 대상), `collections_delete_after_idx (originals_delete_after, id) where originals_delete_after is not null`(보관 기한 대상) |

**`collection_images`**: `original_deleted_at`·`display_deleted_at`·`redaction_deleted_at` timestamptz null — 보관 기한 삭제가 **확인된** 변형의 기록. `content`는 이 열이 있는 변형만 410(없으면 객체 누락 404와 구분). `app.collection_images_status_rules()`(T11·T12·T13 규칙 함수)를 바꿔 더한 규칙:

- INSERT는 세 열 null
- 한 열은 null → 값 **한 번만**(되돌리기·바꾸기 거부), `VERIFIED` 이미지에서만
- 그 수집의 `originals_delete_after`가 있고 `<= now()`(수집 행 `FOR SHARE`로 기한 변경과 줄을 선다)
- `redaction_deleted_at`은 추가로 수집 유형이 `RECEIPT`가 아니고 현재 가린 본이 있을 때만(영수증 가린 본은 남긴다)
- 오류 제약 이름은 기존과 같은 `collection_images_status_rules`
- 행·`sha256`·경로·`released_at`은 그대로(삭제 뒤에도 중복 검사 유지)

**권한**: `app_api`에 `collections` UPDATE `cancel_reason`, `collection_images` UPDATE 세 삭제 기록 열을 더한다. 바꾼·새 함수는 `revoke all … from public`. RLS·정책 그대로.

**이관**: 기존 취소 행은 모두 `cancelled_by`가 있어 바뀐 CHECK를 그대로 만족한다. 기존 이미지 행은 세 열 null.

## 5.6 참고 시세: 수집 기록·참고 품목·참고 가격 (T18, 2026-12-22)

migration `20261224090000_t18_reference_prices.sql`. 계약은 [contract 5.11절](../api/contract.md). 공공 값(참가격·KAMIS)은 지역 실판매가와 **섞지 않는다(BR-010)**: 세 표는 `price_records`·`price_sources`·`stores`·`store_products`·`products`와 FK가 없고 그쪽도 이 표를 참조하지 않는다(테스트 `test_reference_tables_have_no_link_to_regional_price_tables`). 표준 상품과의 매핑 열도 만들지 않는다(자동 매칭 금지, T27).

| 표 | 열 | 규칙 |
|---|---|---|
| `source_sync_logs` | `source_type`(KAMIS·KCA, 일반 형식 `^[A-Z][A-Z0-9_]{1,31}$`만 검사 — 다른 영역 제약 없음), `origin`(live·mock), `status`(RUNNING·SUCCEEDED·FAILED), `requested_by`(→ admin_users), `observed_on`, `item_count`·`inserted_count`·`updated_count`·`unchanged_count`, `error_code`(소문자 코드만), `started_at`, `finished_at`, `created_at` | 상태↔열 일관성 CHECK(성공=건수 있음·합계 일치·오류 코드 없음, 실패=오류 코드 있음·건수 없음, RUNNING=끝난 시각 없음). **(source_type, origin)당 RUNNING은 하나**(부분 유일 인덱스 `source_sync_logs_one_running`). FK 선두 인덱스 `source_sync_logs_requested_by_idx`. 트리거 `source_sync_logs_guard`: `RUNNING`에서만 바뀌고 식별 열은 불변. 키·URL·응답 원문 열 없음 |
| `reference_items` | `source`, `origin`, `source_item_key`(KAMIS productno, KCA goodId), `name` | `(source, origin, source_item_key)` 유일. `name`만 갱신 가능. 표준 상품과 무관 |
| `reference_prices` | `item_id`·`source`·`origin`(품목과 복합 FK로 일치 강제), `scope_code`·`scope_label`, `observed_on`(공공 API 조사일), `price`(원 정수 1~1억), `unit`, `on_discount`·`discount_start`·`discount_end`·`plus_one`(KCA), `sync_log_id`, `collected_at`(값을 마지막으로 저장한 시각), `created_at`(행을 처음 만든 시각) | `(item_id, scope_code, observed_on)` 유일. 할인 기간은 `on_discount`일 때만·시작 ≤ 끝. 갱신 가능 열은 값·단위·할인 열·`sync_log_id`·`collected_at`뿐 |

권한: `app_api`만 읽기·쓰기(삭제·TRUNCATE 없음), `anon`·`authenticated`는 아무 권한도 없다(공개 조회는 T27이 열 단위로 연다). 세 표 모두 RLS를 켜고 `app_api` 전용 정책만 둔다.

## 5.7 검수: 품목 상태·확정 상품·이력, 수집 반려 (T16, 2026-12-22)

migration `20261225090000_t16_review.sql`. 계약은 [contract 5.12절](../api/contract.md). 승인은 검수 확정이지 공개가 아니다(BR-005).

**수집**: 상태에 `REJECTED`를 더했다. `PENDING_REVIEW → REJECTED`만 되고 되돌리지 않는다. 처리 시각·모델·문서 값·현재 시도는 `PENDING_REVIEW` 때 그대로 남는다(관련 CHECK 4개 확장). `REJECTED`가 되면 취소처럼 `collections_release_images`가 이미지 `released_at`을 채워 같은 사진을 다시 올릴 수 있다(5.1절에서 T16에 맡긴 결정).

**`collection_items` 새 열**:

| 열 | 규칙 |
|---|---|
| `status` | `PENDING_REVIEW`·`HELD`·`REJECTED`·`APPROVED` |
| `version` integer | 기본 1. 바뀔 때마다 **트리거가** 1 올린다(이 표에는 `updated_at`이 없고, 시각은 같은 순간의 두 변경을 구별하지 못할 수 있어 정수를 골랐다) |
| `matched_product_id` uuid | 관리자가 확정한 상품. FK `products` RESTRICT |
| `reviewed_by` uuid · `reviewed_at` | 마지막 처리자(FK `admin_users` RESTRICT)·시각(트리거). 둘은 함께 있고, `PENDING_REVIEW`가 아니면 필수 |

- `collection_items_review_rules`(BEFORE UPDATE, 23000): 수집이 `PENDING_REVIEW`일 때만(수집 행 `FOR SHARE` — 수집 반려와 줄을 선다). 식별·근거 열 불변, `reviewed_by` 필수. 값·확정 상품은 상태가 그대로인 UPDATE로, `PENDING_REVIEW`·`HELD`에서만. 허용 밖 전이는 제약 이름 `collection_items_status_transition`
- 확정 상품은 **정할 때와 승인할 때** 상품·상품군·카테고리가 모두 활성이어야 한다(트리거 `collection_items_product_active`, 세 행 `FOR SHARE`). 규격 없는 상품은 승인할 때 품목 내용량이 있어야 한다(`collection_items_approved_quantity`)
- `collection_items_approved_valid`(CHECK): `APPROVED`면 확정 상품·가격 필수값이 있고 막는 검수 오류가 없다. API `review.approval_errors`와 같은 규칙이며 `test_database_and_api_agree_on_approval`이 대조한다. 규칙을 바꾸면 둘 다 고친다

**`review_logs`**(새 표, 불변): `collection_id`, `item_id`(수집 반려는 null, 품목은 `(item_id, collection_id)` 복합 FK), `admin_id`, `action`(EDIT·SELECT_PRODUCT·HOLD·REJECT·APPROVE·REOPEN·COLLECTION_REJECT), `before_values`·`after_values`(jsonb, 바뀐 열만), `created_at`, `seq`(DB가 매기는 순번. **이력은 `seq`로 정렬한다** — 한 트랜잭션의 상품 확정·승인은 `created_at`이 같다). 품목 이력은 AFTER UPDATE 트리거 `collection_items_write_log`가 쓰므로 어떤 경로로 고쳐도 빠지지 않는다. 수집 반려는 API가 같은 트랜잭션에서 쓴다. UPDATE는 소유자도 `review_logs_immutable`로 막고 `app_api`에는 UPDATE·DELETE 권한이 없다.

**권한**: `collection_items` UPDATE(`status`, 추출 필드 13개, `uncertain_fields`, `matched_product_id`, `reviewed_by` — 근거·버전·시각 없음, DELETE 없음). `review_logs` SELECT, INSERT(`id`·`seq`·`created_at` 제외). RLS·정책 `app_api_all`.

## 5.8 공개·검수 완료: 가격 ↔ 품목, 출처 ↔ 수집, 보관 기한 (T17, 2026-12-22)

migration `20261226090000_t17_publish.sql`. 계약은 [contract 5.13절](../api/contract.md).

**공개 여부**는 상태 열이 아니라 `price_records.collection_item_id`로 본다. 유일 인덱스 `price_records_collection_item_id_key`가 한 품목의 두 번째 공개를 막는다(정정본은 null, `supersedes_id`로 이어짐). INSERT 트리거 `price_records_published_item`(품목이 있을 때만): 수집 `PENDING_REVIEW`·품목 `APPROVED`(둘 다 `FOR SHARE`), 같은 마트, 확정 상품과 같은 마트별 상품, 그 수집의 출처, 금액·유형·구매/증정 수·묶음 수량과 공백을 정리한 조건 설명이 품목과 같음. 무규격 상품의 내용량·단위·입수 복사는 API가 담당. 이름순으로 `guard_insert` 뒤에 돈다.

**`collections`**: 상태 `COMPLETED`(`PENDING_REVIEW`에서만). 전이 트리거가 (1) 공개한 품목이 있으면 `REJECTED`를, 공개도 반려도 아닌 품목이 있으면 `COMPLETED`를 막고 (2) 두 상태가 될 때 `review_completed_at` = now(), `originals_delete_after` = +720시간을 쓴다. `collections_finished_has_retention`: 두 상태면 기한이 있다. 기존 `REJECTED`는 반려 이력 시각(없으면 migration 시각) 기준으로 채웠다.

**`collection_items`**: 공개한 품목의 UPDATE를 `collection_items_review_rules`가 막는다(소유자 포함).

**`price_sources.collection_id`**: null 가능, 유일(수집마다 1개), 불변. 복합 FK `(collection_id, store_id, source_type)` → `collections(id, store_id, collection_type)`가 마트·유형 일치를 보장한다(`price_sources_collection_has_store`: 수집이 있으면 마트도 있다).

**`collection_publications`**(새 표, 성공한 공개 요청): `collection_id`, `idempotency_key`(유일), `request`(jsonb, 키를 뺀 본문), `created_by`, `created_at`. 같은 키의 재요청·다른 본문을 가른다.

**`review_logs`**: 동작 `COLLECTION_COMPLETE`(`item_id` null) 추가.

**권한**: `price_records` INSERT에 `collection_item_id` 추가. `collection_publications` SELECT, INSERT(`id`·`created_at` 제외), UPDATE·DELETE 없음, RLS·정책 `app_api_all`.

## 5.9 로그인 시도 기록 (T05-F, 2026-12-26)

migration `20261227090000_t05f_login_attempts.sql`. 계약은 [contract 5.21절](../api/contract.md). 새 표 하나만 만들고 기존 표는 바꾸지 않는다.

| 표 | 열 | 규칙 |
|---|---|---|
| `login_attempts` | `purpose`(PASSWORD·TOTP), `email_hash`·`ip_hash`(bytea), `created_at` | 해시는 서버 키로 만든 HMAC-SHA256 32바이트(CHECK). **원문 이메일·IP 열은 없다**. 성공한 시도는 API가 지우므로 남은 행은 실패했거나 결과를 알리지 않은 시도다. 24시간이 지난 행은 새 시도 때 지운다(한 번에 최대 1000행) |

- 인덱스: `login_attempts_window_idx (purpose, ip_hash, created_at desc)`(한도 판정), `login_attempts_totp_email_idx (email_hash, created_at desc) where purpose = 'TOTP'`(TOTP의 이메일 전체 한도), `login_attempts_created_idx (created_at)`(정리)
- **동시성**: 한도는 DB 제약이 아니라 API가 (목적, IP) advisory 트랜잭션 잠금 안에서 센다. 이메일+IP 한도는 IP 한도 안의 부분집합이라 잠금 하나로 둘 다 지켜진다. `TOTP`는 이메일 전체 한도(30건)가 있어 (TOTP, 이메일) 잠금을 더 얻는다. 순서는 항상 IP → 이메일이고 이메일 잠금을 쥔 요청은 다른 잠금을 기다리지 않아 교착이 없다. 오래된 행 정리는 `pg_try_advisory_xact_lock`으로 한 요청만 하고 나머지는 건너뛴다
- **권한**: `app_api`는 SELECT, INSERT(`purpose`·`email_hash`·`ip_hash`), DELETE. UPDATE 없음. RLS·정책 `app_api_all`

## 6. 역할과 권한

| 대상 | anon · authenticated · service_role · PUBLIC | `app_api` |
|---|---|---|
| 스키마 `app` | 없음 | USAGE |
| `regions` | 없음 | SELECT, INSERT, UPDATE(`name`, `active`) (T06) |
| `stores` | 없음 | SELECT, INSERT, UPDATE(`name`, `address`, `active`) (T06) |
| `categories` | 없음 | SELECT, INSERT, UPDATE(`name`, `base_quantity`, `sort_order`, `active`) (T06) |
| `product_groups`, `products` | 없음 | SELECT, INSERT, UPDATE (DELETE 없음 → 비활성화) |
| 함수 `app.store_name_key(text)` | 없음 | EXECUTE(마트 이름 고유 인덱스 식이라 INSERT·UPDATE하는 역할에 필요) (T06) |
| `store_products` | 없음 | SELECT, INSERT, UPDATE(`store_label`, `active`) |
| `promotions` | 없음 | SELECT, INSERT, UPDATE(`title`, `description`, `active`) |
| `product_barcodes`, `product_aliases` | 없음 | SELECT, INSERT, UPDATE, DELETE |
| `price_sources` | 없음 | SELECT, INSERT (UPDATE 없음. 마트·유형은 소유자에게도 불변) |
| `price_records` | 없음 | SELECT, INSERT(시각 열 `created_at`·`published_at`·`superseded_at`·`revoked_*` 제외), UPDATE(`revoked_at`, `revoked_by`, `revoke_reason`, `superseded_at`만. `superseded_at`은 정정 트리거가 호출자 권한으로 쓰기 때문이며 직접 설정은 트리거가 거부) |
| `collections`, `collection_images` (T11) | 없음 | 5.1절 "권한" |
| `collection_images` 가린 본 열 (T12) | 없음 | UPDATE(7열, 5.2절 "권한") |
| `collections.cancel_reason`, `collection_images` 삭제 기록 3열 (T14b) | 없음 | UPDATE(5.5절 "권한") |
| `collection_items` 검수 열, `review_logs` (T16) | 없음 | 5.7절 "권한" |
| `price_records.collection_item_id`, `collection_publications` (T17) | 없음 | 5.8절 "권한" |
| `login_attempts` (T05-F) | 없음 | 5.9절 "권한" |
| `admin_users` | 없음 | SELECT. 쓰기는 관리자 생성 스크립트(`pnpm admin:create`, 소유자 연결)만 한다(T05) |
| 함수 `normalize_gtin`, `gtin_check_digit_valid` | 없음 | EXECUTE |
| 함수 `price_records_reject_duplicate_current()`, `promotions_reject_replaced_active()` (T08 트리거 함수) | 없음 | 없음(트리거로만 실행) |
| TRUNCATE · REFERENCES · TRIGGER, CREATE(스키마·DB) | 없음 | 없음 |
| `auth`·`storage` 스키마 | (Supabase 기본) | 없음. 버킷 `collection-images`는 정책 없음(API가 서버 비밀 키로만 접근, T11 5.1절) |

- 표 소유자는 migration 역할(로컬·운영 모두 `postgres`). 소유자는 RLS를 적용받지 않으므로 API가 `postgres`로 접속하면 안 된다
- 기본 권한: 새 표·시퀀스는 PostgreSQL 기본값으로 소유자 외 권한이 없고, `app`에는 Supabase 스키마 단위 기본 권한이 없다. 함수는 기본값이 **PUBLIC EXECUTE**라서, 스키마 단위로는 거둘 수 없어 `ALTER DEFAULT PRIVILEGES FOR ROLE postgres REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC`(**전역**)으로 거둔다. 이후 `postgres`가 만드는 함수는 어느 스키마든 PUBLIC EXECUTE 없이 생긴다. `public` 등 Supabase 스키마는 스키마 단위 기본 권한으로 anon·authenticated·service_role에 EXECUTE를 따로 주므로 그 역할들의 호출에는 영향이 없다(리뷰 1차 S2·S3-1에서 이전 설명이 틀렸던 것을 고침)
- 후속 migration도 새 함수마다 `revoke all on function … from public`을 명시한다(운영 기본 권한이 다를 경우 대비). 테스트 `test_future_app_functions_get_no_public_execute`가 롤백 트랜잭션에서 새 함수를 만들어 anon·authenticated·service_role의 유효 EXECUTE가 없는지 본다
- 새 표에 `app_api` 권한은 자동으로 붙지 않는다. **새 표를 만드는 migration은 GRANT와 RLS·정책을 직접 넣는다**(테스트 `test_rls_enabled_on_every_domain_table`·`test_domain_tables_match_catalog`가 빠뜨림을 잡는다)
- 로그인 역할과 비밀번호는 migration·Git에 넣지 않는다. 로컬 만드는 법은 [DEVELOPMENT 3절](../DEVELOPMENT.md)
- `app_api`는 migration이 만든다. 역할은 클러스터 전역 객체라 `db:reset` 뒤에도 남는다(2026-12-11 확인: reset 전후 OID 같음). migration은 있으면 속성만 확인하고, 위험 속성(LOGIN·SUPERUSER·BYPASSRLS 등)이 있으면 실패한다

### 마트 이름 중복 판정 (T06)

`app.store_name_key(name)` = 유니코드 NFKC → 연속 공백(탭·개행 포함) 1칸 → 앞뒤 공백 제거 → `lower()`, collation `pg_c_utf8` 고정(T06 리뷰 1차, claude-main 결정). 공백을 지우지 않고 1칸으로 남기므로 재정규화가 필요 없다: 분해형 자모 사이에 공백이 있으면(`ᄉ ᅵᆫ마트`) 마트 규칙상 공백이 있는 다른 이름(`신마트`와 다름)이고, 공백이 없는 분해형은 NFKC로 같은 키가 된다(T07 리뷰 2차에서 확인. 상품 키 `app.product_text_key`는 공백을 지우므로 다시 정규화한다). 같은 한글이 조합형·완성형으로 들어와도, 전각 영숫자(ＯＯ마트)·특수 공백(U+3000·NBSP)이 섞여도, 영문 지점명의 대소문자·공백이 달라도 같은 마트로 본다. 공백을 접은 뒤 앞뒤를 지우므로 앞뒤 탭·개행도 키에 남지 않는다(API를 거치지 않는 이관·직접 입력도 같은 규칙). 공백을 아예 없애지는 않는다("OO마트 1호점"과 "OO마트1호점"은 관리자 판단). 표시 이름은 API가 앞뒤 공백·연속 공백만 정리해 저장한다. 비활성 마트도 이름을 차지한다 — 같은 지점은 재활성화한다(사용자 결정).

**이름·주소 정규형 (T06 리뷰 4차, codex S2-R3)**

- DB도 API 정리 결과와 같은 값만 받는다. 이름(`regions`·`stores`·`categories`의 `*_name_canonical`)은 원문 1~100자, 공백은 U+0020 한 칸만, 앞뒤·연속 공백 없음. 주소(`stores_address_canonical`)는 null이거나 원문 1~300자, 앞뒤 공백 문자 없음
- 공백 집합은 API(Python `re` `\s` = `str.isspace()`)와 정확히 같다: U+0009~000D, U+001C~001F, U+0020, U+0085, U+00A0, U+1680, U+2000~200A, U+2028·2029, U+202F, U+205F, U+3000. 테스트가 전 집합을 확인한다
- 이유: T04 `*_name_length`는 `btrim` 뒤 길이만 봐서, 앞뒤 공백을 붙인 원문(315자·814자)이 저장되고 그 원문을 정렬 키로 담는 목록 커서가 상한(1024자)을 넘을 수 있었다. 원문 길이를 제한해 커서 길이를 데이터로 묶는다. T04 제약은 그대로 둔다(새 제약이 더 엄격)
- 제어·서식 문자(Cc·Cf) 거부는 API·웹 몫이다. DB가 받는 가장 넓은 문자(제어 문자, JSON 6바이트)로도 커서는 903자다
- **기존 행 정규화(T06 리뷰 5차)**: 같은 migration이 제약을 걸기 전에 기존 이름을 API 규칙대로 고친다(공백 문자 연속 → 한 칸, 앞뒤 제거). 주소는 앞뒤 공백 문자를 지우고, 남는 것이 없으면 null로 만든다. 값이 바뀌는 행만 UPDATE한다. 이름 키는 이미 공백을 접어 계산하므로 새 충돌은 생기지 않는다. 예외는 U+001C~001F로, Python에서는 공백이지만 PG 정규식 `\s`·NFKC에서는 공백이 아니다. 이 문자 때문에 같은 지역 안에서 이름이 같아지면 migration 전체가 실패한다(합치지 않는다). 테스트 `tests/db/test_t06_migration_upgrade.py`(임시 데이터베이스에서 T04 → 비정규 데이터 → T06)
- **운영 이관 전 확인 쿼리**(T04 데이터가 있는 DB에 T06을 적용하기 전에 실행한다. 결과가 0행이어야 한다)

```sql
-- 1) 정규화한 뒤에도 비거나 100자를 넘는 이름
select 'regions' t, id, name from app.regions where char_length(btrim(regexp_replace(name, '[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+', ' ', 'g'), ' ')) not between 1 and 100
union all select 'stores', id, name from app.stores where char_length(btrim(regexp_replace(name, '[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+', ' ', 'g'), ' ')) not between 1 and 100
union all select 'categories', id, name from app.categories where char_length(btrim(regexp_replace(name, '[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+', ' ', 'g'), ' ')) not between 1 and 100;
-- 2) 정규화한 뒤 300자를 넘는 주소
select id, address from app.stores
where char_length(regexp_replace(address, '^[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+|[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+$', '', 'g')) > 300;
-- 3) 정규화한 뒤 같은 지역에서 키가 겹치는 마트(T06 키 함수와 같은 식)
select region_id, k, count(*) from (
  select region_id, lower(btrim(regexp_replace(normalize(btrim(regexp_replace(name, '[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+', ' ', 'g'), ' '), nfkc) collate pg_c_utf8, '\s+', ' ', 'g'), ' ')) k
  from app.stores) x
group by region_id, k having count(*) > 1;
```

**collation 선택과 운영 점검**

- 키 함수의 대소문자·공백 판정은 DB 기본 collation(로컬은 ICU `en_US.UTF-8`)이 아니라 PG17 내장 provider의 `pg_c_utf8`로 고정한다. ICU·libc 버전이나 운영 DB 로케일과 무관하게 PostgreSQL에 포함된 유니코드 표로 판정하므로, 환경마다 키가 달라지지 않는다. 언어별 특례(터키어 `İ` 등)는 없다. 대상 데이터(한글·영문 지점명)에는 필요 없다
- 운영 확인: `select collname, collprovider, collversion from pg_collation where collname = 'pg_c_utf8';` → provider `b`(builtin)가 있어야 한다(PG17 이상). 참고로 DB 기본 collation은 `select datcollate, datlocprovider, datcollversion from pg_database where datname = current_database();`
- 유니코드 표(NFKC·대소문자)는 PostgreSQL 메이저 업그레이드 때 바뀔 수 있다. 업그레이드 뒤, 또는 collation 버전 불일치 경고가 나오면 `REINDEX INDEX CONCURRENTLY app.stores_region_name_key;`를 실행한다. 새 키로 중복이 생겨 실패하면 해당 마트를 관리자가 정리(이름 변경·비활성은 이름을 계속 차지하므로 이름 변경)한 뒤 다시 실행한다

### seed (`supabase/seed.sql`, 로컬 `db:reset` 전용, T06)

지역 `dasan-jigeum`(다산동 지금지구) 1개, 카테고리 8개(정육 100 g, 채소 100 g, 과일 100 g, 쌀 1000 g, 계란 1 ea, 라면 1 ea, 우유 100 mL, 음료 100 mL). 마트는 없다(실데이터 T30). 테스트는 seed에 기대지 않는다(고유 코드로 자기 행을 만든다). 운영 DB에는 넣지 않는다(`supabase db push`에 `--include-seed`를 쓰지 않는다).

## 7. API(T06~T09)가 이어받는 것

| 항목 | 담당 |
|---|---|
| 제약 이름 → HTTP 409/422 매핑. 예: `*_key` UNIQUE → 409, CHECK·FK·트리거(23000) → 422/409 | T08: **처리**(`app/db/integrity.py` RULES, 출처-마트 불일치는 API가 먼저 422 `source_store_mismatch`), T06·T07(카탈로그) |
| 금액 상한 `MAX_PRICE_WON`(`app/db/schema.py`)을 가격 입력 검증에 적용. API `Won`은 40자리까지 받으므로 상한을 넘는 값은 DB가 아니라 API에서 422로 막는다 | T08: **처리**(`PriceWon`, 1~99,999,999) |
| 소수 금액: `integer` 열은 `1290.5`를 **오류 없이 1291로 반올림**한다(테스트로 기록). 소수 거부는 `Won` 타입이 한다 | T08: **처리**(소수·JSON 숫자 422, 테스트 `test_sale_price_rejected`) |
| "13일까지" → `14일 00:00+09:00` 변환 | T08: **처리**(API는 오프셋 있는 종료 제외 시각만 받는다. 계약 5.3절 예시. 날짜 입력을 시각으로 바꾸는 것은 관리자 웹) |
| 기간 불명 행사의 기간 확정 = 새 행사 등록 + 연결된 가격 각각 정정(새 행사로) + 기존 행사 비활성화, 한 트랜잭션. 비활성 행사에 붙은 가격의 해석은 T09와 함께(재리뷰 1 R2) | T08: **처리**(`POST /admin/promotions/{id}/confirm-period`, 기간 불명 행사만, 비활성 매핑 가격이 있으면 전체 422). 비활성 행사 가격의 해석 → T09: **처리**(비활성·대체 행사에 붙은 가격은 통계 제외 `inactive_promotion`, contract 5.4절) |
| 출처를 찾지 못한 23503(`*_source_id_fkey`)은 "출처 없음 또는 아직 커밋 안 됨"이다. 출처 등록과 가격 등록을 같은 트랜잭션에서 하면 생기지 않는다 | T08: **처리**(API가 출처를 먼저 조회해 422 `missing`. 출처는 별도 요청으로 먼저 만든다) |
| 전역 함수 기본 권한 때문에 `postgres`가 만드는 함수(`public` 포함)에 PUBLIC EXECUTE가 없다. Supabase 내부 역할(`supabase_auth_admin`·`authenticator`·`supabase_storage_admin`)이 함수를 부르게 하려면(예: Auth hook) EXECUTE를 명시한다. anon·authenticated·service_role은 `public` 스키마 단위 기본 권한으로 영향 없음(재리뷰 1 R1) | T05: **해당 없음**(2026-12-11). T05는 Auth hook·DB 함수를 만들지 않는다. 관리자 판정은 API가 `admin_users`를 조회한다. 이후 hook을 쓰면 그 태스크에서 EXECUTE를 명시한다 |
| 40001(REPEATABLE READ·SERIALIZABLE 충돌)을 재시도 가능한 충돌로 처리 | T08: **처리**(40001·40P01 → 409 `retry`, 자동 재시도 없음) |
| 행사 가격의 `valid_from`·`valid_until`과 연결된 행사·출처 기간이 어긋날 때 기준과 검사(리뷰 1차 S3-5) | T08: **처리**(행사 기간을 복사, 다른 값 422 `promotion_period`. 출처에는 기간이 없다) |
| 매장 내 바코드(GS1 제한 유통 번호: GTIN-13 앞자리 2, UPC number system 2·4)는 마트마다 다른 상품일 수 있어 전역 UNIQUE 바코드로 받으면 안 된다. 거부하거나 마트별 코드로 분리(리뷰 1차 S3-6) | T07: **처리**(거부, 5절) |
| 상품의 `group_id`·`product_type`·규격 수정 허용 범위(지금은 실행 역할이 수정 가능) | T07: **처리**(유형·규격·원산지·속성 불변, 상품군은 같은 카테고리 안에서만, 3절 "상품 규칙") |
| 바코드 입력 정리(공백·하이픈), 상품 중복 판정 기준, 별칭 정규화 | T07: **처리**(5절, `products_identity_key`, 별칭 키 고유 인덱스. 키는 공백 유무·개수 무시, 리뷰 1차) |
| 상품 이름을 같은 상품의 기존 별칭과 같게 바꾸는 것은 허용한다(별칭 등록 때만 `same_as_name` 422). 검색 결과에 같은 상품이 이름·별칭으로 두 번 걸리면 상품 ID 단위로 합친다(T07 리뷰 1차 codex 관찰) | T22 |
| UPC-E(0으로 시작하는 8자리)는 EAN-8과 구분할 수 없어 API는 8자리를 EAN-8로 판정한다(0·2로 시작하면 RCN-8 422). 스캐너는 UPC-E를 UPC-A 12자리로 펼쳐 보낸다(GS1 §2.1.11.3 Figure 2-1 아래 설명·§7.10의 확장 규칙) | T24 |
| 비활성 마트·상품에 새 가격 입력 거부(DB는 막지 않는다). T06은 비활성 지역에 새 마트를 거부하는 것까지(지역 행 `FOR SHARE` 잠금 뒤 활성 확인) | T08: **처리**(실효 활성 전부를 잠금 뒤 판정, 422 `inactive`) |
| **마트의 실효 활성 = `stores.active AND regions.active`**. 비활성 지역의 마트도 `active=true`로 되돌릴 수 있고(관리자 PATCH, T06 리뷰 claude S3-3), 공개 조회는 두 조건을 모두 본다. T08 가격 입력 차단·비교 대상도 반드시 두 조건으로 판정한다(`stores.active`만 보면 비활성 지역 마트에 가격이 들어간다) | T08: **처리**(입력 차단). T09: **처리**(비교 로더가 매핑·마트·지역·상품·상품군·카테고리 모두로 판정, 아니면 `inactive_mapping`) |
| 카테고리 `base_quantity`는 바꿀 수 있다(`base_unit`은 불변). 바꾸면 그 카테고리 상품의 단위가격 표시 기준("100g당" → "1kg당")이 바뀐다. 저장된 가격은 그대로이고 표시·비교 기준만 달라지므로, 단위가격을 저장·캐시하면 함께 다시 계산한다 | T09: **처리**(단위가격을 저장하지 않고 매번 실효 기준량으로 계산. 캐시를 두는 태스크는 함께 무효화) |
| 비활성 카테고리는 공개 목록에서 빠진다. 그 카테고리 상품을 어떻게 보일지 | T07: **처리**(상품 실효 활성 = 상품·상품군·카테고리 모두 활성. 아니면 공개 상세·바코드 404) |
| **마트별 상품의 실효 활성 = `store_products.active AND stores.active AND regions.active AND products.active AND product_groups.active AND categories.active`**. 관리자 API는 `effective_active`로 준다. 비활성 부모 아래에서도 각 행은 `active=true`로 되돌릴 수 있으므로, 가격 입력 차단은 반드시 전부를 본다(마트별 상품 행을 `FOR SHARE`로 잠근 뒤 판정, T07 생성 경로와 같은 방식) | T08: **처리**(잠금 순서 지역 → 마트 → 카테고리 → 상품군 → 상품 → 마트별 상품 → 행사, 경합 테스트 `test_deactivation_racing_price_insert`) |
| 상태(UPCOMING/ACTIVE/EXPIRED/STALE/REVOKED) 파생, 대표가, 정정·철회된 가격 통계 제외 | T09: **처리**(contract 5.4절, `app/modules/comparison`) |
| `published_at`·`created_at`을 증분 동기화 커서로 쓰지 않는다(커밋 순서와 다름). 필요하면 겹치는 여유 구간으로 다시 조회하거나 별도 순번을 둔다(재리뷰 1 R3) | T09: **해당 없음**(대표가 정렬에도 쓰지 않는다, KST 관측일 기준). F-11(T21~) |
| 정정된 기록(`superseded_at IS NOT NULL`)은 철회 여부와 관계없이 현재 가격이 아니다. 체인의 최신 정정본이 철회되면 체인 전체가 철회된 것으로 본다(원본이 되살아나지 않는다, 리뷰 1차 S3-4) | T09: **처리**(로더가 최신본만 읽고 철회 최신본은 `revoked`로 제외) |
| T08 → T09 넘김: 기간 상태(UPCOMING/ACTIVE/EXPIRED/STALE) 파생, 대표가 선정(같은 날 다른 출처·다른 금액의 현재 기록은 T08이 모두 받는다), 정정 체인 최신 판정(관리자 상세 `chain`의 마지막), 철회·정정·비활성 행사 가격의 통계 제외, BULK·MULTIBUY 받는 양으로 단위가격 계산("가격 규칙 (T08)") | T09: **처리**(contract 5.4절. 비활성·대체 행사에 붙은 가격은 `inactive_promotion`으로 제외) |

## 8. 미확인

- 운영(cloud) Supabase의 실제 기본 권한·`postgres` 역할 속성. 로컬과 같다고 가정했다. Preview·운영 반영 때 `tests/db/test_privileges.py`를 그 DB에 다시 돌린다(T10)
- 운영에서 API 로그인 역할을 만들고 비밀번호를 보관하는 절차(Render 환경변수 예정). 운영 반영은 사용자 승인 절차
- Supabase CLI 3.6.0이 migration 파일을 한 트랜잭션으로 실행하는지. 그래서 운영 인덱스 추가에 `CREATE INDEX CONCURRENTLY`를 쓸 수 있는지(현재 표는 비어 있어 해당 없음)
- 연결 풀러(Supavisor) 사용 시 로그인 역할 이름 형식
- ~~상품 중복 기준(정규화 키 열)은 두지 않았다~~ → T07이 식 고유 인덱스(`products_identity_key`)로 정했다. 열은 더하지 않았다
- ~~매장 내 바코드 범위의 GS1 문서 절 번호~~ → GS1 General Specifications 26.0 §2.1.11로 확인(5절, T07 리뷰 1차). GS1 Member Organisation(국가별)이 `02`·`20`~`29` 일부를 다르게 배정할 수 있으나 모두 거부 범위라 영향 없음
