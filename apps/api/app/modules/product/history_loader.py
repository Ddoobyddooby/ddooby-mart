"""5.20 공개 조회. 기간 안 기록과 그보다 앞선 기록의 마지막 시각을 한 문장(한 스냅숏)으로 읽는다."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from app.db.connection import Conn
from app.modules.comparison.loader import product_from_row, record_from_row
from app.modules.comparison.model import PriceRecord, ProductInfo

# 이력에 싣는 기록의 조건. records와 latest_before가 함께 쓴다(5.20 "같은 조건").
# 활성 매핑·마트·지역·상품은 maps가 거른다. 비활성(대체 포함) 행사는 빼고 기간 모름은 싣는다
_ELIGIBLE = """
         pr.store_product_id = m.id and pr.store_id = m.store_id
         and pr.superseded_at is null and pr.revoked_at is null
         and pr.observed_at <= %(observed_max)s
         and (pr.valid_from is null or pr.valid_from <= %(now)s)
         and (pr.price_type <> 'PROMOTION'
              or (pm.active and (pm.valid_from is null or pm.valid_from <= %(now)s)))
"""

# picked: 최근 limit건과, 그 마지막 기록의 KST 날짜를 채우는 기록(on_chart는 자르기 전에 정한다).
# KST 하루는 24시간이므로 마지막 기록에서 24시간 앞까지 읽으면 그날이 모두 들어온다. 날짜 계산은
# Python이 한다. interval '24 hours'는 절대 시간이라 세션 시간대와 무관하다('1 day'는 아니다).
# 통계가 나쁠 때 가격 전체를 매핑마다 되풀이해 읽지 않게 LATERAL 안에 OFFSET 0을 둔다(5.17과 같음)
_QUERY = f"""
with prod as (
  select p.id, p.group_id, p.product_type, true as active,
         null as brand_key, null as origin_key, null as grade_key, null as variety_key,
         null as storage,
         p.quantity::text as quantity, p.quantity_unit, p.pack_count,
         coalesce(p.base_quantity, c.base_quantity)::text as base_quantity,
         coalesce(p.base_unit, c.base_unit) as base_unit
    from app.products p
    join app.product_groups g on g.id = p.group_id and g.active
    join app.categories c on c.id = g.category_id and c.active
   where p.id = %(product_id)s and p.active
), maps as (
  select sp.id, sp.store_id, s.name as store_name
    from prod
    join app.store_products sp on sp.product_id = prod.id and sp.active
    join app.stores s on s.id = sp.store_id and s.active and s.region_id = %(region_id)s
    join app.regions r on r.id = s.region_id and r.active
), found as materialized (
  select x.id, x.observed_at, m.store_name
    from maps m
   cross join lateral (
     select pr.id, pr.observed_at
       from app.price_records pr
       left join app.promotions pm on pm.id = pr.promotion_id
      where {_ELIGIBLE}
        and pr.observed_at >= %(since)s and pr.observed_at < %(until)s
     offset 0
   ) x
), picked as materialized (
  select id, store_name
    from found
   where observed_at >= coalesce(
     (select observed_at from found order by observed_at desc, id offset %(limit)s - 1 limit 1)
       - interval '24 hours',
     '-infinity')
), recs as (
  select pr.id, pr.store_id, %(product_id)s::uuid as product_id, true as mapping_active,
         pr.price_type, pr.sale_price, pr.regular_price,
         pr.quantity::text as quantity, pr.quantity_unit, pr.pack_count,
         pr.buy_count, pr.free_count, pr.conditions,
         pr.observed_at, pr.valid_from, pr.valid_until,
         false as superseded, false as revoked,
         pm.id as promotion_id, pm.active as promotion_active,
         pm.valid_from as promotion_valid_from, pm.valid_until as promotion_valid_until,
         picked.store_name, ps.source_type
    from picked
   cross join lateral (select * from app.price_records where id = picked.id offset 0) pr
    join app.price_sources ps on ps.id = pr.source_id
    left join app.promotions pm on pm.id = pr.promotion_id
)
select (select row_to_json(prod) from prod) as product,
       (select json_agg(recs) from recs) as records,
       (select count(*) from found) as total,
       (select max(x.observed_at)
          from maps m
         cross join lateral (
           select pr.observed_at
             from app.price_records pr
             left join app.promotions pm on pm.id = pr.promotion_id
            where {_ELIGIBLE}
              and pr.observed_at < %(since)s
            order by pr.observed_at desc
            limit 1
         ) x) as latest_before
"""


@dataclass(frozen=True)
class HistoryInput:
    product: ProductInfo
    # 최근 limit건 + 그 마지막 날을 채우는 기록. 순서 없음
    records: tuple[PriceRecord, ...]
    stores: dict[UUID, str]
    sources: dict[UUID, str]
    total: int  # 기간 안 전체 건수
    latest_before: datetime | None


def load_history(
    conn: Conn,
    product_id: UUID,
    region_id: UUID,
    *,
    now: datetime,
    observed_max: datetime,
    since: datetime,
    until: datetime,
    limit: int,
) -> HistoryInput | None:
    """없거나 비활성인 상품이면 None. 시각은 모두 시간대가 있어야 하고 [since, until)만 읽는다."""
    row = conn.execute(
        _QUERY,
        dict(
            product_id=product_id,
            region_id=region_id,
            now=now,
            observed_max=observed_max,
            since=since,
            until=until,
            limit=limit,
        ),
    ).fetchone()
    assert row is not None
    if row["product"] is None:
        return None
    records: list[dict[str, Any]] = row["records"] or []
    return HistoryInput(
        product=product_from_row(row["product"]),
        records=tuple(map(record_from_row, records)),
        stores={UUID(r["store_id"]): r["store_name"] for r in records},
        sources={UUID(r["id"]): r["source_type"] for r in records},
        total=row["total"],
        latest_before=row["latest_before"],
    )
