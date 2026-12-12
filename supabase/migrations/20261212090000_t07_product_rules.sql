-- T07: 상품군·상품·바코드·별칭·마트별 상품 관리 규칙 (docs/db/schema.md, docs/api/contract.md)
-- - 2026-12-12 사용자 결정: 매장 내·쿠폰 바코드 등록 거부, 바코드 없는 상품의 중복 판정(이름·브랜드·규격, 띄어쓰기·
--   대소문자·전각 무시), 상품 유형·규격 불변
-- - 같은 날 claude-main 결정: 원산지·속성(origin·attributes)도 불변, 상품군의 카테고리 불변, 상품은 같은 카테고리
--   안의 상품군으로만 이동, 텍스트 정규형·길이, 속성 키 제한
-- - 실행 역할(app_api)은 열 단위 UPDATE만 받고, 소유자는 트리거로 막는다(T04·T06 방식)
-- - 새 함수는 PUBLIC EXECUTE 회수(T04 전역 기본 권한 + 명시 회수), 필요한 것만 app_api에 준다
-- - T04·T06 migration은 고치지 않는다. 운영 이관 전 확인 쿼리는 docs/db/schema.md "T07 이관 전 확인"

-- ───────────────────────────── 함수 ─────────────────────────────
-- 공백 정리: 공백 문자(API의 Python `\s`와 같은 집합, T06 주석 참조) 연속을 ' ' 한 칸으로 접고 앞뒤 제거.
-- 남는 것이 없으면 NULL. API(app/core/fields.py)가 저장 전에 하는 정리와 같다.
create function app.clean_text(value text)
returns text
language sql
immutable
strict
parallel safe
set search_path = ''
as $$
  select nullif(
    pg_catalog.btrim(
      pg_catalog.regexp_replace(
        value,
        '[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+',
        ' ', 'g'),
      ' '),
    '')
$$;
comment on function app.clean_text(text) is
  '공백 문자 연속 → 공백 1칸, 앞뒤 제거, 빈 문자열은 NULL. API 텍스트 정리와 같은 규칙 (T07)';

-- 정규형 판정: 정리해도 그대로이고 1~max_length자. NULL은 NULL(CHECK에서 통과 → 선택 필드에 그대로 쓴다).
-- 제어·서식 문자(Cc·Cf) 거부는 API 몫이다(T06과 같음).
create function app.is_canonical_text(value text, max_length integer)
returns boolean
language sql
immutable
strict
parallel safe
set search_path = ''
as $$
  -- 공백 문자뿐인 값은 clean_text가 NULL이라 비교도 NULL이 된다. CHECK에서 NULL은 통과이므로 false로 바꾼다
  select pg_catalog.char_length(value) between 1 and max_length
    and coalesce(value = app.clean_text(value), false)
$$;
comment on function app.is_canonical_text(text, integer) is
  '정리된 텍스트(app.clean_text 결과와 같음)이고 1~max_length자인지. NULL은 NULL (T07)';

-- 상품 텍스트 비교 키(T07 리뷰 1·2차, 2026-12-12 사용자 결정 "띄어쓰기 차이는 같은 것"):
--   NFKC → 공백 문자 **모두 제거** → NFKC → lower → NFKC.
-- 마트 이름 키(app.store_name_key, 공백 1칸 유지)와 달리 공백 유무·개수를 무시한다("신라면 멀티팩" = "신라면멀티팩").
-- - 공백을 지운 뒤 다시 NFKC: 공백이 끼어 합성되지 못한 분해형 자모·결합 문자를 다시 합친다
--   ("ᄉ ᅵᆫ라면" = "신라면", 리뷰 2차 codex S1-2). 공백은 어떤 문자와도 합성되지 않으므로 이 순서로 원문이
--   완성형·분해형·호환 문자(NFKC 동치)이거나 어느 자리에 공백이 끼어도 키가 같다
-- - lower 뒤 NFKC: 소문자 변환이 정규형을 깨는 경우를 막는 안전장치(PG 17 pg_c_utf8에서 단일 문자로는 0건 확인)
-- 공백 집합은 API(Python `\s`)와 같은 명시 목록이라 collation과 무관하게 U+001C~001F도 지운다. lower의 대소문자 표는
-- T06과 같이 pg_c_utf8(PostgreSQL 내장 유니코드 표)로 고정한다. 표는 메이저 업그레이드 때만 바뀌므로 IMMUTABLE로 두고
-- 업그레이드 절차(REINDEX)는 docs/db/schema.md "마트 이름 중복 판정"과 같다. 상품군·상품·별칭 키와 관리자 검색(q)에 쓴다
create function app.product_text_key(value text)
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
comment on function app.product_text_key(text) is
  '상품군·상품·별칭 비교 키: NFKC → 공백 문자 모두 제거 → NFKC → lower → NFKC, collation pg_c_utf8 (T07 리뷰 2차)';

-- 매장 내 유통·쿠폰 번호 판정(2026-12-12 사용자 결정). GTIN-14 정규화 값(app.normalize_gtin) 기준이라 원문 길이와
-- 무관하게 같은 gtin은 같은 판정이다. 근거(GS1 General Specifications 26.0 §2.1.11 RCN, §2.1.11.3 Figure 2-1,
-- GS1 Prefix 목록)와 범위 표는 schema.md 5절.
-- - GTIN-8(gtin이 000000으로 시작): 첫 자리 0·2 = RCN-8(회사 내부용, §2.1.11.1)
-- - GTIN-12 부분(2번째 자리가 0)의 U.P.C. Company Prefix(3~8번째 자리)가 001000~007999 = 회사 내부용 RCN-12
--   (LAC·RZSC, §2.1.11.3 "U.P.C. Company Prefixes 000000 and 001000 to 007999 are used in this feature". 000000은
--   gtin이 000000으로 시작해 위 GTIN-8 규칙에서 함께 걸린다. T07 리뷰 1차 codex S1-1)
-- - 그 밖: 2~4자리(GTIN-13의 GS1 Prefix 세 자리. 지시 숫자 1~9인 묶음 코드도 같은 부분)가
--   020~029(지역 내 RCN: 저울 라벨 등), 040~049(회사 내 RCN), 050~059(쿠폰), 200~299(지역 내 RCN),
--   980(환불 영수증), 981~984(공통 통화 쿠폰), 99x(쿠폰)
--   UPC-A(12자리)는 앞에 0이 붙어 number system 2·4·5가 각각 02x·04x·05x로 걸린다
create function app.gtin_is_restricted(gtin text)
returns boolean
language sql
immutable
strict
parallel safe
set search_path = ''
as $$
  select case
    when pg_catalog.substr(gtin, 1, 6) = '000000' then pg_catalog.substr(gtin, 7, 1) in ('0', '2')
    when pg_catalog.substr(gtin, 2, 1) = '0'
      and pg_catalog.substr(gtin, 3, 6) between '001000' and '007999' then true
    else pg_catalog.substr(gtin, 2, 3) ~ '^(02|04|05|2|99)'
      or pg_catalog.substr(gtin, 2, 3) between '980' and '984'
  end
$$;
comment on function app.gtin_is_restricted(text) is
  '매장 내 유통(RCN)·쿠폰 GTIN 범위인지(GTIN-14 정규화 값 기준). 범위 근거는 docs/db/schema.md 5절 (T07)';

revoke all on function app.clean_text(text), app.is_canonical_text(text, integer),
  app.gtin_is_restricted(text), app.product_text_key(text) from public;
-- CHECK·고유 인덱스 식과 검색에 쓰이므로 행을 쓰는 실행 역할에도 준다(T06 store_name_key와 같은 이유)
grant execute on function app.clean_text(text), app.is_canonical_text(text, integer),
  app.gtin_is_restricted(text), app.product_text_key(text) to app_api;

-- ───────────────────────────── 기존 행 정규화 ─────────────────────────────
-- T06과 같이 정규형 제약 전에 기존 행을 API 정리 규칙대로 고친다. 값이 바뀌는 행만 UPDATE한다.
-- 필수 텍스트가 정리 뒤 비면 원문을 두어 아래 정규형 제약이 이름을 달고 실패하게 한다(조용히 지우지 않는다).
-- 선택 텍스트는 정리 뒤 비면 NULL(API에서 공백뿐인 값은 422, 비우기는 null).
-- 이름 키(app.product_text_key)는 공백 문자를 모두 지우고 계산하므로 공백 정규화로 키가 바뀌지 않는다(U+001C~001F
-- 포함). 다만 원래부터 공백 유무만 다른 행(T04에서는 원문 기준이라 들어갈 수 있었다)은 키 고유 인덱스에서 이
-- migration 전체가 실패한다(합치지 않는다). 속성·규격·바코드·단위 위반도 고치지 않고 실패한다.
update app.product_groups set name = coalesce(app.clean_text(name), name)
  where name is distinct from coalesce(app.clean_text(name), name);
update app.products
  set name = coalesce(app.clean_text(name), name),
      brand = app.clean_text(brand),
      manufacturer = app.clean_text(manufacturer),
      origin = app.clean_text(origin)
  where name is distinct from coalesce(app.clean_text(name), name)
     or brand is distinct from app.clean_text(brand)
     or manufacturer is distinct from app.clean_text(manufacturer)
     or origin is distinct from app.clean_text(origin);
update app.product_aliases set alias = coalesce(app.clean_text(alias), alias)
  where alias is distinct from coalesce(app.clean_text(alias), alias);
update app.store_products set store_label = app.clean_text(store_label)
  where store_label is distinct from app.clean_text(store_label);

-- ───────────────────────────── 상품군 ─────────────────────────────
-- 같은 카테고리 안 이름 중복 금지(비활성 포함). 판정 키는 app.product_text_key(공백 유무·개수·대소문자·전각 무시,
-- T07 리뷰 1차 claude-main 결정: 상품군이 "돼지 고기"·"돼지고기"로 갈리면 상품도 갈린다).
-- T04의 원문 UNIQUE를 같은 이름의 키 기반 고유 인덱스로 바꾼다(API 오류 매핑 이름 유지).
alter table app.product_groups drop constraint product_groups_category_id_name_key;
create unique index product_groups_category_id_name_key
  on app.product_groups (category_id, app.product_text_key(name));

alter table app.product_groups
  add constraint product_groups_name_canonical check (app.is_canonical_text(name, 100));

-- 카테고리가 바뀌면 그 군 상품 전체의 기본 기준 단위가 바뀐다
create trigger product_groups_immutable_columns
  before update on app.product_groups
  for each row execute function app.reject_column_changes(
    'product_groups_immutable_columns', 'category_id');

-- ───────────────────────────── 상품 ─────────────────────────────
alter table app.products
  add constraint products_name_canonical check (app.is_canonical_text(name, 200)),
  add constraint products_brand_canonical check (app.is_canonical_text(brand, 100)),
  add constraint products_manufacturer_canonical check (app.is_canonical_text(manufacturer, 100)),
  add constraint products_origin_canonical check (app.is_canonical_text(origin, 100)),
  -- 입수(낱개 수). 총 내용량 = quantity × pack_count
  add constraint products_pack_count_range check (pack_count between 1 and 999),
  -- 개수 단위는 낱개 내용량에 개수를 담는다(계란 30구 = 30 ea × 1). 같은 상품이 30×1과 1×30으로 갈리지 않게
  add constraint products_ea_single_pack check (quantity_unit is distinct from 'ea' or pack_count = 1),
  -- 단·망·팩은 환산할 수 없는 단위라 신선식품만. 공산품은 g·kg·mL·L·ea(모르는 단위는 T04 unit_allowed가 거부)
  add constraint products_fresh_only_units
    check (product_type = 'FRESH' or quantity_unit is null or quantity_unit not in ('bunch', 'net', 'pack')),
  -- 속성: 허용 키만. grade(등급)·variety(품종)는 정리된 문자열 1~50자, storage(보관)는 세 값 중 하나.
  -- 비어 있으면 키를 생략한다(빈 문자열 값 없음). 객체가 아닌 값은 T04 products_attributes_object가 거부한다
  -- (여기서 jsonb 빼기 연산이 스칼라에 실행 오류를 내지 않게 먼저 거른다)
  add constraint products_attributes_allowed check (
    jsonb_typeof(attributes) <> 'object'
    or (attributes - array['grade', 'variety', 'storage']) = '{}'::jsonb
    and (not attributes ? 'grade'
         or (jsonb_typeof(attributes -> 'grade') = 'string'
             and app.is_canonical_text(attributes ->> 'grade', 50)))
    and (not attributes ? 'variety'
         or (jsonb_typeof(attributes -> 'variety') = 'string'
             and app.is_canonical_text(attributes ->> 'variety', 50)))
    and (not attributes ? 'storage'
         or (jsonb_typeof(attributes -> 'storage') = 'string'
             and attributes ->> 'storage' in ('REFRIGERATED', 'FROZEN', 'ROOM_TEMPERATURE'))));

-- 바코드 없는 상품의 중복 판정(2026-12-12 사용자 결정). 같은 상품군 안에서 아래가 모두 같으면 같은 상품이다
-- (비활성 포함, NULL끼리 같은 값).
-- 이름·브랜드·원산지·등급·품종은 app.product_text_key(공백 유무·개수·대소문자·전각 차이 무시), 규격은 kg→g·L→mL 환산
-- 수량과 단위, 입수, 보관 방식. 제조사와 기준 단위 재정의는 넣지 않는다.
-- numeric 비교는 자릿수와 무관하다(1.5 kg → 1500.000 = 1500 g)
create unique index products_identity_key on app.products (
  group_id,
  app.product_text_key(name),
  app.product_text_key(brand),
  (case quantity_unit when 'kg' then quantity * 1000 when 'L' then quantity * 1000 else quantity end),
  (case quantity_unit when 'kg' then 'g' when 'L' then 'mL' else quantity_unit end),
  pack_count,
  app.product_text_key(origin),
  app.product_text_key(attributes ->> 'grade'),
  app.product_text_key(attributes ->> 'variety'),
  (attributes ->> 'storage')
) nulls not distinct;

-- 단위 호환(SPEC F-08 "잘못된 단위 거부")과 상품군 이동 규칙.
-- - 실효 기준 단위 = 상품 base_unit, 없으면 카테고리 base_unit. g·kg 상품은 g, mL·L은 mL, ea는 ea여야 한다.
--   단·망·팩과 수량 없음은 환산할 수 없어 검사하지 않는다(단위가격은 T09가 처리)
-- - 카테고리 base_unit(T06)·상품 단위·base(아래 트리거)·상품군의 카테고리(위 트리거)가 모두 불변이고 상품은 같은
--   카테고리 안에서만 옮기므로, INSERT에서 한 번 보면 이후에도 지켜진다
-- - 상품군 이동은 같은 카테고리 안에서만
-- 트리거 이름 = 올리는 제약 이름(API 오류 매핑 RULES와 테스트가 이 이름으로 맞춘다)
create function app.products_check_unit()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  category_unit text;
  required_unit text;
begin
  select c.base_unit into category_unit
    from app.product_groups g join app.categories c on c.id = g.category_id
    where g.id = new.group_id;
  required_unit := case new.quantity_unit
    when 'g' then 'g' when 'kg' then 'g'
    when 'mL' then 'mL' when 'L' then 'mL'
    when 'ea' then 'ea'
  end;
  -- 상품군이 없으면(category_unit NULL) FK가, 허용되지 않는 기준 단위는 CHECK(products_base_unit_allowed)가
  -- 오류를 낸다. BEFORE 트리거는 CHECK보다 먼저 돌므로 그 경우는 여기서 넘긴다
  if required_unit is not null and category_unit is not null
     and coalesce(new.base_unit, category_unit) in ('g', 'mL', 'ea')
     and required_unit <> coalesce(new.base_unit, category_unit) then
    raise exception 'quantity unit % does not match base unit %',
        new.quantity_unit, coalesce(new.base_unit, category_unit)
      using errcode = 'integrity_constraint_violation',
            constraint = 'products_unit_compatible';
  end if;
  return new;
end
$$;

create function app.products_check_group_move()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  new_category uuid;
  old_category uuid;
begin
  select g.category_id into old_category from app.product_groups g where g.id = old.group_id;
  select g.category_id into new_category from app.product_groups g where g.id = new.group_id;
  -- 대상 상품군이 없으면(new_category NULL) FK가 오류를 낸다
  if new_category is not null and new_category is distinct from old_category then
    raise exception 'product % can move only to a group of the same category', old.id
      using errcode = 'integrity_constraint_violation',
            constraint = 'products_group_same_category';
  end if;
  return new;
end
$$;
revoke all on function app.products_check_unit(), app.products_check_group_move() from public;

create trigger products_unit_compatible
  before insert on app.products
  for each row execute function app.products_check_unit();

create trigger products_group_same_category
  before update of group_id on app.products
  for each row when (new.group_id is distinct from old.group_id)
  execute function app.products_check_group_move();

-- 기존 행 단위 호환(T07 리뷰 1차 codex 추가 관찰): 트리거는 INSERT만 보므로 이관 데이터의 위반을 여기서 확인한다.
-- 고칠 수 없는 값(단위는 불변 규격)이라 정규화하지 않고 이름 붙은 오류로 migration 전체를 실패시킨다(T06 방식).
-- 확인 쿼리는 docs/db/schema.md "T07 이관 전 확인" 3)
do $$
declare
  bad bigint;
begin
  select pg_catalog.count(*) into bad
    from app.products p
    join app.product_groups g on g.id = p.group_id
    join app.categories c on c.id = g.category_id
    where case p.quantity_unit
            when 'g' then 'g' when 'kg' then 'g'
            when 'mL' then 'mL' when 'L' then 'mL'
            when 'ea' then 'ea'
          end <> coalesce(p.base_unit, c.base_unit);
  if bad > 0 then
    raise exception '% existing products have a quantity unit incompatible with their base unit', bad
      using errcode = 'check_violation',
            constraint = 'products_unit_compatible',
            hint = 'docs/db/schema.md "T07 이관 전 확인" 3)';
  end if;
end
$$;

-- 유형·규격·원산지·속성 불변: 바뀌면 이미 붙은 가격이 다른 상품의 가격이 된다(오매칭). 잘못 넣었으면 새 상품을
-- 등록하고 기존 상품을 비활성화한다
create trigger products_immutable_columns
  before update on app.products
  for each row execute function app.reject_column_changes(
    'products_immutable_columns', 'product_type', 'quantity', 'quantity_unit', 'pack_count',
    'base_quantity', 'base_unit', 'origin', 'attributes');

-- ───────────────────────────── 바코드·별칭 ─────────────────────────────
alter table app.product_barcodes
  add constraint product_barcodes_not_restricted check (not app.gtin_is_restricted(gtin));

-- 같은 상품 안 별칭 중복 금지(app.product_text_key 기준). T04 원문 UNIQUE를 같은 이름의 키 기반 고유 인덱스로 바꾼다
alter table app.product_aliases drop constraint product_aliases_product_id_alias_key;
create unique index product_aliases_product_id_alias_key
  on app.product_aliases (product_id, app.product_text_key(alias));
alter table app.product_aliases
  add constraint product_aliases_alias_canonical check (app.is_canonical_text(alias, 200));

-- ───────────────────────────── 마트별 상품 ─────────────────────────────
alter table app.store_products
  add constraint store_products_store_label_canonical
    check (app.is_canonical_text(store_label, 200));

-- ───────────────────────────── 실행 역할 권한 ─────────────────────────────
-- 표 단위 UPDATE → 수정 가능한 열만. 바코드·별칭은 수정 API가 없다(원문을 바꾸는 것은 다른 상품으로의 재연결이라
-- DELETE 후 POST로만 한다)
revoke update on app.product_groups, app.products from app_api;
grant update (name, active) on app.product_groups to app_api;
grant update (name, brand, manufacturer, group_id, active) on app.products to app_api;
revoke update on app.product_barcodes, app.product_aliases from app_api;
