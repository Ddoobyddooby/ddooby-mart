-- T06: 지역·마트·카테고리 관리 규칙
-- - 같은 지역 안 마트 이름 중복 금지(비활성 포함, 2026-12-11 사용자 결정). 정규화 기준은 아래 함수
-- - 식별자(regions.code, categories.code)와 마트의 지역(stores.region_id)은 생성 후 불변
--   (2026-12-11 claude-main 결정). 카테고리 기준 단위(base_unit)도 불변: 단위가 바뀌면 과거 단위가격의
--   의미가 깨진다(같은 날 claude-main 결정). base_quantity는 바꿀 수 있다(영향은 schema.md 7절). 실행 역할은 열 단위 UPDATE만, 소유자는 트리거로 막는다(T04 방식)
-- - 새 객체 권한: 함수는 PUBLIC EXECUTE 회수(T04 전역 기본 권한 + 명시 회수), 새 표 없음

-- 마트 이름 비교 키. 표시 이름은 입력값을 그대로 두고(API가 앞뒤 공백·연속 공백만 정리) 중복 판정만 이 키로 한다.
-- 1. 유니코드 NFKC 정규화: 조합형·완성형 한글, 전각 영숫자(ＯＯ → OO), 특수 공백(U+3000·NBSP → 공백)을 같게
-- 2. 연속 공백(탭·개행 포함) → 공백 1칸  3. 앞뒤 공백 제거(공백을 접은 뒤라 탭·개행도 빠진다)
-- 4. lower()(영문 지점명 "GS The Fresh" 대소문자)
-- 공백을 아예 없애지는 않는다: "OO마트 1호점"과 "OO마트1호점"은 다른 지점일 수 있어 관리자 판단에 맡긴다.
-- collation은 PG17 내장 provider `pg_c_utf8`로 고정한다: DB 기본 collation(ICU·libc)이나 OS·ICU 버전과
-- 무관하게 PostgreSQL에 포함된 유니코드 표로 대소문자·공백을 판정한다(언어별 규칙 없음. 예: 터키어 İ 특례 없음).
-- 유니코드 표는 PostgreSQL 메이저 업그레이드 때만 바뀐다. 절차는 docs/db/schema.md "마트 이름 중복 판정"
create function app.store_name_key(name text)
returns text
language sql
immutable
strict
parallel safe
set search_path = ''
as $$
  select pg_catalog.lower(
    pg_catalog.btrim(
      pg_catalog.regexp_replace(
        normalize(name, nfkc) collate pg_catalog.pg_c_utf8, '\s+', ' ', 'g'),
      ' ')
  )
$$;
comment on function app.store_name_key(text) is
  '마트 이름 중복 판정 키: NFKC → 연속 공백 1칸 → 앞뒤 공백 제거 → lower, collation pg_c_utf8 (T06)';
revoke all on function app.store_name_key(text) from public;
-- 고유 인덱스 식이라 마트를 넣고 이름을 바꾸는 역할(app_api)은 EXECUTE가 있어야 한다.
grant execute on function app.store_name_key(text) to app_api;

-- 비활성 마트도 포함한다. 같은 지점을 다시 쓰려면 새로 만들지 않고 재활성화한다.
create unique index stores_region_name_key on app.stores (region_id, app.store_name_key(name));

-- 기존 행 정규화 (T06 리뷰 5차): T04 데이터가 있는 DB에도 아래 정규형 제약을 걸 수 있게, 제약 전에 API 정리 규칙과
-- 같게 고친다. 이름 = 공백 문자(아래 집합, API의 Python `\s`와 같음) 연속을 ' ' 한 칸으로 접고 앞뒤 제거.
-- 주소 = 앞뒤 공백 문자 제거, 남는 것이 없으면 null(안쪽은 API처럼 그대로). 값이 바뀌는 행만 UPDATE한다.
-- 고유 키(stores_region_name_key): 키 함수가 NFKC 뒤 공백을 접어 계산하므로 정규화해도 대부분 키가 그대로라 새
-- 충돌이 없다. 예외는 U+001C~001F(Python에서는 공백, PG 정규식 `\s`·NFKC에서는 아님): 이 문자가 든 이름이
-- 같은 지역의 다른 이름과 같아지면 고유 인덱스 위반으로 이 migration 전체가 실패한다(조용히 합치지 않는다).
-- 정규화 뒤에도 빈 이름·100자 초과가 남으면 아래 정규형 제약에서 실패한다. 운영 이관 전 확인 쿼리는
-- docs/db/schema.md "이름·주소 정규형"
update app.regions
  set name = pg_catalog.btrim(pg_catalog.regexp_replace(name, '[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+', ' ', 'g'), ' ')
  where name <> pg_catalog.btrim(pg_catalog.regexp_replace(name, '[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+', ' ', 'g'), ' ');
update app.stores
  set name = pg_catalog.btrim(pg_catalog.regexp_replace(name, '[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+', ' ', 'g'), ' ')
  where name <> pg_catalog.btrim(pg_catalog.regexp_replace(name, '[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+', ' ', 'g'), ' ');
update app.categories
  set name = pg_catalog.btrim(pg_catalog.regexp_replace(name, '[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+', ' ', 'g'), ' ')
  where name <> pg_catalog.btrim(pg_catalog.regexp_replace(name, '[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+', ' ', 'g'), ' ');
update app.stores
  set address = nullif(pg_catalog.regexp_replace(address, '^[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+|[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+$', '', 'g'), '')
  where address is distinct from
    nullif(pg_catalog.regexp_replace(address, '^[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+|[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]+$', '', 'g'), '');

-- 이름·주소 정규형 (T06 리뷰 4차, codex S2-R3): DB도 API 정리 결과와 같은 값만 받는다.
-- T04의 *_name_length(btrim 후 1~100자)만으로는 앞뒤 공백을 붙인 원문이 몇 자든 저장돼, 그 원문을 정렬 키로 담는
-- 목록 커서가 상한(1024자)을 넘을 수 있었다. 여기서 원문 길이를 직접 제한해 커서 길이를 데이터로 묶는다.
-- 공백 집합은 API(Python re `\s`, str.isspace())와 정확히 같다: U+0009~000D, U+001C~001F, U+0020, U+0085, U+00A0,
-- U+1680, U+2000~200A, U+2028, U+2029, U+202F, U+205F, U+3000 (tests/db/test_catalog_api.py가 전 집합을 확인)
-- - 이름: 1~100자, 공백은 U+0020 한 칸만(다른 공백 문자 없음), 앞뒤 공백 없음, 연속 공백 없음
-- - 주소: null이거나 1~300자, 앞뒤에 공백 문자 없음(안쪽 연속 공백·개행 판단은 API 몫. API는 안쪽 Cc·Cf도 422)
-- 제어·서식 문자(Cc·Cf) 거부는 API 몫이다(웹·API 같은 규칙). DB가 받는 가장 넓은 문자(제어 문자, JSON 6바이트)로도
-- 커서는 903자다(docs/api/contract.md 4절).
alter table app.regions
  add constraint regions_name_canonical check (
    char_length(name) between 1 and 100
    and name !~ '[\u0009-\u000d\u001c-\u001f\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]'
    and name !~ '^ | $|  ');
alter table app.stores
  add constraint stores_name_canonical check (
    char_length(name) between 1 and 100
    and name !~ '[\u0009-\u000d\u001c-\u001f\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]'
    and name !~ '^ | $|  ');
alter table app.categories
  add constraint categories_name_canonical check (
    char_length(name) between 1 and 100
    and name !~ '[\u0009-\u000d\u001c-\u001f\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]'
    and name !~ '^ | $|  ');
alter table app.stores
  add constraint stores_address_canonical check (
    address is null
    or (char_length(address) between 1 and 300
        and address !~ '^[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]|[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028-\u2029\u202f\u205f\u3000]$'));

-- 식별자 불변
create trigger regions_immutable_columns
  before update on app.regions
  for each row execute function app.reject_column_changes('regions_immutable_columns', 'code');
create trigger stores_immutable_columns
  before update on app.stores
  for each row execute function app.reject_column_changes('stores_immutable_columns', 'region_id');
create trigger categories_immutable_columns
  before update on app.categories
  for each row execute function app.reject_column_changes(
    'categories_immutable_columns', 'code', 'base_unit');

-- 정렬 순서 범위(API도 같은 범위로 422). 기존 기본값 0은 범위 안이다.
alter table app.categories
  add constraint categories_sort_order_range check (sort_order between 0 and 9999);

-- 실행 역할: 표 단위 UPDATE → 열 단위
revoke update on app.regions, app.stores, app.categories from app_api;
grant update (name, active) on app.regions to app_api;
grant update (name, address, active) on app.stores to app_api;
grant update (name, base_quantity, sort_order, active) on app.categories to app_api;
