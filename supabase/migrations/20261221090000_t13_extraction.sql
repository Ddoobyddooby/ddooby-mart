-- T13 AI 추출: 수집 처리 상태·추출 결과(검수 전 후보) (docs/db/schema.md 5.3절, docs/api/contract.md 5.7절)
--
-- * 수집 상태: UPLOADED → PROCESSING → PENDING_REVIEW | FAILED. FAILED는 T13에서 끝(재시도·만료는 T14)
-- * 외부 전송은 PROCESSING 전이를 커밋한 뒤에만 한다. 그 뒤 가린 본 변경은 DB가 거부한다(아래 상태 규칙)
-- * 추출 결과는 공개 가격이 아니라 검수 전 후보(collection_items, BR-005). 범위 밖 값도 그대로 둔다
--   (검수 오류는 API가 값에서 계산해 표시한다). 값 자체의 모양(타입·근거 이미지 번호)은 여기서 막는다

-- ───────────────────────────── 수집: 처리 상태·문서 값 ─────────────────────────────

alter table app.collections
  add column processing_started_at timestamptz,
  add column processed_at timestamptz,
  add column failure_reason text,
  add column extraction_model text,
  add column extracted_store_name text,
  add column extracted_observed_at text,
  add column extracted_promotion_start text,
  add column extracted_promotion_end text,
  drop constraint collections_status_known,
  add constraint collections_status_known check (status in (
    'UPLOADING', 'UPLOADED', 'CANCELLED', 'PROCESSING', 'PENDING_REVIEW', 'FAILED')),
  add constraint collections_processing_consistent check (
    (processing_started_at is not null) = (status in ('PROCESSING', 'PENDING_REVIEW', 'FAILED'))
    and (processed_at is not null) = (status in ('PENDING_REVIEW', 'FAILED'))
    and (processed_at is null or processed_at >= processing_started_at)),
  add constraint collections_failure_consistent check (
    (failure_reason is not null) = (status = 'FAILED')),
  -- AI 장애·응답 사유 + 외부 전송 관문(ai_input.BlockReason) 사유. 사용자 문장이 아니라 열거 값
  add constraint collections_failure_reason_known check (failure_reason is null or failure_reason in (
    'timeout', 'rate_limit', 'upstream_error', 'auth_error', 'network_error',
    'refusal', 'incomplete', 'empty_response', 'invalid_structure', 'no_items', 'save_failed',
    'collection_not_found', 'collection_not_ready', 'image_not_ready', 'redaction_required',
    'unexpected_path', 'storage_unavailable', 'object_missing', 'hash_mismatch', 'not_jpeg',
    'metadata_present', 'undecodable', 'decoder_busy', 'changed_during_load', 'too_large')),
  -- 채택한 결과의 모델. 실패는 마지막으로 부른 모델(부르기 전에 막혔으면 없음)
  add constraint collections_extraction_model_consistent check (
    (status <> 'PENDING_REVIEW' or extraction_model is not null)
    and (status in ('PENDING_REVIEW', 'FAILED') or extraction_model is null)),
  add constraint collections_extracted_consistent check (
    status = 'PENDING_REVIEW' or (
      extracted_store_name is null and extracted_observed_at is null
      and extracted_promotion_start is null and extracted_promotion_end is null));

comment on column app.collections.failure_reason is
  'FAILED 사유(열거 값, T13). AI 장애·응답 사유 또는 외부 전송 관문 차단 사유';
comment on column app.collections.extracted_observed_at is
  '문서에서 읽은 관측 일시 원문(검수 전 후보, 형식 오류도 그대로). 날짜 열도 같다';

-- ───────────────────────────── 추출 후보 ─────────────────────────────

create table app.collection_items (
  id uuid not null default gen_random_uuid(),
  collection_id uuid not null,
  item_no smallint not null,
  status text not null default 'PENDING_REVIEW',
  product_name text,
  brand text,
  quantity numeric,
  quantity_unit text,
  pack_count integer,
  barcode text,
  price_type text,
  sale_price bigint,
  regular_price bigint,
  buy_count integer,
  free_count integer,
  bundle_quantity integer,
  condition_description text,
  evidence_images smallint[] not null,
  uncertain_fields text[] not null,
  created_at timestamptz not null default now(),
  constraint collection_items_pkey primary key (id),
  constraint collection_items_collection_id_fkey foreign key (collection_id)
    references app.collections (id) on delete restrict,
  constraint collection_items_item_no_key unique (collection_id, item_no),
  constraint collection_items_item_no_range check (item_no between 1 and 500),
  -- 검수(T16)가 승인·반려 상태를 더한다
  constraint collection_items_status_known check (status in ('PENDING_REVIEW')),
  constraint collection_items_price_type_known check (price_type is null or price_type in (
    'REGULAR', 'PROMOTION', 'MEMBER', 'CARD', 'BULK', 'MULTIBUY', 'CLEARANCE')),
  -- 근거 이미지 번호(position) 1개 이상. 수집의 장 수 이내인지는 아래 트리거가 본다
  constraint collection_items_evidence_shape check (
    cardinality(evidence_images) between 1 and 10
    and array_position(evidence_images, null) is null
    and 1 <= all (evidence_images) and 10 >= all (evidence_images)),
  constraint collection_items_uncertain_known check (
    array_position(uncertain_fields, null) is null
    and uncertain_fields <@ array[
      'product_name', 'brand', 'quantity', 'quantity_unit', 'pack_count', 'barcode', 'price_type',
      'sale_price', 'regular_price', 'buy_count', 'free_count', 'bundle_quantity',
      'condition_description']::text[])
);
comment on table app.collection_items is
  'AI 추출 후보(검수 전, BR-005). 공개 가격이 아니다. 범위 밖 값도 보존하고 검수 오류로 표시한다 (T13)';

-- FK 참조 검사용(test_every_foreign_key_has_leading_index): unique(collection_id, item_no)가 맡는다

-- 후보는 처리 중인 수집에만, 근거 번호는 그 수집의 장 수 이내. 처리 중 상태를 FOR SHARE로 읽어
-- 같은 수집의 상태 전이와 순서를 맞춘다(결과 저장과 실패 기록이 겹쳐도 한쪽만 이긴다)
create function app.collection_items_insert_rules()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  images smallint;
begin
  select c.image_count into images from app.collections c
   where c.id = new.collection_id and c.status = 'PROCESSING'
   for share;
  if not found then
    raise exception 'collection items are added only while processing'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collection_items_insert_rules';
  end if;
  if new.status <> 'PENDING_REVIEW' or (images >= all (new.evidence_images)) is not true then
    raise exception 'collection item must be pending review with evidence within the collection'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collection_items_insert_rules';
  end if;
  return new;
end
$$;

create trigger collection_items_insert_rules
  before insert on app.collection_items
  for each row execute function app.collection_items_insert_rules();

revoke all on function app.collection_items_insert_rules() from public;

-- 가격 기록 ↔ 후보 연결(schema.md 1절 "collection_items를 만드는 migration에서 FK와 함께"). 값을 쓰는
-- 공개 단계(T17)가 INSERT 권한을 준다. price_records_guard_update가 to_jsonb로 비교하므로 불변이다
alter table app.price_records
  add column collection_item_id uuid,
  add constraint price_records_collection_item_id_fkey foreign key (collection_item_id)
    references app.collection_items (id) on delete restrict;
create index price_records_collection_item_id_idx on app.price_records (collection_item_id);

-- ───────────────────────────── 상태 규칙 ─────────────────────────────

-- 수집 상태 전이(T11 + T13):
--   UPLOADING → UPLOADED(슬롯이 모두 VERIFIED) | CANCELLED
--   UPLOADED → PROCESSING
--   PROCESSING → PENDING_REVIEW(후보 1개 이상) | FAILED
-- CANCELLED·PENDING_REVIEW·FAILED는 T13에서 끝이다. 같은 상태로의 UPDATE는 허용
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
  if new.status = 'PENDING_REVIEW'
     and not exists (select 1 from app.collection_items i where i.collection_id = new.id) then
    raise exception 'pending review needs at least one extracted item'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_status_transition';
  end if;
  return new;
end
$$;

-- 처리 열은 상태 전이와 함께만 바뀐다(결과·사유·시각을 나중에 고쳐 쓰지 못하게)
create function app.collections_extraction_columns()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if new.status is not distinct from old.status and (
    new.processing_started_at, new.processed_at, new.failure_reason, new.extraction_model,
    new.extracted_store_name, new.extracted_observed_at, new.extracted_promotion_start,
    new.extracted_promotion_end
  ) is distinct from (
    old.processing_started_at, old.processed_at, old.failure_reason, old.extraction_model,
    old.extracted_store_name, old.extracted_observed_at, old.extracted_promotion_start,
    old.extracted_promotion_end
  ) then
    raise exception 'extraction columns change only with a status transition'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_extraction_columns';
  end if;
  if old.status = 'PROCESSING' and new.processing_started_at is distinct from old.processing_started_at
  then
    raise exception 'processing_started_at cannot change after processing started'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_extraction_columns';
  end if;
  return new;
end
$$;

create trigger collections_extraction_columns
  before update on app.collections
  for each row execute function app.collections_extraction_columns();

-- T12 규칙 + T13: 가린 본 열은 이미지 VERIFIED·미해제이고 수집이 UPLOADED일 때만 바뀐다. 처리 중
-- (PROCESSING) 이후에는 거부한다(외부 전송이 읽은 가린 본이 바뀌지 않게, contract 5.6.5).
-- 수집 상태를 FOR SHARE로 읽는다: UPLOADED → PROCESSING 전이가 커밋되기 전에 시작한 가린 본 변경도
-- 그 전이의 행 잠금을 기다린 뒤 다시 판정되어(READ COMMITTED 재확인) 거부된다. 반대로 가린 본 변경이
-- 먼저 잠그면 전이가 그 커밋을 기다린다. 그래서 전이 커밋 뒤 관문이 읽는 가린 본은 더 바뀌지 않는다.
-- 잠금은 가린 본 열이 바뀔 때만 잡는다(검증·취소 UPDATE에 잠금을 더하지 않는다).
create or replace function app.collection_images_status_rules()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if tg_op = 'INSERT' then
    if new.status <> 'PENDING' or new.released_at is not null or new.redaction_id is not null then
      raise exception 'new collection image must be pending, unreleased and unredacted'
        using errcode = 'integrity_constraint_violation',
              constraint = 'collection_images_status_rules';
    end if;
    return new;
  end if;
  -- 중복 해제(released_at)는 수집이 CANCELLED일 때만 생기고 되돌리지 않는다
  if new.released_at is distinct from old.released_at and (
    old.released_at is not null
    or not exists (
      select 1 from app.collections c where c.id = new.collection_id and c.status = 'CANCELLED')
  ) then
    raise exception 'released_at follows collection cancellation only'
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
  return new;
end
$$;

revoke all on function app.collections_status_transition() from public;
revoke all on function app.collections_extraction_columns() from public;
revoke all on function app.collection_images_status_rules() from public;

-- ───────────────────────────── 권한·RLS ─────────────────────────────

grant update (
  processing_started_at, processed_at, failure_reason, extraction_model, extracted_store_name,
  extracted_observed_at, extracted_promotion_start, extracted_promotion_end
) on app.collections to app_api;
-- 후보는 만들고 읽기만 한다(수정·삭제 없음. 검수 상태는 T16이 넓힌다)
grant select on app.collection_items to app_api;
grant insert (
  id, collection_id, item_no, product_name, brand, quantity, quantity_unit, pack_count, barcode,
  price_type, sale_price, regular_price, buy_count, free_count, bundle_quantity,
  condition_description, evidence_images, uncertain_fields
) on app.collection_items to app_api;

alter table app.collection_items enable row level security;
create policy app_api_all on app.collection_items for all to app_api using (true) with check (true);
