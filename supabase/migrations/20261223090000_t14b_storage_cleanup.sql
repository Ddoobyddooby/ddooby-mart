-- T14b 저장소 정리: 업로드 만료·보관 기한 삭제 기록 (docs/db/schema.md 5.5절, docs/api/contract.md 5.9절)
--
-- * collections.cancel_reason: 사람이 취소하면 null(취소자 기록), 정리 실행이 UPLOADING 24시간 초과를
--   만료시키면 'expired'(취소자 없음). 해시 해제는 기존 취소 트리거(collections_release_images) 그대로
-- * collection_images.{original,display,redaction}_deleted_at: 보관 기한 삭제가 **확인된** 변형.
--   content는 이 값이 있는 변형만 410(기한만으로 410 하지 않는다). 행·sha256·경로는 그대로 둔다
-- * 이 migration은 객체를 지우지 않는다. 삭제는 API 정리 실행(POST /admin/collections/cleanup)

-- ───────────────────────────── 수집: 만료 취소 ─────────────────────────────

alter table app.collections add column cancel_reason text;
comment on column app.collections.cancel_reason is
  '취소 사유. null = 관리자 취소(cancelled_by 있음), expired = 업로드 24시간 초과 만료(취소자 없음, T14b)';

alter table app.collections
  drop constraint collections_cancelled_consistent,
  add constraint collections_cancel_reason_known check (
    cancel_reason is null or cancel_reason = 'expired'),
  -- CANCELLED ⇔ 취소 시각. 취소면 취소자와 만료 사유 중 정확히 하나
  add constraint collections_cancelled_consistent check (
    (status = 'CANCELLED') = (cancelled_at is not null)
    and (cancelled_at is not null or (cancelled_by is null and cancel_reason is null))
    and (cancelled_at is null or ((cancelled_by is null) = (cancel_reason is not null))));

-- 취소 기록은 취소 전이에서만 생기고 그 뒤 바뀌지 않는다. 만료 사유는 UPLOADING에서만
create function app.collections_cancellation_fixed()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if (new.cancelled_at, new.cancelled_by, new.cancel_reason)
       is not distinct from (old.cancelled_at, old.cancelled_by, old.cancel_reason) then
    return new;
  end if;
  if not (old.status = 'UPLOADING' and new.status = 'CANCELLED') then
    raise exception 'cancellation is recorded only by the cancel transition'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_cancellation_fixed';
  end if;
  return new;
end
$$;

create trigger collections_cancellation_fixed
  before update on app.collections
  for each row execute function app.collections_cancellation_fixed();

-- 만료 대상 조회(status = UPLOADING, created_at 오래된 순)
create index collections_uploading_created_idx on app.collections (created_at, id)
  where status = 'UPLOADING';

-- 보관 기한 조회
create index collections_delete_after_idx on app.collections (originals_delete_after, id)
  where originals_delete_after is not null;

-- ───────────────────────────── 이미지: 보관 기한 삭제 기록 ─────────────────────────────

alter table app.collection_images
  add column original_deleted_at timestamptz,
  add column display_deleted_at timestamptz,
  add column redaction_deleted_at timestamptz;
comment on column app.collection_images.original_deleted_at is
  '보관 기한 뒤 원본 객체 삭제가 확인된 시각(T14b). 있으면 content original = 410';
comment on column app.collection_images.display_deleted_at is
  '보관 기한 뒤 보기용 파생본 삭제가 확인된 시각(T14b). 있으면 content display = 410';
comment on column app.collection_images.redaction_deleted_at is
  '보관 기한 뒤 가린 본 삭제가 확인된 시각(T14b, 영수증은 남기므로 항상 null)';

-- T13 규칙 그대로 + 삭제 기록 3열 규칙(아래 "보관 기한 삭제 기록")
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

revoke all on function app.collections_cancellation_fixed() from public;
revoke all on function app.collection_images_status_rules() from public;

-- ───────────────────────────── 권한 ─────────────────────────────

grant update (cancel_reason) on app.collections to app_api;
grant update (original_deleted_at, display_deleted_at, redaction_deleted_at)
  on app.collection_images to app_api;
