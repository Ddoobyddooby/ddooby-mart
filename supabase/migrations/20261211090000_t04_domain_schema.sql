-- T04 도메인 스키마: 지역·마트·카테고리·상품·바코드·별칭·마트별 상품·행사·가격 출처·가격 기록·관리자 매핑
--
-- 원칙 (자세한 설명: docs/db/schema.md)
-- * 도메인 표는 Data API(PostgREST)에 노출되지 않는 전용 스키마 app에 둔다. anon·authenticated·PUBLIC에는
--   스키마 USAGE부터 주지 않는다. public 스키마에는 Supabase 기본 권한(anon에 전체 권한)이 걸려 있어서 쓰지 않는다.
-- * API 실행 권한은 NOLOGIN 묶음 역할 app_api에만 준다. 로그인 역할과 비밀번호는 환경마다 따로 만든다
--   (migration·Git에 비밀번호를 넣지 않는다).
-- * 모든 제약에 이름을 붙인다. API(T08)는 SQLSTATE + 제약 이름으로 오류를 매핑한다.
-- * FK는 전부 ON DELETE RESTRICT. 삭제 대신 active=false로 비활성화한다.
-- * 시각은 전부 timestamptz. 기간은 시작 포함·종료 제외 [valid_from, valid_until).
-- * 전진 전용 migration. 잘못은 새 migration으로 고친다.

-- ───────────────────────────── 역할 ─────────────────────────────
-- 역할은 클러스터 전역 객체라 db reset 뒤에도 남을 수 있다. 없으면 만들고, 있으면 속성을 확인한다.
-- (SUPERUSER·REPLICATION·BYPASSRLS 속성은 superuser만 바꿀 수 있어 ALTER 대신 확인 후 실패시킨다.)
do $$
declare
  r record;
begin
  if not exists (select 1 from pg_catalog.pg_roles where rolname = 'app_api') then
    create role app_api nologin nosuperuser nocreatedb nocreaterole noreplication nobypassrls inherit;
  end if;

  select * into r from pg_catalog.pg_roles where rolname = 'app_api';
  if r.rolcanlogin or r.rolsuper or r.rolcreatedb or r.rolcreaterole
     or r.rolreplication or r.rolbypassrls then
    raise exception 'role app_api exists with unsafe attributes; fix it before migrating';
  end if;
end
$$;

comment on role app_api is
  'ddooby-mart API 실행 권한 묶음(NOLOGIN). 로그인 역할은 환경별로 만들어 이 역할을 부여한다. docs/db/schema.md 참조';

-- ───────────────────────────── 스키마 ─────────────────────────────
create schema app;
comment on schema app is 'ddooby-mart 도메인 데이터. Data API에 노출하지 않고 FastAPI(app_api)만 접근한다';

revoke all on schema app from public;
grant usage on schema app to app_api;

-- 함수는 PostgreSQL 기본값으로 PUBLIC에 EXECUTE가 붙는다. 이 기본값은 스키마 단위 ALTER DEFAULT
-- PRIVILEGES로는 거둘 수 없어서(스키마 단위는 전역 기본값에 더하기만 한다) postgres의 전역 기본 권한에서
-- 거둔다. 이후 postgres가 만드는 함수는 어느 스키마든 PUBLIC EXECUTE 없이 생긴다. public 등 Supabase
-- 스키마는 스키마 단위 기본 권한으로 anon·authenticated·service_role에 EXECUTE를 따로 주므로 영향이 없다.
-- 표·시퀀스는 전역 기본값이 원래 소유자 전용이고 app에는 스키마 단위 기본 권한이 없어 따로 둘 것이 없다.
alter default privileges for role postgres revoke execute on functions from public;

-- ───────────────────────────── 함수 ─────────────────────────────
-- 바코드 원본(8·12·13·14자리 ASCII 숫자)을 GTIN-14로 왼쪽 0 채움. 형식이 다르면 NULL.
create function app.normalize_gtin(raw_code text)
returns text
language sql
immutable
strict
parallel safe
set search_path = ''
as $$
  select case
    when raw_code ~ '^([0-9]{8}|[0-9]{12,14})$' then pg_catalog.lpad(raw_code, 14, '0')
    else null
  end
$$;

-- GTIN-14 체크 숫자 검증. 왼쪽부터 홀수 자리 가중치 3, 짝수 자리 1(13자리까지), 14번째가 체크 숫자.
create function app.gtin_check_digit_valid(gtin text)
returns boolean
language sql
immutable
strict
parallel safe
set search_path = ''
as $$
  select gtin ~ '^[0-9]{14}$'
    and (
      10 - (
        select pg_catalog.sum(
          (pg_catalog.substr(gtin, i, 1))::int * (case when i % 2 = 1 then 3 else 1 end)
        ) % 10
        from pg_catalog.generate_series(1, 13) as i
      )
    ) % 10 = (pg_catalog.substr(gtin, 14, 1))::int
$$;

create function app.touch_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at := pg_catalog.now();
  return new;
end
$$;

-- ─────────────────────────── 관리자 매핑 ───────────────────────────
-- JWT 검증은 T05. 여기서는 auth.users ↔ 관리자 허용 목록 매핑만 둔다.
create table app.admin_users (
  id uuid not null default gen_random_uuid(),
  user_id uuid not null,
  display_name text,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint admin_users_pkey primary key (id),
  constraint admin_users_user_id_key unique (user_id),
  constraint admin_users_user_id_fkey foreign key (user_id)
    references auth.users (id) on delete restrict,
  constraint admin_users_display_name_length
    check (display_name is null or char_length(btrim(display_name)) between 1 and 100)
);
comment on table app.admin_users is
  '관리자 허용 목록. auth.users 삭제 전에 매핑을 먼저 정리해야 한다(RESTRICT). 권한 판단은 active=true만';

-- ───────────────────────────── 지역·마트 ─────────────────────────────
create table app.regions (
  id uuid not null default gen_random_uuid(),
  code text not null,
  name text not null,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint regions_pkey primary key (id),
  constraint regions_code_key unique (code),
  constraint regions_code_format check (code ~ '^[a-z0-9][a-z0-9-]{0,63}$'),
  constraint regions_name_length check (char_length(btrim(name)) between 1 and 100)
);

create table app.stores (
  id uuid not null default gen_random_uuid(),
  region_id uuid not null,
  name text not null,
  address text,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint stores_pkey primary key (id),
  constraint stores_region_id_fkey foreign key (region_id)
    references app.regions (id) on delete restrict,
  constraint stores_name_length check (char_length(btrim(name)) between 1 and 100),
  constraint stores_address_length
    check (address is null or char_length(btrim(address)) between 1 and 300)
);
create index stores_region_id_idx on app.stores (region_id);

-- ───────────────────────────── 카테고리·상품 ─────────────────────────────
-- 단위 코드: g, kg, mL, L, ea(개), bunch(단), net(망), pack(팩).
-- 기준 단위(비교 단위)는 g·mL·ea만. kg→g, L→mL 환산, 단/망/팩은 실제 내용량 확인 시만 환산(SPEC 6절).
create table app.categories (
  id uuid not null default gen_random_uuid(),
  code text not null,
  name text not null,
  base_quantity numeric(12, 3) not null,
  base_unit text not null,
  sort_order integer not null default 0,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint categories_pkey primary key (id),
  constraint categories_code_key unique (code),
  constraint categories_code_format check (code ~ '^[a-z0-9][a-z0-9-]{0,63}$'),
  constraint categories_name_length check (char_length(btrim(name)) between 1 and 100),
  constraint categories_base_quantity_positive
    check (base_quantity > 0 and base_quantity <> 'NaN'::numeric),
  constraint categories_base_unit_allowed check (base_unit in ('g', 'mL', 'ea'))
);
comment on column app.categories.base_quantity is '단위가격 기준량 기본값. 예: 정육 100 g, 쌀 1000 g, 계란 1 ea';

create table app.product_groups (
  id uuid not null default gen_random_uuid(),
  category_id uuid not null,
  name text not null,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint product_groups_pkey primary key (id),
  constraint product_groups_category_id_fkey foreign key (category_id)
    references app.categories (id) on delete restrict,
  constraint product_groups_category_id_name_key unique (category_id, name),
  constraint product_groups_name_length check (char_length(btrim(name)) between 1 and 100)
);

create table app.products (
  id uuid not null default gen_random_uuid(),
  group_id uuid not null,
  product_type text not null,
  name text not null,
  brand text,
  manufacturer text,
  origin text,
  quantity numeric(12, 3),
  quantity_unit text,
  pack_count integer not null default 1,
  base_quantity numeric(12, 3),
  base_unit text,
  attributes jsonb not null default '{}'::jsonb,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint products_pkey primary key (id),
  constraint products_group_id_fkey foreign key (group_id)
    references app.product_groups (id) on delete restrict,
  constraint products_product_type_allowed check (product_type in ('STANDARD', 'FRESH')),
  constraint products_name_length check (char_length(btrim(name)) between 1 and 200),
  constraint products_quantity_positive
    check (quantity is null or (quantity > 0 and quantity <> 'NaN'::numeric)),
  constraint products_quantity_unit_allowed
    check (quantity_unit is null
      or quantity_unit in ('g', 'kg', 'mL', 'L', 'ea', 'bunch', 'net', 'pack')),
  constraint products_quantity_pair
    check ((quantity is null) = (quantity_unit is null)),
  constraint products_standard_has_quantity
    check (product_type <> 'STANDARD' or quantity is not null),
  constraint products_pack_count_positive check (pack_count > 0),
  constraint products_base_quantity_positive
    check (base_quantity is null or (base_quantity > 0 and base_quantity <> 'NaN'::numeric)),
  constraint products_base_unit_allowed check (base_unit is null or base_unit in ('g', 'mL', 'ea')),
  constraint products_base_pair check ((base_quantity is null) = (base_unit is null)),
  constraint products_attributes_object check (jsonb_typeof(attributes) = 'object')
);
create index products_group_id_idx on app.products (group_id);
comment on column app.products.quantity is
  '규격 내용량(STANDARD 필수). FRESH는 가격 기록의 수량으로 계산할 수 있어 비워 둘 수 있다';
comment on column app.products.base_quantity is '카테고리 기준 단위 재정의(둘 다 NULL이면 카테고리 값)';

-- 바코드: 원본(raw_code)을 그대로 두고 GTIN-14 정규화 값(gtin)을 생성해 unique로 막는다.
-- UPC-A 012345678905와 EAN-13 0012345678905는 같은 GTIN 00012345678905가 된다.
create table app.product_barcodes (
  id uuid not null default gen_random_uuid(),
  product_id uuid not null,
  raw_code text not null,
  gtin text generated always as (app.normalize_gtin(raw_code)) stored,
  created_at timestamptz not null default now(),
  constraint product_barcodes_pkey primary key (id),
  constraint product_barcodes_product_id_fkey foreign key (product_id)
    references app.products (id) on delete restrict,
  constraint product_barcodes_raw_code_format check (raw_code ~ '^([0-9]{8}|[0-9]{12,14})$'),
  constraint product_barcodes_gtin_check_digit check (app.gtin_check_digit_valid(gtin)),
  constraint product_barcodes_gtin_key unique (gtin)
);
create index product_barcodes_product_id_idx on app.product_barcodes (product_id);
comment on column app.product_barcodes.raw_code is '입력·스캔한 원본 숫자열(앞자리 0 보존). 형식 정리는 API에서';
comment on column app.product_barcodes.gtin is 'GTIN-14 정규화 값(왼쪽 0 채움). 상품 식별 unique 기준';

create table app.product_aliases (
  id uuid not null default gen_random_uuid(),
  product_id uuid not null,
  alias text not null,
  created_at timestamptz not null default now(),
  constraint product_aliases_pkey primary key (id),
  constraint product_aliases_product_id_fkey foreign key (product_id)
    references app.products (id) on delete restrict,
  constraint product_aliases_product_id_alias_key unique (product_id, alias),
  constraint product_aliases_alias_length check (char_length(btrim(alias)) between 1 and 200)
);

-- ───────────────────────────── 마트별 상품·행사 ─────────────────────────────
create table app.store_products (
  id uuid not null default gen_random_uuid(),
  store_id uuid not null,
  product_id uuid not null,
  store_label text,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint store_products_pkey primary key (id),
  constraint store_products_store_id_fkey foreign key (store_id)
    references app.stores (id) on delete restrict,
  constraint store_products_product_id_fkey foreign key (product_id)
    references app.products (id) on delete restrict,
  constraint store_products_store_id_product_id_key unique (store_id, product_id),
  -- price_records의 (store_product_id, store_id) 복합 FK 대상
  constraint store_products_id_store_id_key unique (id, store_id),
  constraint store_products_store_label_length
    check (store_label is null or char_length(btrim(store_label)) between 1 and 200)
);
create index store_products_product_id_idx on app.store_products (product_id);

-- ───────────────────────────── 가격 출처 ─────────────────────────────
-- 지역 실판매가의 출처만. 참가격·KAMIS 공공 값은 reference_prices(T18~)로 분리한다(BR-010).
create table app.price_sources (
  id uuid not null default gen_random_uuid(),
  source_type text not null,
  label text not null,
  store_id uuid,
  created_by uuid not null,
  created_at timestamptz not null default now(),
  constraint price_sources_pkey primary key (id),
  constraint price_sources_source_type_allowed
    check (source_type in ('MANUAL', 'BULK_IMPORT', 'FLYER', 'RECEIPT', 'PRICE_TAG')),
  constraint price_sources_label_length check (char_length(btrim(label)) between 1 and 200),
  -- 영수증·가격표·전단지는 특정 마트의 문서다. MANUAL·BULK_IMPORT는 마트를 비우면 공유 출처.
  constraint price_sources_store_required
    check (source_type not in ('RECEIPT', 'PRICE_TAG', 'FLYER') or store_id is not null),
  constraint price_sources_store_id_fkey foreign key (store_id)
    references app.stores (id) on delete restrict,
  constraint price_sources_created_by_fkey foreign key (created_by)
    references app.admin_users (id) on delete restrict
);
create index price_sources_store_id_idx on app.price_sources (store_id) where store_id is not null;
create index price_sources_created_by_idx on app.price_sources (created_by);
comment on table app.price_sources is
  '가격·행사 출처(BR-013). 직접 입력도 MANUAL 출처 행을 만든다. 수집 문서 연결은 T11 이후 열 추가';
comment on column app.price_sources.store_id is
  '출처가 속한 마트. 지정하면 같은 마트의 가격·행사에만 붙는다. NULL은 MANUAL·BULK_IMPORT 공유 출처만';

create table app.promotions (
  id uuid not null default gen_random_uuid(),
  store_id uuid not null,
  source_id uuid not null,
  title text not null,
  description text,
  valid_from timestamptz,
  valid_until timestamptz,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint promotions_pkey primary key (id),
  constraint promotions_store_id_fkey foreign key (store_id)
    references app.stores (id) on delete restrict,
  constraint promotions_source_id_fkey foreign key (source_id)
    references app.price_sources (id) on delete restrict,
  -- price_records의 (promotion_id, store_id) 복합 FK 대상
  constraint promotions_id_store_id_key unique (id, store_id),
  constraint promotions_title_length check (char_length(btrim(title)) between 1 and 200),
  constraint promotions_valid_range
    check (valid_from is null or valid_until is null or valid_from < valid_until)
);
create index promotions_store_id_valid_idx on app.promotions (store_id, valid_until);
create index promotions_source_id_idx on app.promotions (source_id);
comment on column app.promotions.valid_until is
  '종료 시각(제외). "13일까지"는 14일 00:00+09:00으로 저장한다. 기간 불명이면 NULL(현재 행사에서 제외)';

-- ───────────────────────────── 가격 기록 ─────────────────────────────
-- 불변 이력(BR-008). 정정은 새 행(supersedes_id), 철회는 revoked_* 열만 한 번 설정한다.
-- 금액: KRW 정수, 0 < 금액 <= 99,999,999 (2026-12-11 사용자 결정).
create table app.price_records (
  id uuid not null default gen_random_uuid(),
  store_id uuid not null,
  store_product_id uuid not null,
  promotion_id uuid,
  source_id uuid not null,
  price_type text not null,
  sale_price integer not null,
  regular_price integer,
  quantity numeric(12, 3) not null,
  quantity_unit text not null,
  pack_count integer not null default 1,
  buy_count integer,
  free_count integer,
  conditions jsonb not null default '{}'::jsonb,
  observed_at timestamptz not null,
  valid_from timestamptz,
  valid_until timestamptz,
  published_at timestamptz not null default now(),
  idempotency_key text not null,
  supersedes_id uuid,
  superseded_at timestamptz,
  created_by uuid not null,
  created_at timestamptz not null default now(),
  revoked_at timestamptz,
  revoked_by uuid,
  revoke_reason text,
  constraint price_records_pkey primary key (id),
  constraint price_records_id_store_product_id_key unique (id, store_product_id),
  constraint price_records_store_product_fkey foreign key (store_product_id, store_id)
    references app.store_products (id, store_id) on delete restrict,
  constraint price_records_promotion_fkey foreign key (promotion_id, store_id)
    references app.promotions (id, store_id) on delete restrict,
  constraint price_records_source_id_fkey foreign key (source_id)
    references app.price_sources (id) on delete restrict,
  constraint price_records_created_by_fkey foreign key (created_by)
    references app.admin_users (id) on delete restrict,
  constraint price_records_revoked_by_fkey foreign key (revoked_by)
    references app.admin_users (id) on delete restrict,
  constraint price_records_price_type_allowed check (price_type in (
    'REGULAR', 'PROMOTION', 'MEMBER', 'CARD', 'BULK', 'MULTIBUY', 'CLEARANCE')),
  constraint price_records_sale_price_positive check (sale_price > 0),
  constraint price_records_sale_price_max check (sale_price <= 99999999),
  constraint price_records_regular_price_max check (regular_price <= 99999999),
  -- 정상가가 있으면 판매가 이상(2026-12-11 사용자 결정). sale_price > 0이므로 정상가 양수도 함께 보장된다.
  constraint price_records_regular_not_below_sale check (regular_price >= sale_price),
  constraint price_records_quantity_positive
    check (quantity > 0 and quantity <> 'NaN'::numeric),
  constraint price_records_quantity_unit_allowed
    check (quantity_unit in ('g', 'kg', 'mL', 'L', 'ea', 'bunch', 'net', 'pack')),
  constraint price_records_pack_count_positive check (pack_count > 0),
  constraint price_records_multibuy_counts check (
    (price_type = 'MULTIBUY' and buy_count is not null and free_count is not null)
    or (price_type <> 'MULTIBUY' and buy_count is null and free_count is null)),
  constraint price_records_buy_count_positive check (buy_count > 0),
  constraint price_records_free_count_positive check (free_count > 0),
  constraint price_records_promotion_type_requires_promotion
    check (price_type <> 'PROMOTION' or promotion_id is not null),
  constraint price_records_conditions_object check (jsonb_typeof(conditions) = 'object'),
  constraint price_records_valid_range
    check (valid_from is null or valid_until is null or valid_from < valid_until),
  constraint price_records_idempotency_key_format
    check (idempotency_key ~ '^[A-Za-z0-9._:-]{8,128}$'),
  constraint price_records_supersedes_id_key unique (supersedes_id),
  constraint price_records_supersedes_not_self check (supersedes_id <> id),
  constraint price_records_supersedes_fkey foreign key (supersedes_id, store_product_id)
    references app.price_records (id, store_product_id) on delete restrict,
  constraint price_records_idempotency_key_key unique (idempotency_key),
  constraint price_records_revocation_complete check (
    (revoked_at is null and revoked_by is null and revoke_reason is null)
    or (revoked_at is not null and revoked_by is not null and revoke_reason is not null)),
  constraint price_records_revoke_reason_length
    check (revoke_reason is null or char_length(btrim(revoke_reason)) between 1 and 500),
  constraint price_records_revoked_after_published check (revoked_at >= published_at),
  constraint price_records_superseded_after_published check (superseded_at >= published_at)
);
create index price_records_store_product_observed_idx
  on app.price_records (store_product_id, store_id, observed_at desc);
create index price_records_promotion_idx
  on app.price_records (promotion_id, store_id) where promotion_id is not null;
create index price_records_source_id_idx on app.price_records (source_id);
create index price_records_created_by_idx on app.price_records (created_by);
create index price_records_revoked_by_idx on app.price_records (revoked_by) where revoked_by is not null;
create index price_records_store_valid_idx on app.price_records (store_id, valid_until);

comment on column app.price_records.store_id is
  'store_products.store_id 중복 보관. 복합 FK로 상품·행사가 같은 마트인지 강제한다';
comment on column app.price_records.sale_price is
  '실결제액(KRW 정수). MULTIBUY는 buy_count개를 살 때 내는 금액이며 buy_count+free_count개를 받는다';
comment on column app.price_records.regular_price is
  '같은 수량을 정상가로 살 때 금액. 모르면 NULL(할인율 없음). 있으면 sale_price 이상';
comment on column app.price_records.idempotency_key is
  '재시도 중복 방지 키(BR-009·018). 대소문자 구분, 공백 불가, 8~128자 [A-Za-z0-9._:-]';
comment on column app.price_records.supersedes_id is
  '정정 대상(같은 마트별 상품). 한 기록은 한 번만 정정되고, 철회된 기록은 정정할 수 없다';
comment on column app.price_records.revoked_at is
  '철회 시각. 서버가 원본 행 잠금 뒤 clock_timestamp()로 덮어쓴다. 한 번 설정하면 최종 상태';
comment on column app.price_records.superseded_at is
  '이 기록을 정정한 새 기록의 published_at(같은 사건 시각). 정정 INSERT가 트리거로 설정한다. 철회와 정정이 '
  '같은 행을 갱신하게 해서 격리 수준과 무관하게 둘 중 하나만 커밋되게 한다';
comment on column app.price_records.published_at is
  '공개 시각. 서버가 정정 대상 잠금 뒤 clock_timestamp()로 정한다(created_at과 같은 값). 커밋 순서와 다를 수 '
  '있어 증분 동기화 커서로 쓰지 않는다. T04~T16은 공개 시점에만 가격 행을 만든다(T17이 바뀌면 migration으로 완화)';
comment on column app.price_records.created_at is '생성 시각. published_at과 같은 사건 시각(서버가 정함)';

-- 불변성·정정·철회 규칙. 권한(app_api에 DELETE·불변 열 UPDATE 없음)과 별개로 모든 역할에 적용한다.
-- 수정 가능한 것은 두 가지 전이뿐이다: 철회(revoked_* NULL → 값, 시각은 now()), 정정 표시(superseded_at
-- NULL → now(), 정정 행이 있을 때만, 정정 INSERT의 AFTER 트리거가 한다).
create function app.price_records_guard_update()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  correction_published_at timestamptz;
begin
  if old.revoked_at is not null then
    raise exception 'price record % is revoked and final', old.id
      using errcode = 'integrity_constraint_violation',
            constraint = 'price_records_revoked_is_final';
  end if;

  if (to_jsonb(new) - array['revoked_at', 'revoked_by', 'revoke_reason', 'superseded_at'])
     is distinct from
     (to_jsonb(old) - array['revoked_at', 'revoked_by', 'revoke_reason', 'superseded_at']) then
    raise exception 'price record % is immutable except revocation', old.id
      using errcode = 'integrity_constraint_violation',
            constraint = 'price_records_immutable';
  end if;

  if new.superseded_at is distinct from old.superseded_at then
    if old.superseded_at is not null then
      raise exception 'superseded_at of price record % is already set and cannot change', old.id
        using errcode = 'integrity_constraint_violation',
              constraint = 'price_records_superseded_requires_correction';
    end if;
    select p.published_at into correction_published_at
      from app.price_records p where p.supersedes_id = old.id;
    if not found then
      raise exception 'price record % has no correction to mark', old.id
        using errcode = 'integrity_constraint_violation',
              constraint = 'price_records_superseded_requires_correction';
    end if;
    -- 정정본의 공개 시각과 같은 사건 시각
    new.superseded_at := correction_published_at;
  end if;

  if new.revoked_at is not null then
    -- 정정은 원본의 superseded_at을 갱신한다. READ COMMITTED에서는 잠금 대기 뒤 최신 행(old)을 보고,
    -- REPEATABLE READ·SERIALIZABLE에서는 동시 갱신이라 40001로 실패한다.
    if old.superseded_at is not null or new.superseded_at is not null then
      raise exception 'price record % is already corrected; revoke the correction instead', old.id
        using errcode = 'integrity_constraint_violation',
              constraint = 'price_records_revoke_not_superseded';
    end if;
    -- 이 트리거는 행 잠금을 얻은 뒤 실행된다. 트랜잭션 시작 시각(now())이 아니라 지금 시각을 쓴다.
    new.revoked_at := pg_catalog.clock_timestamp();
  end if;

  return new;
end
$$;

create function app.price_records_guard_insert()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  target_revoked_at timestamptz;
  source_store uuid;
begin
  if new.revoked_at is not null or new.revoked_by is not null or new.revoke_reason is not null then
    raise exception 'a new price record cannot start revoked'
      using errcode = 'integrity_constraint_violation',
            constraint = 'price_records_insert_not_revoked';
  end if;

  if new.superseded_at is not null then
    raise exception 'a new price record cannot start superseded'
      using errcode = 'integrity_constraint_violation',
            constraint = 'price_records_insert_not_superseded';
  end if;

  -- 출처: 이 문장에서 보이지 않으면 공유 출처로 넘기지 않고 FK 오류로 끝낸다. 보이지 않던 출처가 뒤의 FK 검사
  -- 전에 커밋되면 FK만 통과해 마트 검사를 건너뛰기 때문이다(재리뷰 1 S1). 보인 출처의 마트·유형은 불변이라
  -- (price_sources_immutable_columns) 행 잠금 없이도 판정이 바뀌지 않는다. 삭제는 FK RESTRICT가 막는다.
  if new.source_id is not null then
    select s.store_id into source_store from app.price_sources s where s.id = new.source_id;
    if not found then
      raise exception 'price source % does not exist (or is not committed yet)', new.source_id
        using errcode = 'foreign_key_violation',
              constraint = 'price_records_source_id_fkey';
    end if;
    if source_store is not null and source_store <> new.store_id then
      raise exception 'source % belongs to another store', new.source_id
        using errcode = 'integrity_constraint_violation',
              constraint = 'price_records_source_store_match';
    end if;
  end if;

  -- 정정 대상은 이 행보다 먼저 있어야 한다(같은 문장의 앞 행 포함). 그래서 정정 그래프는 삽입 순서를 따르고
  -- 순환할 수 없다. 대상 행을 잠가 철회와의 경합을 직렬화한다.
  if new.supersedes_id is not null and new.supersedes_id <> new.id then
    select p.revoked_at into target_revoked_at
      from app.price_records p
      where p.id = new.supersedes_id
      for update;
    if not found then
      raise exception 'corrected price record % must exist before its correction', new.supersedes_id
        using errcode = 'foreign_key_violation',
              constraint = 'price_records_supersedes_fkey';
    end if;
    if target_revoked_at is not null then
      raise exception 'price record % is revoked and cannot be corrected', new.supersedes_id
        using errcode = 'integrity_constraint_violation',
              constraint = 'price_records_supersedes_not_revoked';
    end if;
  end if;

  -- 사건 시각은 서버가 정한다(클라이언트 값은 덮어쓴다. 실행 역할은 이 열의 INSERT 권한이 없다).
  -- 정정 대상 잠금 뒤의 clock_timestamp()라, 먼저 시작한 트랜잭션이 늦게 커밋된 원본을 정정해도
  -- 정정본이 원본보다 이른 시각을 갖지 않는다(재리뷰 1 S2).
  new.created_at := pg_catalog.clock_timestamp();
  new.published_at := new.created_at;

  return new;
end
$$;

-- 정정 행이 들어간 뒤 원본에 정정 시각을 남긴다(호출자 권한. app_api는 superseded_at 열 UPDATE를 받는다).
create function app.price_records_mark_superseded()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  -- 값은 guard_update가 정정본의 published_at으로 바꾼다.
  update app.price_records set superseded_at = new.published_at where id = new.supersedes_id;
  return null;
end
$$;

create trigger price_records_guard_update
  before update on app.price_records
  for each row execute function app.price_records_guard_update();

create trigger price_records_guard_insert
  before insert on app.price_records
  for each row execute function app.price_records_guard_insert();

create trigger price_records_mark_superseded
  after insert on app.price_records
  for each row when (new.supersedes_id is not null)
  execute function app.price_records_mark_superseded();

-- 가격이 가리키는 대상의 식별 열은 바꿀 수 없다(바꾸면 기존 가격 이력의 의미가 달라진다).
-- 인자: 제약 이름, 불변 열 이름들.
create function app.reject_column_changes()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  i int;
begin
  for i in 1 .. tg_nargs - 1 loop
    if (to_jsonb(new) -> tg_argv[i]) is distinct from (to_jsonb(old) -> tg_argv[i]) then
      raise exception '%.% cannot be changed', tg_table_name, tg_argv[i]
        using errcode = 'integrity_constraint_violation',
              constraint = tg_argv[0];
    end if;
  end loop;
  return new;
end
$$;

create trigger store_products_immutable_columns
  before update on app.store_products
  for each row execute function app.reject_column_changes(
    'store_products_immutable_columns', 'store_id', 'product_id');

create trigger promotions_immutable_columns
  before update on app.promotions
  for each row execute function app.reject_column_changes(
    'promotions_immutable_columns', 'store_id', 'source_id', 'valid_from', 'valid_until');

-- 출처의 마트 귀속(store_id)과 유형은 바꿀 수 없다. 이미 붙은 가격·행사와 어긋나기 때문이다(소유자 포함).
create trigger price_sources_immutable_columns
  before update on app.price_sources
  for each row execute function app.reject_column_changes(
    'price_sources_immutable_columns', 'store_id', 'source_type');

-- 행사 출처도 같은 마트 것이어야 한다. 마트·출처는 위 트리거로 불변이라 INSERT만 보면 된다.
create function app.promotions_guard_insert()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  source_store uuid;
begin
  if new.source_id is not null then
    select s.store_id into source_store from app.price_sources s where s.id = new.source_id;
    if not found then
      raise exception 'price source % does not exist (or is not committed yet)', new.source_id
        using errcode = 'foreign_key_violation',
              constraint = 'promotions_source_id_fkey';
    end if;
    if source_store is not null and source_store <> new.store_id then
      raise exception 'source % belongs to another store', new.source_id
        using errcode = 'integrity_constraint_violation',
              constraint = 'promotions_source_store_match';
    end if;
  end if;
  return new;
end
$$;

create trigger promotions_guard_insert
  before insert on app.promotions
  for each row execute function app.promotions_guard_insert();

-- ───────────────────────────── updated_at ─────────────────────────────
create trigger admin_users_touch_updated_at before update on app.admin_users
  for each row execute function app.touch_updated_at();
create trigger regions_touch_updated_at before update on app.regions
  for each row execute function app.touch_updated_at();
create trigger stores_touch_updated_at before update on app.stores
  for each row execute function app.touch_updated_at();
create trigger categories_touch_updated_at before update on app.categories
  for each row execute function app.touch_updated_at();
create trigger product_groups_touch_updated_at before update on app.product_groups
  for each row execute function app.touch_updated_at();
create trigger products_touch_updated_at before update on app.products
  for each row execute function app.touch_updated_at();
create trigger store_products_touch_updated_at before update on app.store_products
  for each row execute function app.touch_updated_at();
create trigger promotions_touch_updated_at before update on app.promotions
  for each row execute function app.touch_updated_at();

-- ───────────────────────────── 권한 ─────────────────────────────
-- 위 전역 기본 권한으로 이미 PUBLIC EXECUTE 없이 생겼지만, 운영 DB의 기본 권한이 다를 경우를 대비해 명시한다.
-- 후속 migration도 새 함수마다 같은 줄을 둔다. 트리거 함수는 EXECUTE 없이도 트리거로 실행된다.
revoke all on all functions in schema app from public;
grant execute on function app.normalize_gtin(text), app.gtin_check_digit_valid(text) to app_api;

-- 표는 소유자(migration 역할) 외에 아무 권한도 없는 상태에서 필요한 것만 준다.
-- TRUNCATE·REFERENCES·TRIGGER는 누구에게도 주지 않는다. 비활성화로 대신하는 표에는 DELETE가 없다.
revoke all on all tables in schema app from public, anon, authenticated, service_role;

grant select on app.admin_users to app_api;  -- 관리자 매핑 쓰기 경로는 T05에서 정한다
grant select, insert, update on
  app.regions, app.stores, app.categories, app.product_groups, app.products
  to app_api;
-- 매핑·행사는 표시용 열만 수정한다. 다른 상품·기간·출처면 새 행을 만들고 기존 행을 비활성화한다.
grant select, insert on app.store_products, app.promotions to app_api;
grant update (store_label, active) on app.store_products to app_api;
grant update (title, description, active) on app.promotions to app_api;
grant select, insert, update, delete on app.product_barcodes, app.product_aliases to app_api;
grant select, insert on app.price_sources to app_api;
-- 시각 열(created_at, published_at, superseded_at, revoked_*)은 INSERT 권한에서 뺀다. 서버가 정한다.
grant select on app.price_records to app_api;
grant insert (
  id, store_id, store_product_id, promotion_id, source_id, price_type, sale_price, regular_price,
  quantity, quantity_unit, pack_count, buy_count, free_count, conditions, observed_at,
  valid_from, valid_until, idempotency_key, supersedes_id, created_by
) on app.price_records to app_api;
-- 철회는 revoked_at에 아무 값이나 넣어 요청한다(서버가 시각을 덮어쓴다).
-- superseded_at은 정정 트리거가 호출자 권한으로 쓰기 때문에 필요하다(직접 설정은 트리거가 거부).
grant update (revoked_at, revoked_by, revoke_reason, superseded_at) on app.price_records to app_api;

-- 새 표·시퀀스는 기본적으로 소유자 외 권한이 없다. app_api 권한·RLS·정책은 새 표를 만드는 migration이 직접 넣는다.

-- ───────────────────────────── RLS ─────────────────────────────
-- 주 방어선은 스키마 권한이다. RLS는 추가 방어선으로 켜고 정책은 app_api 전용으로만 둔다.
-- 소유자(migration 역할)는 RLS를 적용받지 않는다.
alter table app.admin_users enable row level security;
alter table app.regions enable row level security;
alter table app.stores enable row level security;
alter table app.categories enable row level security;
alter table app.product_groups enable row level security;
alter table app.products enable row level security;
alter table app.product_barcodes enable row level security;
alter table app.product_aliases enable row level security;
alter table app.store_products enable row level security;
alter table app.price_sources enable row level security;
alter table app.promotions enable row level security;
alter table app.price_records enable row level security;

create policy app_api_all on app.admin_users for all to app_api using (true) with check (true);
create policy app_api_all on app.regions for all to app_api using (true) with check (true);
create policy app_api_all on app.stores for all to app_api using (true) with check (true);
create policy app_api_all on app.categories for all to app_api using (true) with check (true);
create policy app_api_all on app.product_groups for all to app_api using (true) with check (true);
create policy app_api_all on app.products for all to app_api using (true) with check (true);
create policy app_api_all on app.product_barcodes for all to app_api using (true) with check (true);
create policy app_api_all on app.product_aliases for all to app_api using (true) with check (true);
create policy app_api_all on app.store_products for all to app_api using (true) with check (true);
create policy app_api_all on app.price_sources for all to app_api using (true) with check (true);
create policy app_api_all on app.promotions for all to app_api using (true) with check (true);
create policy app_api_all on app.price_records for all to app_api using (true) with check (true);
