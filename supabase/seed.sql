-- 로컬 개발용 시작 데이터 (T06). `pnpm db:reset`이 migration 뒤에 실행한다. 운영 DB에는 넣지 않는다.
-- - 지역: 기본 지역 지금지구(SPEC F-01). 마트는 넣지 않는다(실데이터는 T30)
-- - 카테고리: SPEC 6절 기준 단위 예시(정육 100g, 쌀 1kg, 계란 1개, 라면 1봉) + 흔한 장보기 품목.
--   단위는 g·mL·ea만(1kg → 1000 g, 1봉 → 1 ea). 목록은 시작값이며 관리자 화면에서 바꾼다
-- - 다시 실행해도 같은 결과(code 기준 on conflict do nothing)
-- - 테스트는 이 데이터에 기대지 않는다(각 테스트가 고유 코드로 자기 데이터를 만든다)

insert into app.regions (code, name) values
  ('dasan-jigeum', '다산동 지금지구')
on conflict (code) do nothing;

insert into app.categories (code, name, base_quantity, base_unit, sort_order) values
  ('meat', '정육', 100, 'g', 10),
  ('vegetables', '채소', 100, 'g', 20),
  ('fruits', '과일', 100, 'g', 30),
  ('rice', '쌀', 1000, 'g', 40),
  ('eggs', '계란', 1, 'ea', 50),
  ('ramen', '라면', 1, 'ea', 60),
  ('milk', '우유', 100, 'mL', 70),
  ('beverages', '음료', 100, 'mL', 80)
on conflict (code) do nothing;
