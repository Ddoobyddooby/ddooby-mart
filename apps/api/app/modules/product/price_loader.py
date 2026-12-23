"""5.17 공개 조회. T09 로더의 상품·기록 어댑터와 동일한 입력을 한 번에 읽는다."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.db.connection import Conn
from app.modules.comparison.engine import STALE_AFTER
from app.modules.comparison.loader import product_from_row, record_from_row
from app.modules.comparison.model import ComparisonInput

# 지난 일반가는 기준 상품의 매핑별로 규격마다 최신 후보만 필요하다.
# 호환성은 엔진이 판정하므로 다른 규격의 최신 기록이 유효한 후보를 가리지 않는다.
# 통계가 비어 있으면 가격 전체를 매핑마다 재탐색할 수 있다. LATERAL 안의 OFFSET 0은
# 하위 쿼리 병합을 막아 매핑·행사·기록 키로 먼저 찾게 한다(T23 S3-1).
_PUBLIC_QUERY = """
with base as (
  select p.group_id from app.products p where p.id = %(product_id)s
), prods as (
  select p.id, p.group_id, p.product_type, p.name, p.brand, p.origin,
         g.name as group_name, c.code as category_code,
         (p.active and g.active and c.active) as active,
         app.product_text_key(p.brand) as brand_key,
         app.product_text_key(p.origin) as origin_key,
         app.product_text_key(p.attributes ->> 'grade') as grade_key,
         app.product_text_key(p.attributes ->> 'variety') as variety_key,
         p.attributes ->> 'storage' as storage,
         p.quantity::text as quantity, p.quantity_unit, p.pack_count,
         coalesce(p.base_quantity, c.base_quantity)::text as base_quantity,
         coalesce(p.base_unit, c.base_unit) as base_unit
    from app.products p
    join app.product_groups g on g.id = p.group_id
    join app.categories c on c.id = g.category_id
   where p.group_id = (select group_id from base)
), maps as (
  select sp.id, sp.store_id, sp.product_id,
         (sp.active and s.active and r.active and pp.active) as mapping_active
    from prods pp
    join app.store_products sp on sp.product_id = pp.id
    join app.stores s on s.id = sp.store_id and s.region_id = %(region_id)s
    join app.regions r on r.id = s.region_id
), picked as materialized (
  select pr.id, m.product_id, m.mapping_active
    from maps m
    join lateral (
      select id, store_id from app.price_records
       where store_product_id = m.id and superseded_at is null and observed_at >= %(since)s
       offset 0
    ) pr on pr.store_id = m.store_id
   where m.mapping_active
  union all
  select pr.id, m.product_id, m.mapping_active
    from maps m
    join app.promotions pm on pm.store_id = m.store_id and pm.active
     and pm.valid_from <= %(now)s and %(now)s < pm.valid_until
    join lateral (
      select id, store_id from app.price_records
       where promotion_id = pm.id and store_product_id = m.id
         and superseded_at is null and price_type = 'PROMOTION' and observed_at < %(since)s
       offset 0
    ) pr on pr.store_id = m.store_id
   where m.mapping_active
  union all
  select past.id, m.product_id, m.mapping_active
    from maps m
    cross join lateral (
      select distinct on (pr.quantity, pr.quantity_unit, pr.pack_count) pr.id
        from app.price_records pr
       where pr.store_product_id = m.id and pr.store_id = m.store_id
         and pr.price_type = 'REGULAR' and pr.observed_at < %(since)s
         and pr.superseded_at is null and pr.revoked_at is null
         and (pr.valid_from is null or pr.valid_from <= %(now)s)
         and (pr.valid_until is null or pr.valid_until > %(now)s)
       order by pr.quantity, pr.quantity_unit, pr.pack_count, pr.observed_at desc, pr.id
    ) past
   where m.mapping_active and m.product_id = %(product_id)s

), recs as (
  select pr.id, pr.store_id, picked.product_id, picked.mapping_active,
         pr.source_id, pr.price_type, pr.sale_price, pr.regular_price,
         pr.quantity::text as quantity, pr.quantity_unit, pr.pack_count,
         pr.buy_count, pr.free_count, pr.conditions,
         pr.observed_at, pr.valid_from, pr.valid_until,
         pr.superseded_at is not null as superseded, pr.revoked_at is not null as revoked,
         pm.id as promotion_id, pm.active as promotion_active,
         pm.valid_from as promotion_valid_from, pm.valid_until as promotion_valid_until
    from picked
    cross join lateral (select * from app.price_records where id = picked.id offset 0) pr
    left join app.promotions pm on pm.id = pr.promotion_id
)
select (select json_agg(p) from prods p where p.active) as products,
       (select json_agg(o) from (
         select recs.*, s.name as store_name, ps.source_type
           from recs join app.stores s on s.id = recs.store_id
           join app.price_sources ps on ps.id = recs.source_id
       ) o) as records
"""


@dataclass(frozen=True)
class PublicInput:
    data: ComparisonInput
    catalog: dict[UUID, dict[str, Any]]
    stores: dict[UUID, str]
    sources: dict[UUID, str]


def load_public(conn: Conn, product_id: UUID, region_id: UUID, now: datetime) -> PublicInput:
    """상품·기록·표시용 이름과 출처를 같은 스냅숏에서 읽는다. 모든 시각은 시간대 필수."""
    if now.utcoffset() is None:
        raise ValueError("now는 시간대가 있는 시각이어야 합니다")
    now = now.astimezone(UTC)
    row = conn.execute(
        _PUBLIC_QUERY,
        dict(product_id=product_id, region_id=region_id, now=now, since=now - STALE_AFTER),
    ).fetchone()
    assert row is not None
    products: list[dict[str, Any]] = row["products"] or []
    records: list[dict[str, Any]] = row["records"] or []
    return PublicInput(
        ComparisonInput(
            product_id, tuple(map(product_from_row, products)), tuple(map(record_from_row, records))
        ),
        {UUID(p["id"]): p for p in products},
        {UUID(r["store_id"]): r["store_name"] for r in records},
        {UUID(r["id"]): r["source_type"] for r in records},
    )
