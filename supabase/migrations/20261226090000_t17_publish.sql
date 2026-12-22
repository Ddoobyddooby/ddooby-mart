-- T17 공개: 승인 품목 → 가격 기록, 검수 완료, 보관 기한, 수집 ↔ 가격 출처 (docs/db/schema.md 5.8절,
-- docs/api/contract.md 5.13절)
--
-- * 공개 = price_records.collection_item_id가 이 품목인 가격 기록이 있다. 따로 상태를 두지 않는다
--   (정정본은 supersedes_id로 이어지고 이 열은 비어 있다). 한 품목은 한 번만 공개된다(유일 인덱스, BR-009·018)
-- * 공개한 품목은 되돌릴 수 없고 그 수집은 반려할 수 없다. 고치려면 가격 정정·철회(BR-008)
-- * 검수 완료(COMPLETED)·수집 반려(REJECTED)가 되면 DB가 보관 기한을 쓴다(실행 역할은 바꿀 수 없다)

-- ───────────────────────────── 수집: 검수 완료·보관 기한 ─────────────────────────────

-- 기존 반려 수집 소급: 반려 이력의 시각 + 30일. 이력이 없으면(직접 SQL) 지금부터 30일(일찍 지우지 않는다)
update app.collections c
   set review_completed_at = f.at, originals_delete_after = f.at + interval '720 hours'
  from (
    select r.id, coalesce(
      (select min(l.created_at) from app.review_logs l
        where l.collection_id = r.id and l.action = 'COLLECTION_REJECT'), now()) as at
      from app.collections r where r.status = 'REJECTED' and r.review_completed_at is null
  ) f
 where c.id = f.id;

alter table app.collections
  drop constraint collections_status_known,
  add constraint collections_status_known check (status in (
    'UPLOADING', 'UPLOADED', 'CANCELLED', 'PROCESSING', 'PENDING_REVIEW', 'FAILED', 'REJECTED',
    'COMPLETED')),
  drop constraint collections_processing_consistent,
  add constraint collections_processing_consistent check (
    (processing_started_at is not null)
      = (status in ('PROCESSING', 'PENDING_REVIEW', 'FAILED', 'REJECTED', 'COMPLETED'))
    and (processed_at is not null)
      = (status in ('PENDING_REVIEW', 'FAILED', 'REJECTED', 'COMPLETED'))
    and (processed_at is null or processed_at >= processing_started_at)),
  drop constraint collections_extraction_model_consistent,
  add constraint collections_extraction_model_consistent check (
    (status not in ('PENDING_REVIEW', 'REJECTED', 'COMPLETED') or extraction_model is not null)
    and (status in ('PENDING_REVIEW', 'FAILED', 'REJECTED', 'COMPLETED')
         or extraction_model is null)),
  drop constraint collections_extracted_consistent,
  add constraint collections_extracted_consistent check (
    status in ('PENDING_REVIEW', 'REJECTED', 'COMPLETED') or (
      extracted_store_name is null and extracted_observed_at is null
      and extracted_promotion_start is null and extracted_promotion_end is null)),
  drop constraint collections_current_attempt_consistent,
  add constraint collections_current_attempt_consistent check (
    current_attempt_id is null
    or status in ('PROCESSING', 'PENDING_REVIEW', 'FAILED', 'REJECTED', 'COMPLETED')),
  -- 검수가 끝난 수집은 반드시 보관 기한이 있다(collections_retention_consistent가 두 열을 묶는다)
  add constraint collections_finished_has_retention check (
    status not in ('REJECTED', 'COMPLETED') or review_completed_at is not null),
  -- price_sources의 (collection_id, store_id, source_type) 복합 FK 대상
  add constraint collections_id_store_type_key unique (id, store_id, collection_type);

comment on column app.collections.review_completed_at is
  '검수가 끝난 시각(COMPLETED 완료 또는 REJECTED 반려). 상태 전이 트리거가 쓴다 (T17)';

-- T16 규칙 + PENDING_REVIEW → COMPLETED(모든 품목이 공개 또는 반려), 공개한 품목이 있으면 수집 반려 금지,
-- 검수가 끝나는 전이에서 보관 기한 기록
create or replace function app.collections_status_transition()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if new.status is not distinct from old.status then
    return new;
  end if;
  if not (
    (old.status = 'UPLOADING' and new.status in ('UPLOADED', 'CANCELLED'))
    or (old.status = 'UPLOADED' and new.status = 'PROCESSING')
    or (old.status = 'PROCESSING' and new.status in ('PENDING_REVIEW', 'FAILED'))
    or (old.status = 'PENDING_REVIEW' and new.status in ('REJECTED', 'COMPLETED'))
    or (old.status = 'FAILED' and new.status = 'PROCESSING' and old.failure_reason in (
      'timeout', 'rate_limit', 'upstream_error', 'network_error', 'auth_error', 'save_failed',
      'expired', 'invalid_structure', 'no_items'))
    or (old.status = 'FAILED' and new.status = 'UPLOADED' and old.failure_reason in (
      'collection_not_found', 'collection_not_ready', 'image_not_ready', 'redaction_required',
      'unexpected_path', 'storage_unavailable', 'object_missing', 'hash_mismatch', 'not_jpeg',
      'metadata_present', 'undecodable', 'decoder_busy', 'changed_during_load', 'too_large'))
  ) then
    raise exception 'collection status cannot change from % to %', old.status, new.status
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_status_transition';
  end if;
  if new.status = 'UPLOADED' and (
    select count(*) filter (where ci.status = 'VERIFIED') <> new.image_count
           or count(*) <> new.image_count
    from app.collection_images ci where ci.collection_id = new.id
  ) then
    raise exception 'collection images are not all verified'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_status_transition';
  end if;
  if new.status = 'PROCESSING' and (
    select count(*) from app.extraction_attempts a where a.collection_id = new.id and a.called
  ) >= 3 then
    raise exception 'extraction attempts are exhausted'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_status_transition';
  end if;
  if new.status = 'PENDING_REVIEW'
     and not exists (select 1 from app.collection_items i where i.collection_id = new.id) then
    raise exception 'pending review needs at least one extracted item'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_status_transition';
  end if;
  if new.status = 'REJECTED' and exists (
    select 1 from app.collection_items i join app.price_records p on p.collection_item_id = i.id
     where i.collection_id = new.id
  ) then
    raise exception 'a collection with published items cannot be rejected'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_status_transition';
  end if;
  if new.status = 'COMPLETED' and exists (
    select 1 from app.collection_items i
     where i.collection_id = new.id and i.status <> 'REJECTED'
       and not exists (select 1 from app.price_records p where p.collection_item_id = i.id)
  ) then
    raise exception 'every item must be published or rejected before completion'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_status_transition';
  end if;
  if new.status in ('REJECTED', 'COMPLETED') then
    new.review_completed_at := now();
    new.originals_delete_after := now() + interval '720 hours';
  end if;
  return new;
end
$$;

-- ───────────────────────────── 이력: 완료 ─────────────────────────────

-- 공개는 가격 기록(만든 관리자·시각·품목)이 곧 이력이라 review_logs에 따로 남기지 않는다
alter table app.review_logs
  drop constraint review_logs_action_known,
  add constraint review_logs_action_known check (action in (
    'EDIT', 'SELECT_PRODUCT', 'HOLD', 'REJECT', 'APPROVE', 'REOPEN', 'COLLECTION_REJECT',
    'COLLECTION_COMPLETE')),
  drop constraint review_logs_item_consistent,
  add constraint review_logs_item_consistent check (
    (item_id is null) = (action in ('COLLECTION_REJECT', 'COLLECTION_COMPLETE')));

-- ───────────────────────────── 품목: 공개 뒤 잠금 ─────────────────────────────

-- T16 규칙 + 공개한 품목은 되돌리지 않는다. 가격 INSERT 트리거가 품목을 FOR SHARE로 잠그므로 공개와
-- 되돌리기가 겹쳐도 나중 것이 앞의 커밋을 기다린 뒤 다시 판정한다
create or replace function app.collection_items_review_rules()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if (new.id, new.collection_id, new.item_no, new.evidence_images, new.created_at)
       is distinct from (old.id, old.collection_id, old.item_no, old.evidence_images, old.created_at)
     or new.reviewed_by is null then
    raise exception 'review keeps item identity and evidence and records the admin'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collection_items_review_rules';
  end if;
  perform 1 from app.collections c
   where c.id = new.collection_id and c.status = 'PENDING_REVIEW'
   for share;
  if not found then
    raise exception 'items change only while the collection is pending review'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collection_items_review_rules';
  end if;
  if exists (select 1 from app.price_records p where p.collection_item_id = old.id) then
    raise exception 'a published item is changed only by price correction or revocation'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collection_items_review_rules';
  end if;
  if new.status = old.status then
    if old.status not in ('PENDING_REVIEW', 'HELD') then
      raise exception 'a decided item must be reopened before editing'
        using errcode = 'integrity_constraint_violation',
              constraint = 'collection_items_review_rules';
    end if;
  elsif not (
    (old.status = 'PENDING_REVIEW' and new.status in ('HELD', 'REJECTED', 'APPROVED'))
    or (old.status = 'HELD' and new.status in ('PENDING_REVIEW', 'REJECTED', 'APPROVED'))
    or (old.status in ('REJECTED', 'APPROVED') and new.status = 'PENDING_REVIEW')
  ) then
    raise exception 'item status cannot change from % to %', old.status, new.status
      using errcode = 'integrity_constraint_violation',
            constraint = 'collection_items_status_transition';
  elsif to_jsonb(new) - array['status', 'version', 'reviewed_by', 'reviewed_at']
          is distinct from to_jsonb(old) - array['status', 'version', 'reviewed_by', 'reviewed_at']
  then
    raise exception 'values do not change with a status transition'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collection_items_review_rules';
  end if;
  new.version := old.version + 1;
  new.reviewed_at := now();
  return new;
end
$$;

comment on table app.collection_items is
  'AI 추출 후보와 검수 결과(BR-005). APPROVED = 검수 확정. 공개 여부는 이 품목을 가리키는 price_records로 본다 (T13·T16·T17)';

-- ───────────────────────────── 가격 출처 ↔ 수집 ─────────────────────────────

-- 수집마다 출처 1개. 복합 FK가 마트·유형이 수집과 같음을 보장한다(수집의 두 열은 불변)
alter table app.price_sources
  add column collection_id uuid,
  add constraint price_sources_collection_fkey foreign key (collection_id, store_id, source_type)
    references app.collections (id, store_id, collection_type) on delete restrict,
  add constraint price_sources_collection_has_store check (
    collection_id is null or store_id is not null);
create unique index price_sources_collection_id_key on app.price_sources (collection_id);
comment on table app.price_sources is
  '가격·행사 출처(BR-013). 직접 입력도 MANUAL 출처 행을 만든다. 수집에서 공개한 가격은 그 수집의 출처를 쓴다 (T17)';
comment on column app.price_sources.collection_id is
  '이 출처를 만든 수집(T17). 직접 만든 출처는 null. 불변';

drop trigger price_sources_immutable_columns on app.price_sources;
create trigger price_sources_immutable_columns
  before update on app.price_sources
  for each row execute function app.reject_column_changes(
    'price_sources_immutable_columns', 'store_id', 'source_type', 'collection_id');

-- ───────────────────────────── 가격 기록 ↔ 품목 ─────────────────────────────

drop index app.price_records_collection_item_id_idx;
create unique index price_records_collection_item_id_key
  on app.price_records (collection_item_id);
comment on column app.price_records.collection_item_id is
  '공개한 검수 품목(T17). 품목마다 최대 1건. 정정본은 null이고 supersedes_id로 이어진다';

-- 품목에서 나온 가격은 승인한 값 그대로다(BR-005): 검수 중인 수집의 승인 품목, 같은 마트·확정 상품·그 수집의
-- 출처, 같은 금액·조건 수량. 이름이 guard_insert 뒤라 출처·마트의 기존 오류가 먼저 난다
create function app.price_records_published_item()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  perform 1
    from app.collections c
    join app.collection_items i on i.collection_id = c.id
    join app.store_products sp on sp.id = new.store_product_id
    join app.price_sources s on s.id = new.source_id
   where i.id = new.collection_item_id
     and c.status = 'PENDING_REVIEW' and i.status = 'APPROVED'
     and c.store_id = new.store_id and s.collection_id = c.id
     and sp.product_id = i.matched_product_id
     and new.supersedes_id is null
     and new.price_type = i.price_type
     and new.sale_price = i.sale_price
     and new.regular_price is not distinct from i.regular_price
     and new.buy_count is not distinct from i.buy_count
     and new.free_count is not distinct from i.free_count
     and (new.conditions ->> 'bundle_quantity')::integer is not distinct from i.bundle_quantity
     -- 승인 시 원문을 보존하고 공개 시 clean_text가 공백을 한 칸으로 정리한다.
     and (new.conditions ->> 'description') is not distinct from
         nullif(btrim(regexp_replace(i.condition_description,
           U&'[\0009-\000D\001C-\0020\0085\00A0\1680\2000-\200A\2028\2029\202F\205F\3000]+', ' ', 'g')), '')
   for share of c, i;
  if not found then
    raise exception 'a published price must match an approved item of a collection under review'
      using errcode = 'integrity_constraint_violation',
            constraint = 'price_records_published_item';
  end if;
  return new;
end
$$;

create trigger price_records_published_item
  before insert on app.price_records
  for each row when (new.collection_item_id is not null)
  execute function app.price_records_published_item();

-- ───────────────────────────── 공개 요청(멱등) ─────────────────────────────

create table app.collection_publications (
  id uuid not null default gen_random_uuid(),
  collection_id uuid not null,
  idempotency_key text not null,
  -- 키를 뺀 요청 본문. 같은 키의 다른 본문을 409로 가른다
  request jsonb not null,
  created_by uuid not null,
  created_at timestamptz not null default now(),
  constraint collection_publications_pkey primary key (id),
  constraint collection_publications_collection_id_fkey foreign key (collection_id)
    references app.collections (id) on delete restrict,
  constraint collection_publications_created_by_fkey foreign key (created_by)
    references app.admin_users (id) on delete restrict,
  constraint collection_publications_idempotency_key_key unique (idempotency_key),
  constraint collection_publications_idempotency_key_format check (
    idempotency_key ~ '^[A-Za-z0-9._:-]{8,128}$'),
  constraint collection_publications_request_object check (jsonb_typeof(request) = 'object')
);
comment on table app.collection_publications is
  '성공한 공개 요청(불변). 같은 멱등 키의 재요청을 알아본다 (T17)';
create index collection_publications_collection_id_idx
  on app.collection_publications (collection_id);
create index collection_publications_created_by_idx on app.collection_publications (created_by);

revoke all on function app.collections_status_transition() from public;
revoke all on function app.collection_items_review_rules() from public;
revoke all on function app.price_records_published_item() from public;

-- ───────────────────────────── 권한·RLS ─────────────────────────────

-- 보관 기한 두 열의 UPDATE는 주지 않는다(전이 트리거만 쓴다)
grant insert (collection_item_id) on app.price_records to app_api;
grant select on app.collection_publications to app_api;
grant insert (collection_id, idempotency_key, request, created_by)
  on app.collection_publications to app_api;

alter table app.collection_publications enable row level security;
create policy app_api_all on app.collection_publications
  for all to app_api using (true) with check (true);
