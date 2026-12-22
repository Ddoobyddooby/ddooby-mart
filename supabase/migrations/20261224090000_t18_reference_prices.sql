-- T18 참고 시세: 참가격(KCA)·KAMIS 공공 값 저장 (docs/db/schema.md 5.6절, docs/api/contract.md 5.10절)
--
-- * 공공 값은 reference_prices에만 둔다. price_records·price_sources·지역 통계와 연결하지 않는다(BR-010).
--   이 표들은 price_records·stores·store_products를 참조하지 않고, 그쪽도 이 표를 참조하지 않는다
-- * 표준 상품(products)과의 매핑은 만들지 않는다(자동 매칭 금지, 연결은 T27)
-- * origin: 'live' = 실제 공공 API 응답, 'mock' = 로컬·테스트 모의 응답. 같은 표에 섞이지 않게
--   키·조회에 origin을 넣는다(실자료·모의 자료 격리)
-- * source_sync_logs: 수집 실행 기록. 안전한 오류 코드·건수·기준일만 남기고 키·URL·응답 원문은 없다.
--   source_type은 일반 형식만 검사한다(T13~T19가 공용으로 쓸 수 있게 다른 영역의 제약을 두지 않는다)

-- ───────────────────────────── 수집 실행 기록 ─────────────────────────────
create table app.source_sync_logs (
  id uuid not null default gen_random_uuid(),
  source_type text not null,
  origin text not null,
  status text not null default 'RUNNING',
  requested_by uuid not null,
  observed_on date,
  item_count integer,
  inserted_count integer,
  updated_count integer,
  unchanged_count integer,
  error_code text,
  started_at timestamptz not null default now(),
  finished_at timestamptz,
  created_at timestamptz not null default now(),
  constraint source_sync_logs_pkey primary key (id),
  constraint source_sync_logs_source_type_format check (source_type ~ '^[A-Z][A-Z0-9_]{1,31}$'),
  constraint source_sync_logs_origin_allowed check (origin in ('live', 'mock')),
  constraint source_sync_logs_status_allowed check (status in ('RUNNING', 'SUCCEEDED', 'FAILED')),
  constraint source_sync_logs_error_code_format
    check (error_code is null or error_code ~ '^[a-z][a-z0-9_]{0,39}$'),
  constraint source_sync_logs_counts_nonnegative check (
    coalesce(item_count, 0) >= 0 and coalesce(inserted_count, 0) >= 0
    and coalesce(updated_count, 0) >= 0 and coalesce(unchanged_count, 0) >= 0),
  -- RUNNING ⇔ 끝난 시각 없음. 성공은 건수가 모두 있고 오류 코드가 없다. 실패는 그 반대
  constraint source_sync_logs_state_consistent check (
    (status = 'RUNNING') = (finished_at is null)
    and (status <> 'SUCCEEDED' or (
      error_code is null and item_count is not null and inserted_count is not null
      and updated_count is not null and unchanged_count is not null
      and item_count = inserted_count + updated_count + unchanged_count))
    and (status <> 'FAILED' or (
      error_code is not null and item_count is null and inserted_count is null
      and updated_count is null and unchanged_count is null and observed_on is null))
    and (status <> 'RUNNING' or (
      error_code is null and item_count is null and inserted_count is null
      and updated_count is null and unchanged_count is null and observed_on is null))),
  constraint source_sync_logs_finished_after_start
    check (finished_at is null or finished_at >= started_at),
  constraint source_sync_logs_requested_by_fkey foreign key (requested_by)
    references app.admin_users (id) on delete restrict
);
comment on column app.source_sync_logs.observed_on is
  '성공한 수집의 가장 늦은 기준일(공공 API가 알린 조사일). 수집 시각(finished_at)과 다르다';
-- 같은 출처의 같은 origin은 한 번에 하나만 수집한다(동시 실행 → 409)
create unique index source_sync_logs_one_running
  on app.source_sync_logs (source_type, origin) where status = 'RUNNING';
create index source_sync_logs_started_idx on app.source_sync_logs (started_at desc, id desc);
create index source_sync_logs_source_started_idx
  on app.source_sync_logs (source_type, started_at desc, id desc);
-- FK 선두 인덱스(관리자 행 삭제 검사가 표 전체를 훑지 않게)
create index source_sync_logs_requested_by_idx on app.source_sync_logs (requested_by);

-- RUNNING → SUCCEEDED·FAILED로 한 번만 바뀐다. 끝난 기록은 다시 바꾸지 않는다
create function app.source_sync_logs_guard()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if old.status <> 'RUNNING' then
    raise exception 'finished sync log cannot change'
      using errcode = 'integrity_constraint_violation',
            constraint = 'source_sync_logs_finished_fixed';
  end if;
  if (new.source_type, new.origin, new.requested_by, new.started_at)
       is distinct from (old.source_type, old.origin, old.requested_by, old.started_at) then
    raise exception 'sync log identity is immutable'
      using errcode = 'integrity_constraint_violation',
            constraint = 'source_sync_logs_identity_fixed';
  end if;
  return new;
end
$$;

create trigger source_sync_logs_guard
  before update on app.source_sync_logs
  for each row execute function app.source_sync_logs_guard();

-- ───────────────────────────── 참고 품목 ─────────────────────────────
-- 출처가 부르는 품목 그대로(표준 상품과 무관). KAMIS는 productno, KCA는 goodId가 키
create table app.reference_items (
  id uuid not null default gen_random_uuid(),
  source text not null,
  origin text not null,
  source_item_key text not null,
  name text not null,
  created_at timestamptz not null default now(),
  constraint reference_items_pkey primary key (id),
  constraint reference_items_source_allowed check (source in ('KAMIS', 'KCA')),
  constraint reference_items_origin_allowed check (origin in ('live', 'mock')),
  constraint reference_items_key_format
    check (char_length(source_item_key) between 1 and 100 and source_item_key = btrim(source_item_key)),
  constraint reference_items_name_length check (char_length(btrim(name)) between 1 and 200),
  constraint reference_items_source_key unique (source, origin, source_item_key),
  -- reference_prices의 (품목, 출처, origin) 복합 FK 대상: 가격이 품목과 다른 출처로 갈라지지 않게
  constraint reference_items_id_source_origin_key unique (id, source, origin)
);

-- ───────────────────────────── 참고 가격 ─────────────────────────────
-- 관측값 한 건: (품목, 범위, 기준일). 범위(scope)는 출처가 알린 구분(KAMIS 소매·도매, KCA 점포)
create table app.reference_prices (
  id uuid not null default gen_random_uuid(),
  item_id uuid not null,
  source text not null,
  origin text not null,
  scope_code text not null,
  scope_label text not null,
  observed_on date not null,
  price integer not null,
  unit text,
  on_discount boolean,
  discount_start date,
  discount_end date,
  plus_one boolean,
  sync_log_id uuid not null,
  collected_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  constraint reference_prices_pkey primary key (id),
  constraint reference_prices_item_fkey foreign key (item_id, source, origin)
    references app.reference_items (id, source, origin) on delete restrict,
  constraint reference_prices_sync_log_fkey foreign key (sync_log_id)
    references app.source_sync_logs (id) on delete restrict,
  constraint reference_prices_scope_code_format check (scope_code ~ '^[a-z0-9:_-]{1,60}$'),
  constraint reference_prices_scope_label_length check (char_length(btrim(scope_label)) between 1 and 100),
  constraint reference_prices_price_range check (price between 1 and 100000000),
  constraint reference_prices_unit_length
    check (unit is null or char_length(btrim(unit)) between 1 and 30),
  -- 할인 기간은 할인 중일 때만, 시작 ≤ 끝. 증정(1+1) 여부는 할인과 별개 열이다
  constraint reference_prices_discount_period check (
    (discount_start is null and discount_end is null) or on_discount is true),
  constraint reference_prices_discount_order
    check (discount_start is null or discount_end is null or discount_start <= discount_end),
  constraint reference_prices_key unique (item_id, scope_code, observed_on)
);
create index reference_prices_item_observed_idx
  on app.reference_prices (item_id, observed_on desc, scope_code, id);
create index reference_prices_sync_log_idx on app.reference_prices (sync_log_id);

-- ───────────────────────────── 권한 ─────────────────────────────
revoke all on function app.source_sync_logs_guard() from public;

-- 읽기·쓰기는 API 서버(app_api)만. anon·authenticated에는 아무것도 주지 않는다(공개 조회는 T27)
grant select on app.source_sync_logs, app.reference_items, app.reference_prices to app_api;
grant insert (source_type, origin, requested_by) on app.source_sync_logs to app_api;
grant update (status, observed_on, item_count, inserted_count, updated_count, unchanged_count,
              error_code, finished_at) on app.source_sync_logs to app_api;
grant insert (source, origin, source_item_key, name) on app.reference_items to app_api;
grant update (name) on app.reference_items to app_api;
grant insert (item_id, source, origin, scope_code, scope_label, observed_on, price, unit,
              on_discount, discount_start, discount_end, plus_one, sync_log_id)
  on app.reference_prices to app_api;
grant update (price, unit, on_discount, discount_start, discount_end, plus_one, sync_log_id,
              collected_at) on app.reference_prices to app_api;

-- ───────────────────────────── RLS ─────────────────────────────
alter table app.source_sync_logs enable row level security;
alter table app.reference_items enable row level security;
alter table app.reference_prices enable row level security;
create policy app_api_all on app.source_sync_logs for all to app_api using (true) with check (true);
create policy app_api_all on app.reference_items for all to app_api using (true) with check (true);
create policy app_api_all on app.reference_prices for all to app_api using (true) with check (true);
