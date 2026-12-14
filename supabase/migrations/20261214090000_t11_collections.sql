-- T11 수집 이미지 업로드: 수집·이미지 슬롯 표와 비공개 버킷 (docs/db/schema.md 5.1절, docs/api/contract.md 5.5절)
--
-- * 수집 1건 = 이미지 1~10장. 이미지는 브라우저가 서명 URL로 Storage에 직접 올리고 API가 하나씩 검증한다
-- * Storage와 DB는 한 트랜잭션이 아니다. 실패 순서별 잔여물과 청소 담당은 contract 5.5.5절
-- * 행은 지우지 않는다(취소도 상태로 남긴다). 상태 CHECK는 T13·T14가 새 migration에서 넓힌다

-- ───────────────────────────── 수집 ─────────────────────────────

create table app.collections (
  id uuid not null default gen_random_uuid(),
  collection_type text not null,
  store_id uuid not null,
  status text not null default 'UPLOADING',
  image_count smallint not null,
  idempotency_key text not null,
  created_by uuid not null,
  uploaded_at timestamptz,
  cancelled_at timestamptz,
  cancelled_by uuid,
  review_completed_at timestamptz,
  originals_delete_after timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint collections_pkey primary key (id),
  constraint collections_store_id_fkey foreign key (store_id)
    references app.stores (id) on delete restrict,
  constraint collections_created_by_fkey foreign key (created_by)
    references app.admin_users (id) on delete restrict,
  constraint collections_cancelled_by_fkey foreign key (cancelled_by)
    references app.admin_users (id) on delete restrict,
  constraint collections_idempotency_key_key unique (idempotency_key),
  constraint collections_type_known check (collection_type in ('FLYER', 'RECEIPT', 'PRICE_TAG')),
  constraint collections_status_known check (status in ('UPLOADING', 'UPLOADED', 'CANCELLED')),
  constraint collections_image_count_range check (image_count between 1 and 10),
  constraint collections_idempotency_key_format
    check (idempotency_key ~ '^[A-Za-z0-9._:-]{8,128}$'),
  -- 업로드를 마친 수집(그 뒤 상태 포함)은 확정 시각이 있다. 업로드 중·취소면 없을 수 있다
  constraint collections_uploaded_consistent check (
    status in ('UPLOADING', 'CANCELLED') or uploaded_at is not null),
  constraint collections_cancelled_consistent check (
    (status = 'CANCELLED') = (cancelled_at is not null)
    and (cancelled_at is null) = (cancelled_by is null)),
  -- 보관 판단(T14): 검수 완료 + 30일. 두 열은 함께 쓴다(T16·T17)
  constraint collections_retention_consistent check (
    (review_completed_at is null) = (originals_delete_after is null)
    and (originals_delete_after is null or originals_delete_after > review_completed_at))
);
comment on table app.collections is '관리자 수집 1건(전단지·영수증·가격표 이미지 1~10장, T11)';
comment on column app.collections.originals_delete_after is
  '원본·보기용 파생본 삭제 기한 = 검수 완료 + 30일(30 × 24시간). 실행은 T14';

create index collections_created_idx on app.collections (created_at desc, id desc);
create index collections_store_created_idx on app.collections (store_id, created_at desc, id desc);
-- FK 참조 검사용(관리자 비활성·삭제 시 표 전체를 훑지 않게, test_every_foreign_key_has_leading_index)
create index collections_created_by_idx on app.collections (created_by);
create index collections_cancelled_by_idx on app.collections (cancelled_by);

create trigger collections_touch_updated_at before update on app.collections
  for each row execute function app.touch_updated_at();

create trigger collections_immutable_columns
  before update on app.collections
  for each row execute function app.reject_column_changes(
    'collections_immutable_columns',
    'collection_type', 'store_id', 'image_count', 'idempotency_key', 'created_by');

-- ───────────────────────────── 이미지 슬롯 ─────────────────────────────

create table app.collection_images (
  id uuid not null default gen_random_uuid(),
  collection_id uuid not null,
  position smallint not null,
  status text not null default 'PENDING',
  upload_id uuid not null default gen_random_uuid(),
  original_path text not null,
  display_path text,
  format text,
  byte_size integer,
  sha256 text,
  width integer,
  height integer,
  verified_at timestamptz,
  last_rejection text,
  released_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint collection_images_pkey primary key (id),
  constraint collection_images_collection_id_fkey foreign key (collection_id)
    references app.collections (id) on delete restrict,
  constraint collection_images_position_key unique (collection_id, position),
  constraint collection_images_position_range check (position between 1 and 10),
  constraint collection_images_status_known check (status in ('PENDING', 'VERIFIED')),
  -- 경로는 수집·이미지·업로드 시도 id로 정해진다(원래 파일 이름을 넣지 않는다)
  constraint collection_images_original_path_format check (
    original_path = 'originals/' || collection_id || '/' || id || '/' || upload_id),
  constraint collection_images_display_path_format check (
    display_path is null
    or display_path = 'display/' || collection_id || '/' || id || '/' || upload_id || '.jpg'),
  constraint collection_images_format_known
    check (format is null or format in ('JPEG', 'PNG', 'WEBP', 'HEIC')),
  constraint collection_images_byte_size_range
    check (byte_size is null or byte_size between 1 and 15728640),
  constraint collection_images_sha256_format check (sha256 is null or sha256 ~ '^[0-9a-f]{64}$'),
  -- 둘 다 없거나 둘 다 있다. 한쪽만 NULL이면 범위 식이 UNKNOWN이 되어 통과하므로 따로 막는다
  constraint collection_images_pixels_range check (
    (width is null) = (height is null)
    and (width is null or (width > 0 and height > 0 and width::bigint * height <= 50000000))),
  constraint collection_images_last_rejection_known check (
    last_rejection is null or last_rejection in (
      'file_too_large', 'too_many_pixels', 'unsupported_format', 'animated', 'undecodable',
      'duplicate_image')),
  -- 검증을 마친 이미지만 검증 결과가 있고, 검증 결과는 모두 함께 있다
  constraint collection_images_verified_consistent check (
    (status = 'VERIFIED') = (format is not null)
    and (status = 'VERIFIED') = (byte_size is not null)
    and (status = 'VERIFIED') = (sha256 is not null)
    and (status = 'VERIFIED') = (width is not null)
    and (status = 'VERIFIED') = (height is not null)
    and (status = 'VERIFIED') = (display_path is not null)
    and (status = 'VERIFIED') = (verified_at is not null))
);
comment on table app.collection_images is '수집의 이미지 슬롯. 생성 때 image_count개를 만든다 (T11)';
comment on column app.collection_images.upload_id is
  '현재 업로드 시도. 검증에서 거부되면 새 값으로 바꾸고 옛 경로 객체는 지운다';
comment on column app.collection_images.released_at is
  '수집 취소 시각. 있으면 sha256 중복 판정에서 빠진다. 수집이 CANCELLED로 바뀔 때 트리거가 채운다';

-- 같은 이미지(바이트)는 취소되지 않은 수집에 한 번만(같은 수집 안 포함). 동시 검증 경합도 여기서 막힌다
create unique index collection_images_sha256_key on app.collection_images (sha256)
  where sha256 is not null and released_at is null;

create trigger collection_images_touch_updated_at before update on app.collection_images
  for each row execute function app.touch_updated_at();

create trigger collection_images_immutable_columns
  before update on app.collection_images
  for each row execute function app.reject_column_changes(
    'collection_images_immutable_columns', 'collection_id', 'position');

-- ───────────────────────────── 상태 규칙 ─────────────────────────────

-- 수집 상태 전이: UPLOADING → UPLOADED | CANCELLED. CANCELLED는 끝. 같은 상태로의 UPDATE는 허용.
-- UPLOADED로 바꾸려면 슬롯이 image_count개이고 모두 VERIFIED여야 한다(API가 먼저 판정한다).
create function app.collections_status_transition()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if new.status is not distinct from old.status then
    return new;
  end if;
  if old.status <> 'UPLOADING' then
    raise exception 'collection status cannot change from %', old.status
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
  return new;
end
$$;

create trigger collections_status_transition
  before update of status on app.collections
  for each row execute function app.collections_status_transition();

-- 취소 전이와 중복 해제는 한 규칙: 수집이 CANCELLED가 되면 같은 트랜잭션에서 모든 이미지를 해제한다
create function app.collections_release_images()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  update app.collection_images set released_at = now()
   where collection_id = new.id and released_at is null;
  return null;
end
$$;

create trigger collections_release_images
  after update of status on app.collections
  for each row
  when (new.status = 'CANCELLED' and old.status is distinct from 'CANCELLED')
  execute function app.collections_release_images();

-- 이미지: 새 슬롯은 PENDING·미해제. PENDING → VERIFIED는 수집이 업로드 중일 때만.
-- VERIFIED가 된 검증 결과는 바꾸지 않는다(released_at만 바뀔 수 있다). released_at은 수집 취소
-- 때만 채워지고 되돌리지 않는다. 보관 기한 삭제 표시는 T14가 넓힌다.
create function app.collection_images_status_rules()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if tg_op = 'INSERT' then
    if new.status <> 'PENDING' or new.released_at is not null then
      raise exception 'new collection image must be pending and unreleased'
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
  return new;
end
$$;

create trigger collection_images_status_rules
  before insert or update on app.collection_images
  for each row execute function app.collection_images_status_rules();

revoke all on function app.collections_status_transition() from public;
revoke all on function app.collection_images_status_rules() from public;
revoke all on function app.collections_release_images() from public;

-- ───────────────────────────── 권한·RLS ─────────────────────────────

grant select, insert on app.collections to app_api;
grant update (status, uploaded_at, cancelled_at, cancelled_by) on app.collections to app_api;
grant select, insert on app.collection_images to app_api;
grant update (
  status, upload_id, original_path, display_path, format, byte_size, sha256, width, height,
  verified_at, last_rejection, released_at
) on app.collection_images to app_api;

alter table app.collections enable row level security;
alter table app.collection_images enable row level security;
create policy app_api_all on app.collections for all to app_api using (true) with check (true);
create policy app_api_all on app.collection_images for all to app_api
  using (true) with check (true);

-- ───────────────────────────── Storage 버킷 ─────────────────────────────

-- 비공개 버킷. storage.objects에 이 버킷을 허용하는 정책을 두지 않으므로 anon·authenticated는
-- 읽기·쓰기·목록·서명 발급이 모두 막힌다. API만 서버 비밀 키로 접근한다.
-- 이미 있으면 같은 값으로 맞춘다(공개 버킷으로 남지 않게). 크기 상한은 API 검증과 같은 15MiB.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
  'collection-images', 'collection-images', false, 15728640,
  array['image/jpeg', 'image/png', 'image/webp', 'image/heic', 'image/heif']
)
on conflict (id) do update set
  public = excluded.public,
  file_size_limit = excluded.file_size_limit,
  allowed_mime_types = excluded.allowed_mime_types;
