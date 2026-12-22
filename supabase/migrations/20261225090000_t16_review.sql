-- T16 검수: 품목 상태·확정 상품·버전·검수 이력, 수집 반려 (docs/db/schema.md 5.7절,
-- docs/api/contract.md 5.12절)
--
-- * 승인(APPROVED)은 검수 확정이지 공개가 아니다(BR-005). 가격 기록·학습·review_completed_at은 T17
-- * 품목 변경은 수집이 PENDING_REVIEW일 때만. 버전·처리 시각·이력은 DB가 쓴다(빠뜨릴 수 없게)
-- * 수집 반려(REJECTED)는 끝이고, 공개될 수 없으므로 같은 이미지를 다시 올릴 수 있게 해시를 푼다

-- ───────────────────────────── 수집: 반려 ─────────────────────────────

alter table app.collections
  drop constraint collections_status_known,
  add constraint collections_status_known check (status in (
    'UPLOADING', 'UPLOADED', 'CANCELLED', 'PROCESSING', 'PENDING_REVIEW', 'FAILED', 'REJECTED')),
  drop constraint collections_processing_consistent,
  add constraint collections_processing_consistent check (
    (processing_started_at is not null)
      = (status in ('PROCESSING', 'PENDING_REVIEW', 'FAILED', 'REJECTED'))
    and (processed_at is not null) = (status in ('PENDING_REVIEW', 'FAILED', 'REJECTED'))
    and (processed_at is null or processed_at >= processing_started_at)),
  drop constraint collections_extraction_model_consistent,
  add constraint collections_extraction_model_consistent check (
    (status not in ('PENDING_REVIEW', 'REJECTED') or extraction_model is not null)
    and (status in ('PENDING_REVIEW', 'FAILED', 'REJECTED') or extraction_model is null)),
  drop constraint collections_extracted_consistent,
  add constraint collections_extracted_consistent check (
    status in ('PENDING_REVIEW', 'REJECTED') or (
      extracted_store_name is null and extracted_observed_at is null
      and extracted_promotion_start is null and extracted_promotion_end is null)),
  drop constraint collections_current_attempt_consistent,
  add constraint collections_current_attempt_consistent check (
    current_attempt_id is null
    or status in ('PROCESSING', 'PENDING_REVIEW', 'FAILED', 'REJECTED'));

-- T14a 규칙 + PENDING_REVIEW → REJECTED(수집 반려, 되돌리지 않는다)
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
    or (old.status = 'PENDING_REVIEW' and new.status = 'REJECTED')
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
  return new;
end
$$;

-- T14b 규칙 + 중복 해제(released_at)를 반려된 수집에도 허용
create or replace function app.collection_images_status_rules()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if tg_op = 'INSERT' then
    if new.status <> 'PENDING' or new.released_at is not null or new.redaction_id is not null
       or new.original_deleted_at is not null or new.display_deleted_at is not null
       or new.redaction_deleted_at is not null then
      raise exception 'new collection image must be pending, unreleased, unredacted and undeleted'
        using errcode = 'integrity_constraint_violation',
              constraint = 'collection_images_status_rules';
    end if;
    return new;
  end if;
  -- 중복 해제(released_at)는 수집이 CANCELLED·REJECTED일 때만 생기고 되돌리지 않는다
  if new.released_at is distinct from old.released_at and (
    old.released_at is not null
    or not exists (
      select 1 from app.collections c where c.id = new.collection_id
         and c.status in ('CANCELLED', 'REJECTED'))
  ) then
    raise exception 'released_at follows collection cancellation or rejection only'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collection_images_status_rules';
  end if;
  if old.status = 'VERIFIED' and (
    new.status, new.upload_id, new.original_path, new.display_path, new.format, new.byte_size,
    new.sha256, new.width, new.height, new.verified_at, new.last_rejection
  ) is distinct from (
    old.status, old.upload_id, old.original_path, old.display_path, old.format, old.byte_size,
    old.sha256, old.width, old.height, old.verified_at, old.last_rejection
  ) then
    raise exception 'verified collection image cannot be changed'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collection_images_status_rules';
  end if;
  if old.status = 'PENDING' and new.status = 'VERIFIED' and not exists (
    select 1 from app.collections c where c.id = new.collection_id and c.status = 'UPLOADING'
  ) then
    raise exception 'collection is not uploading'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collection_images_status_rules';
  end if;
  if (
    new.redaction_id, new.redaction_path, new.redaction_boxes, new.redaction_no_pii,
    new.redaction_sha256, new.redacted_at, new.redacted_by
  ) is distinct from (
    old.redaction_id, old.redaction_path, old.redaction_boxes, old.redaction_no_pii,
    old.redaction_sha256, old.redacted_at, old.redacted_by
  ) then
    if new.status <> 'VERIFIED' or new.released_at is not null then
      raise exception 'redaction changes only on verified images of uploaded collections'
        using errcode = 'integrity_constraint_violation',
              constraint = 'collection_images_status_rules';
    end if;
    perform 1 from app.collections c
     where c.id = new.collection_id and c.status = 'UPLOADED'
     for share;
    if not found then
      raise exception 'redaction changes only on verified images of uploaded collections'
        using errcode = 'integrity_constraint_violation',
              constraint = 'collection_images_status_rules';
    end if;
  end if;
  -- 보관 기한 삭제 기록: null → 값 한 번만(되돌리거나 바꾸지 않음). 검증된 이미지이고 수집의 보관
  -- 기한이 지났을 때만(수집 행 FOR SHARE — 기한 연장과 줄을 선다). 가린 본은 영수증이 아니고
  -- 가린 본이 있을 때만(영수증 가린 본은 남긴다, contract 5.6.6)
  if (new.original_deleted_at, new.display_deleted_at, new.redaction_deleted_at)
       is distinct from (old.original_deleted_at, old.display_deleted_at, old.redaction_deleted_at)
  then
    if (old.original_deleted_at is not null
          and new.original_deleted_at is distinct from old.original_deleted_at)
       or (old.display_deleted_at is not null
          and new.display_deleted_at is distinct from old.display_deleted_at)
       or (old.redaction_deleted_at is not null
          and new.redaction_deleted_at is distinct from old.redaction_deleted_at)
       or new.status <> 'VERIFIED' then
      raise exception 'deletion records are set once on verified images'
        using errcode = 'integrity_constraint_violation',
              constraint = 'collection_images_status_rules';
    end if;
    perform 1 from app.collections c
     where c.id = new.collection_id
       and c.originals_delete_after is not null and c.originals_delete_after <= now()
       and (new.redaction_deleted_at is null
            or (c.collection_type <> 'RECEIPT' and new.redaction_path is not null))
     for share;
    if not found then
      raise exception 'deletion records need a passed retention deadline'
        using errcode = 'integrity_constraint_violation',
              constraint = 'collection_images_status_rules';
    end if;
  end if;
  return new;
end
$$;

drop trigger collections_release_images on app.collections;
create trigger collections_release_images
  after update of status on app.collections
  for each row
  when (new.status in ('CANCELLED', 'REJECTED') and old.status is distinct from new.status)
  execute function app.collections_release_images();

-- ───────────────────────────── 품목: 검수 열 ─────────────────────────────

alter table app.collection_items
  add column version integer not null default 1,
  add column matched_product_id uuid,
  add column reviewed_by uuid,
  add column reviewed_at timestamptz,
  add constraint collection_items_id_collection_key unique (id, collection_id),
  add constraint collection_items_matched_product_id_fkey foreign key (matched_product_id)
    references app.products (id) on delete restrict,
  add constraint collection_items_reviewed_by_fkey foreign key (reviewed_by)
    references app.admin_users (id) on delete restrict,
  add constraint collection_items_reviewed_consistent check (
    (reviewed_by is null) = (reviewed_at is null)
    and (status = 'PENDING_REVIEW' or reviewed_by is not null)),
  drop constraint collection_items_status_known,
  add constraint collection_items_status_known check (
    status in ('PENDING_REVIEW', 'HELD', 'REJECTED', 'APPROVED')),
  -- 승인 조건: 확정 상품·가격 필수값이 있고 막는 검수 오류가 없다(API review.approval_errors와 같은
  -- 규칙, tests/db/test_review_api.py가 대조). 바코드 오류는 매칭 신호일 뿐이라 막지 않는다.
  -- NULL 비교가 CHECK를 통과하지 않게 전체를 is true로 본다
  add constraint collection_items_approved_valid check (status <> 'APPROVED' or (
    matched_product_id is not null
    and app.clean_text(product_name) is not null
    and price_type is not null
    and sale_price between 1 and 99999999
    and (regular_price is null or regular_price between sale_price and 99999999)
    and case when price_type = 'MULTIBUY'
      then buy_count between 1 and 99 and free_count between 1 and 99
      else buy_count is null and free_count is null end
    and case when price_type = 'BULK'
      then bundle_quantity between 2 and 99
      else bundle_quantity is null end
    and case
      when price_type in ('MEMBER', 'CARD') then app.clean_text(condition_description) is not null
      when price_type = 'REGULAR' then app.clean_text(condition_description) is null
      else true end
    and (quantity is null or quantity > 0)
    and (quantity_unit is null
         or quantity_unit in ('g', 'kg', 'mL', 'L', 'ea', 'bunch', 'net', 'pack'))
    and (pack_count is null or pack_count between 1 and 999)) is true);
create index collection_items_matched_product_id_idx on app.collection_items (matched_product_id);
create index collection_items_reviewed_by_idx on app.collection_items (reviewed_by);

comment on table app.collection_items is
  'AI 추출 후보와 검수 결과(BR-005). 공개 가격이 아니다. APPROVED = 검수 확정, 공개는 T17 (T13·T16)';
comment on column app.collection_items.version is
  '바뀔 때마다 DB가 1씩 올린다. 요청이 본 버전과 다르면 409(동시 수정 방지, T16)';
comment on column app.collection_items.matched_product_id is '관리자가 확정한 상품(추천이 아니다, T16)';

-- ───────────────────────────── 검수 이력 ─────────────────────────────

create table app.review_logs (
  id uuid not null default gen_random_uuid(),
  -- 일어난 순서. 한 트랜잭션의 이력(상품 확정 → 승인)은 created_at이 같아 시각으로 정렬할 수 없다
  seq bigint generated always as identity,
  collection_id uuid not null,
  item_id uuid,
  admin_id uuid not null,
  action text not null,
  -- 바뀐 열만. 처음 고칠 때의 before_values가 AI 원값이다
  before_values jsonb not null,
  after_values jsonb not null,
  created_at timestamptz not null default now(),
  constraint review_logs_pkey primary key (id),
  constraint review_logs_collection_id_fkey foreign key (collection_id)
    references app.collections (id) on delete restrict,
  constraint review_logs_item_fkey foreign key (item_id, collection_id)
    references app.collection_items (id, collection_id) on delete restrict,
  constraint review_logs_admin_id_fkey foreign key (admin_id)
    references app.admin_users (id) on delete restrict,
  constraint review_logs_action_known check (action in (
    'EDIT', 'SELECT_PRODUCT', 'HOLD', 'REJECT', 'APPROVE', 'REOPEN', 'COLLECTION_REJECT')),
  constraint review_logs_item_consistent check (
    (item_id is null) = (action = 'COLLECTION_REJECT')),
  constraint review_logs_values_object check (
    jsonb_typeof(before_values) = 'object' and jsonb_typeof(after_values) = 'object')
);
comment on table app.review_logs is '검수 이력(불변): 누가 무엇을 어떻게 바꿨나 (T16)';
create index review_logs_collection_id_idx on app.review_logs (collection_id, seq);
create index review_logs_item_id_idx on app.review_logs (item_id, collection_id);
create index review_logs_admin_id_idx on app.review_logs (admin_id);

create trigger review_logs_immutable
  before update on app.review_logs
  for each row execute function app.reject_column_changes(
    'review_logs_immutable', 'id', 'seq', 'collection_id', 'item_id', 'admin_id', 'action',
    'before_values', 'after_values', 'created_at');

-- ───────────────────────────── 품목 규칙 ─────────────────────────────

-- 전이: PENDING_REVIEW ↔ HELD, PENDING_REVIEW | HELD → REJECTED | APPROVED,
--       REJECTED | APPROVED → PENDING_REVIEW(되돌리기. 공개 뒤 잠금은 T17이 더한다)
-- 값·확정 상품은 상태가 그대로인 UPDATE로, PENDING_REVIEW·HELD에서만 바뀐다(승인한 값 = 본 값).
-- 수집 상태를 FOR SHARE로 읽어 수집 반려와 줄을 선다
create function app.collection_items_review_rules()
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

create trigger collection_items_review_rules
  before update on app.collection_items
  for each row execute function app.collection_items_review_rules();

-- 확정 상품은 정할 때와 승인할 때 실효 활성(상품·상품군·카테고리)이어야 한다.
-- 제약 이름 = 트리거 이름(integrity.RULES가 실제 객체 이름을 가리킨다)
create function app.collection_items_product_active()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  product_quantity numeric;
begin
  select p.quantity into product_quantity
    from app.categories c
    join app.product_groups g on g.category_id = c.id
    join app.products p on p.group_id = g.id
   where p.id = new.matched_product_id and p.active and g.active and c.active
   for share;
  if not found then
    raise exception 'matched product must exist and be active'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collection_items_product_active';
  end if;
  -- 규격 없는 상품(무게를 재서 파는 신선식품)은 품목에 내용량이 있어야 가격이 된다
  if new.status = 'APPROVED' and product_quantity is null
     and (new.quantity is null or new.quantity_unit is null) then
    raise exception 'a product without a spec needs the item quantity'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collection_items_approved_quantity';
  end if;
  return new;
end
$$;

create trigger collection_items_product_active
  before update on app.collection_items
  for each row
  when (new.matched_product_id is not null and (
    new.status = 'APPROVED' or new.matched_product_id is distinct from old.matched_product_id))
  execute function app.collection_items_product_active();

create function app.collection_items_write_log()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  before_changes jsonb;
  after_changes jsonb;
begin
  select coalesce(jsonb_object_agg(o.key, o.value), '{}'), coalesce(jsonb_object_agg(o.key, n.value), '{}')
    into before_changes, after_changes
    from jsonb_each(to_jsonb(old)) o join jsonb_each(to_jsonb(new)) n on n.key = o.key
   where o.value is distinct from n.value
     and o.key not in ('version', 'reviewed_by', 'reviewed_at');
  insert into app.review_logs
    (collection_id, item_id, admin_id, action, before_values, after_values)
  values (
    new.collection_id, new.id, new.reviewed_by,
    case
      when new.status = old.status then
        case when after_changes - 'matched_product_id' = '{}'
                  and after_changes ? 'matched_product_id'
          then 'SELECT_PRODUCT' else 'EDIT' end
      when new.status = 'HELD' then 'HOLD'
      when new.status = 'REJECTED' then 'REJECT'
      when new.status = 'APPROVED' then 'APPROVE'
      else 'REOPEN'
    end,
    before_changes, after_changes);
  return null;
end
$$;

create trigger collection_items_write_log
  after update on app.collection_items
  for each row execute function app.collection_items_write_log();

revoke all on function app.collections_status_transition() from public;
revoke all on function app.collection_images_status_rules() from public;
revoke all on function app.collection_items_review_rules() from public;
revoke all on function app.collection_items_product_active() from public;
revoke all on function app.collection_items_write_log() from public;

-- ───────────────────────────── 권한·RLS ─────────────────────────────

-- 근거 이미지·품목 번호·버전·처리 시각은 주지 않는다(버전·시각은 트리거가 쓴다). 삭제 없음
grant update (
  status, product_name, brand, quantity, quantity_unit, pack_count, barcode, price_type,
  sale_price, regular_price, buy_count, free_count, bundle_quantity, condition_description,
  uncertain_fields, matched_product_id, reviewed_by
) on app.collection_items to app_api;
grant select on app.review_logs to app_api;
grant insert (collection_id, item_id, admin_id, action, before_values, after_values)
  on app.review_logs to app_api;

alter table app.review_logs enable row level security;
create policy app_api_all on app.review_logs for all to app_api using (true) with check (true);
