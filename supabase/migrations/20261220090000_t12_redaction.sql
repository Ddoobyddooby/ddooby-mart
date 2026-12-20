-- T12 영수증 가리기: 이미지마다 가린 본(검은 상자로 가린 사본) 열 (docs/db/schema.md 5.2절, docs/api/contract.md 5.6절)
--
-- * 가린 본 1개 = 이미지 1행의 열 묶음(최신 1개만). 7열은 전부 있거나 전부 없다
-- * 가린 본은 이미지 VERIFIED·미해제이고 수집 UPLOADED일 때만 바뀐다. T13이 상태를 넓힐 때 같이 정한다
-- * 객체(redacted/…)는 API가 Storage에 둔다. 이 migration은 객체를 만들거나 지우지 않는다

alter table app.collection_images
  add column redaction_id uuid,
  add column redaction_path text,
  add column redaction_boxes jsonb,
  add column redaction_no_pii boolean,
  add column redaction_sha256 text,
  add column redacted_at timestamptz,
  add column redacted_by uuid,
  add constraint collection_images_redacted_by_fkey foreign key (redacted_by)
    references app.admin_users (id) on delete restrict,
  -- 일부만 채워 "가렸다고 표시만" 하는 상태를 막는다
  add constraint collection_images_redaction_all_or_none check (
    (redaction_id is null) = (redaction_path is null)
    and (redaction_id is null) = (redaction_boxes is null)
    and (redaction_id is null) = (redaction_no_pii is null)
    and (redaction_id is null) = (redaction_sha256 is null)
    and (redaction_id is null) = (redacted_at is null)
    and (redaction_id is null) = (redacted_by is null)),
  add constraint collection_images_redaction_path_format check (
    redaction_path is null
    or redaction_path = 'redacted/' || collection_id || '/' || id || '/' || redaction_id || '.jpg'),
  add constraint collection_images_redaction_sha256_format check (
    redaction_sha256 is null or redaction_sha256 ~ '^[0-9a-f]{64}$'),
  -- 배열 0~50개, 요소는 {x, y, width, height} 숫자만(다른 키 없음). display 기준 0~1 정규화:
  -- x·y는 [0, 1), width·height > 0, 합은 1 + 1e-9 이하(API와 같은 부동소수 여유).
  -- lax 모드에서 키가 없거나 타입이 다르면 비교가 거짓이 되어 위반으로 잡힌다. lax는 원소가 배열이면
  -- 풀어서 검사하므로([[상자]]·[[]] 통과) 원소가 모두 객체인지를 strict로 따로 본다(T12 리뷰 S2-3)
  add constraint collection_images_redaction_boxes_shape check (
    redaction_boxes is null or (
      jsonb_typeof(redaction_boxes) = 'array'
      and jsonb_array_length(redaction_boxes) <= 50
      and not jsonb_path_exists(redaction_boxes, 'strict $[*] ? (@.type() != "object")')
      and not jsonb_path_exists(redaction_boxes,
        'lax $[*] ? (!(@.type() == "object"
          && !exists(@.keyvalue() ? (@.key != "x" && @.key != "y" && @.key != "width" && @.key != "height"))
          && @.x.type() == "number" && @.y.type() == "number"
          && @.width.type() == "number" && @.height.type() == "number"
          && @.x >= 0 && @.y >= 0 && @.x < 1 && @.y < 1 && @.width > 0 && @.height > 0
          && @.x + @.width <= 1.000000001 && @.y + @.height <= 1.000000001))'))),
  -- 상자 0개 ⇔ "개인정보 없음 확인"
  add constraint collection_images_redaction_no_pii_consistent check (
    redaction_boxes is null
    or redaction_no_pii = (jsonb_array_length(redaction_boxes) = 0));

comment on column app.collection_images.redaction_id is
  '현재 가린 본 id(경로 일부, 가릴 때마다 새 값). 화면의 base_redaction_id와 잠금 안에서 대조한다 (T12)';
comment on column app.collection_images.redaction_sha256 is
  '가린 본 바이트의 sha256. 외부(AI) 전송 전에 다시 계산해 대조한다 (T12)';

-- FK 참조 검사용(test_every_foreign_key_has_leading_index)
create index collection_images_redacted_by_idx on app.collection_images (redacted_by);

-- ───────────────────────────── 상태 규칙 ─────────────────────────────

-- T11 규칙 + 가린 본: 새 슬롯은 가린 본이 없다. 가린 본 열은 이미지 VERIFIED·미해제이고 수집이
-- UPLOADED일 때만 바뀐다(설정·교체·해제 모두). T13이 UPLOADED 뒤 상태를 더할 때 허용 상태를 같이 정한다.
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
  ) and (
    new.status <> 'VERIFIED'
    or new.released_at is not null
    or not exists (
      select 1 from app.collections c where c.id = new.collection_id and c.status = 'UPLOADED')
  ) then
    raise exception 'redaction changes only on verified images of uploaded collections'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collection_images_status_rules';
  end if;
  return new;
end
$$;

revoke all on function app.collection_images_status_rules() from public;

-- ───────────────────────────── 권한 ─────────────────────────────

grant update (
  redaction_id, redaction_path, redaction_boxes, redaction_no_pii, redaction_sha256, redacted_at,
  redacted_by
) on app.collection_images to app_api;
