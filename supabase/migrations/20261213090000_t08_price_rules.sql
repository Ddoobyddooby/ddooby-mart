-- T08 가격 입력·이력 규칙 (2026-12-12 claude-main 공통 계약·보완 1·2, 사용자 결정 "같은 관측일 같은 내용은 중복").
-- T04의 가격 이력 트리거(불변·정정·철회)는 그대로 쓴다. 이 파일은 그 위에 정규형·조건·중복 규칙과
-- 기간 확정(행사 대체) 열만 더한다. 근거와 확인 쿼리는 docs/db/schema.md "가격 규칙 (T08)".

-- ───────────────────────────── 기존 행 정규화 ─────────────────────────────
-- 출처 라벨·행사 제목/설명은 T07 텍스트 규칙(app.clean_text)으로 고친다(값이 바뀌는 행만).
-- 가격 기록의 철회 사유는 고칠 수 없다(철회된 행은 최종, T04 price_records_revoked_is_final) → 위반이면 실패.
update app.price_sources set label = coalesce(app.clean_text(label), label)
  where label is distinct from coalesce(app.clean_text(label), label);
update app.promotions set title = coalesce(app.clean_text(title), title)
  where title is distinct from coalesce(app.clean_text(title), title);
update app.promotions set description = app.clean_text(description)
  where description is distinct from app.clean_text(description);

-- ───────────────────────────── 출처·행사 텍스트 ─────────────────────────────
alter table app.price_sources
  add constraint price_sources_label_canonical check (app.is_canonical_text(label, 200));

alter table app.promotions
  add constraint promotions_title_canonical check (app.is_canonical_text(title, 200)),
  add constraint promotions_description_canonical
    check (description is null or app.is_canonical_text(description, 1000));

-- ───────────────────────────── 행사 기간 확정(대체) ─────────────────────────────
-- 기간 불명 행사의 기간 확정 = 같은 마트·출처·제목으로 새 행사를 만들고(replaces_id = 기존 행사) 기존 행사는
-- 비활성화한다(T08 보완 2 Q4). confirm_key는 확정 요청의 멱등 키(가격 키와 같은 형식). 한 행사는 한 번만 대체된다.
alter table app.promotions
  add column replaces_id uuid,
  add column confirm_key text,
  add constraint promotions_replaces_id_key unique (replaces_id),
  add constraint promotions_confirm_key_key unique (confirm_key),
  -- 같은 마트의 행사만 대체한다(T04 promotions_id_store_id_key가 복합 FK 대상)
  add constraint promotions_replaces_fkey foreign key (replaces_id, store_id)
    references app.promotions (id, store_id) on delete restrict,
  add constraint promotions_replaces_not_self check (replaces_id <> id),
  add constraint promotions_confirm_key_format
    check (confirm_key ~ '^[A-Za-z0-9._:-]{8,128}$'),
  -- 확정으로 만든 행사만 두 값을 함께 갖고, 기간도 둘 다 있어야 한다
  add constraint promotions_confirm_pair check (
    (replaces_id is null and confirm_key is null)
    or (replaces_id is not null and confirm_key is not null
        and valid_from is not null and valid_until is not null));
comment on column app.promotions.replaces_id is
  '기간 확정으로 대체한 기존 행사(같은 마트). 기존 행사는 비활성화된다 (T08)';
comment on column app.promotions.confirm_key is
  '기간 확정 요청의 멱등 키. 같은 키 재요청은 이 행사를 돌려준다 (T08)';

-- 대체 관계·키는 만든 뒤 바꾸지 않는다(app_api에는 이 열의 UPDATE 권한도 없다)
drop trigger promotions_immutable_columns on app.promotions;
create trigger promotions_immutable_columns
  before update on app.promotions
  for each row execute function app.reject_column_changes(
    'promotions_immutable_columns', 'store_id', 'source_id', 'valid_from', 'valid_until',
    'replaces_id', 'confirm_key');

-- 대체된 행사는 다시 활성화할 수 없다(리뷰 1차 codex S1-1·claude S2-1). 기간 확정과 재활성화가 겹치면
-- 재활성화 UPDATE는 기간 확정의 행 잠금을 기다린 뒤 실행되고, 이 BEFORE 트리거의 조회는 READ COMMITTED에서
-- 문장마다 새 스냅숏이라 막 커밋된 새 행사(replaces_id)를 본다. 그래서 API가 확인을 건너뛰어도 거부된다.
create function app.promotions_reject_replaced_active()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  newer uuid;
begin
  select p.id into newer from app.promotions p where p.replaces_id = new.id;
  if found then
    raise exception 'promotion % was replaced by %', new.id, newer
      using errcode = 'integrity_constraint_violation',
            constraint = 'promotions_replaced_stays_inactive',
            detail = 'new_promotion_id=' || newer::text;
  end if;
  return new;
end
$$;
comment on function app.promotions_reject_replaced_active() is
  '기간 확정으로 대체된 행사의 활성화 거부 (T08 리뷰 1차)';

create trigger promotions_replaced_stays_inactive
  before update on app.promotions
  for each row when (new.active)
  execute function app.promotions_reject_replaced_active();

-- ───────────────────────────── 가격 기록 ─────────────────────────────
alter table app.price_records
  add constraint price_records_revoke_reason_canonical
    check (revoke_reason is null or app.is_canonical_text(revoke_reason, 500)),
  -- 2020-01-01(KST) 이전 관측은 받지 않는다. 미래 관측(서버 시각 + 5분 초과)은 시각에 따라 바뀌므로 API가 막는다
  add constraint price_records_observed_at_min
    check (observed_at >= timestamptz '2020-01-01 00:00:00+09'),
  -- 하한(1 이상)은 T04 price_records_buy_count_positive·free_count_positive
  add constraint price_records_buy_free_max check (buy_count <= 99 and free_count <= 99),
  add constraint price_records_pack_count_range check (pack_count between 1 and 999),
  -- 상품 내용량과 같은 형식(정수 9자리·소수 3자리, T07)
  add constraint price_records_quantity_range check (quantity < 1000000000),
  -- 조건 허용 키와 값 형식(보완 1-7). 문자열은 T07 텍스트 정규형
  add constraint price_records_conditions_allowed check (
    jsonb_typeof(conditions) <> 'object'
    or ((conditions - array['description', 'card_issuer', 'bundle_quantity', 'purchase_limit'])
          = '{}'::jsonb
        and (not conditions ? 'description'
             or (jsonb_typeof(conditions -> 'description') = 'string'
                 and app.is_canonical_text(conditions ->> 'description', 200)))
        and (not conditions ? 'card_issuer'
             or (jsonb_typeof(conditions -> 'card_issuer') = 'string'
                 and app.is_canonical_text(conditions ->> 'card_issuer', 50)))
        and (not conditions ? 'bundle_quantity'
             or (jsonb_typeof(conditions -> 'bundle_quantity') = 'number'
                 and conditions ->> 'bundle_quantity' ~ '^[0-9]{1,2}$'
                 and (conditions ->> 'bundle_quantity')::int between 2 and 99))
        and (not conditions ? 'purchase_limit'
             or (jsonb_typeof(conditions -> 'purchase_limit') = 'number'
                 and conditions ->> 'purchase_limit' ~ '^[0-9]{1,2}$'
                 and (conditions ->> 'purchase_limit')::int between 1 and 99)))),
  -- 유형별 조건(보완 1-7): description은 MEMBER·CARD 필수·REGULAR 금지, card_issuer는 CARD만,
  -- bundle_quantity는 BULK만이고 BULK에는 필수
  add constraint price_records_conditions_by_type check (
    (price_type not in ('MEMBER', 'CARD') or conditions ? 'description')
    and (price_type <> 'REGULAR' or not conditions ? 'description')
    and (price_type = 'CARD' or not conditions ? 'card_issuer')
    and ((price_type = 'BULK') = (conditions ? 'bundle_quantity'))),
  -- 행사 연결은 PROMOTION만(리뷰 1차 codex S2-2). T04는 PROMOTION → 행사 필수만 막아서 비행사가에 행사가
  -- 붙을 수 있었고, 기간 확정이 그런 행을 행사 가격처럼 정정했다.
  -- 현재 기록(정정·철회되지 않음)에만 적용한다(재리뷰 1 claude-main 결정: 불변 이력 원칙상 정정·철회된 과거
  -- 행은 원래 모양 그대로 둔다). 위반한 현재 기록은 이관 전에 정정하거나 철회한다(schema "T08 이관 전 확인")
  add constraint price_records_promotion_iff_type
    check (superseded_at is not null or revoked_at is not null
           or (price_type = 'PROMOTION') = (promotion_id is not null)),
  -- 현재 기록의 시각은 API가 받는 범위(UTC 2000-01-01 이상, 2100-01-01 미만)여야 한다(재리뷰 1 S2-R3).
  -- 그래야 현재 기록의 값을 그대로 다시 보내는 정정이 통과한다. 범위는 위와 같이 현재 기록만.
  -- 비어 있지 않은 각 끝값마다 하한·상한을 모두 본다(재리뷰 2 codex S1-R2: 한쪽만 있는 기간은
  -- 시작 < 종료가 나머지 범위를 보장하지 않는다)
  add constraint price_records_period_range
    check (superseded_at is not null or revoked_at is not null
           or ((valid_from is null
                or (valid_from >= timestamptz '2000-01-01 00:00:00+00'
                    and valid_from < timestamptz '2100-01-01 00:00:00+00'))
               and (valid_until is null
                or (valid_until >= timestamptz '2000-01-01 00:00:00+00'
                    and valid_until < timestamptz '2100-01-01 00:00:00+00')))),
  -- 관측 시각도 같은 상한(하한은 위 observed_at_min, 모든 행). 미래(지금 + 5분 초과)는 시각에 따라
  -- 바뀌어 CHECK에 둘 수 없으므로 API와 이관 전 확인 7)이 본다
  add constraint price_records_observed_at_max
    check (superseded_at is not null or revoked_at is not null
           or observed_at < timestamptz '2100-01-01 00:00:00+00');

-- 행사도 같은 범위. 행사는 정정 이력이 없고 기간은 불변이므로 "현재" = 활성 행사로 본다. 범위 밖 기간의
-- 활성 행사는 이관 전에 비활성화한다(필요하면 올바른 기간으로 새 행사를 만든다). 비활성 행사를 다시 활성화하는
-- PATCH도 이 제약에 걸린다
alter table app.promotions
  add constraint promotions_period_range
    check (not active
           or ((valid_from is null
                or (valid_from >= timestamptz '2000-01-01 00:00:00+00'
                    and valid_from < timestamptz '2100-01-01 00:00:00+00'))
               and (valid_until is null
                or (valid_until >= timestamptz '2000-01-01 00:00:00+00'
                    and valid_until < timestamptz '2100-01-01 00:00:00+00'))));

-- ───────────────────────────── 같은 관측의 중복 가격 ─────────────────────────────
-- 사용자 결정(2026-12-12): 같은 마트별 상품에 유형·금액·조건·규격·기간이 같은 가격이 같은 관측일(KST)에 다시
-- 들어오면 거부한다. 출처·관측 시분·입력자는 보지 않는다. 철회·정정된 기록은 비교하지 않는다(현재 기록끼리만).
--
-- 고유 인덱스가 아니라 AFTER INSERT 트리거인 이유(보완 2 Q1): 부분 고유 인덱스는 행 삽입 즉시 검사하고 지연할 수
-- 없다. 정정 INSERT는 원본이 아직 현재 기록인 상태에서 들어가므로(원본의 superseded_at은 T04 AFTER 트리거가
-- 나중에 채운다) 출처·시각만 고치는 정정이 원본과 충돌한다. 트리거는 정정 대상(new.supersedes_id)을 비교에서
-- 빼므로 다른 AFTER 트리거와의 실행 순서(이름순)에 기대지 않는다.
--
-- 경합: 마트별 상품 단위 advisory 트랜잭션 잠금을 얻은 뒤 조회한다. READ COMMITTED에서는 문장마다 새 스냅숏이라
-- 동시에 들어온 두 행 중 나중에 잠금을 얻은 쪽이 먼저 커밋된 상대를 반드시 본다(API는 READ COMMITTED만 쓴다).
-- REPEATABLE READ에서는 스냅숏이 고정되어 보장하지 않는다. SERIALIZABLE은 읽기·쓰기 충돌로 40001이 된다.
--
-- 관측일 = (observed_at at time zone interval '+09:00')::date. timezone(interval, timestamptz)는 IMMUTABLE이고
-- 고정 +9시간이다. 한국은 1988년 이후 일광 절약 시간이 없고 2020년 이전 관측은 위 CHECK로 막으므로
-- Asia/Seoul과 같다(시간대 DB 갱신의 영향을 받지 않는다).
create function app.price_records_reject_duplicate_current()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  existing uuid;
begin
  perform pg_catalog.pg_advisory_xact_lock(
    pg_catalog.hashtextextended('price_records:' || new.store_product_id::text, 0));
  select p.id into existing
    from app.price_records p
    where p.store_product_id = new.store_product_id
      and p.id <> new.id
      and p.id is distinct from new.supersedes_id
      and p.revoked_at is null
      and p.superseded_at is null
      and p.price_type = new.price_type
      and p.sale_price = new.sale_price
      and p.regular_price is not distinct from new.regular_price
      and p.promotion_id is not distinct from new.promotion_id
      and p.buy_count is not distinct from new.buy_count
      and p.free_count is not distinct from new.free_count
      and p.quantity = new.quantity
      and p.quantity_unit = new.quantity_unit
      and p.pack_count = new.pack_count
      and p.conditions = new.conditions
      and p.valid_from is not distinct from new.valid_from
      and p.valid_until is not distinct from new.valid_until
      and (p.observed_at at time zone interval '+09:00')::date
          = (new.observed_at at time zone interval '+09:00')::date
    order by p.published_at, p.id
    limit 1;
  if found then
    raise exception 'same price was already observed on the same day'
      using errcode = 'unique_violation',
            constraint = 'price_records_duplicate_current',
            detail = 'existing_price_id=' || existing::text;
  end if;
  return null;
end
$$;
comment on function app.price_records_reject_duplicate_current() is
  '같은 관측일(KST)·같은 내용의 현재 가격 중복 거부. 근거는 docs/db/schema.md "가격 규칙 (T08)"';

create trigger price_records_duplicate_current
  after insert on app.price_records
  for each row execute function app.price_records_reject_duplicate_current();

-- 같은 판정을 쓰는 인덱스(조회용, 고유 아님)
create index price_records_current_observed_day_idx
  on app.price_records (store_product_id, ((observed_at at time zone interval '+09:00')::date))
  where revoked_at is null and superseded_at is null;

-- 기존 행 확인: 현재 기록 중 같은 관측일 같은 내용이 둘 이상이면 이름 붙은 오류로 실패한다(합치지 않는다)
do $$
declare
  bad bigint;
begin
  select pg_catalog.count(*) into bad from (
    select 1
      from app.price_records
      where revoked_at is null and superseded_at is null
      group by store_product_id, price_type, sale_price, regular_price, promotion_id, buy_count,
        free_count, quantity, quantity_unit, pack_count, conditions, valid_from, valid_until,
        (observed_at at time zone interval '+09:00')::date
      having pg_catalog.count(*) > 1) d;
  if bad > 0 then
    raise exception '% groups of existing current prices are duplicates of each other', bad
      using errcode = 'unique_violation',
            constraint = 'price_records_duplicate_current',
            hint = 'docs/db/schema.md "T08 이관 전 확인"';
  end if;
end
$$;

revoke all on function app.price_records_reject_duplicate_current() from public;
revoke all on function app.promotions_reject_replaced_active() from public;
