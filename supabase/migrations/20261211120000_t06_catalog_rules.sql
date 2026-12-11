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
