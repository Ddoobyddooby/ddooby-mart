"""비교 계산 입력을 DB에서 읽는다(T09 계약 3절, 읽기 전용).

- **한 SQL 문장**으로 읽는다. 문장 하나는 어느 격리 수준에서든 한 스냅숏이므로, 읽는 도중 커밋된
  정정·기준량 변경·행사 확정이 반쯤 섞이지 않는다(트랜잭션 격리 수준을 바꿀 필요가 없어 요청 단위
  트랜잭션 안에서도 그대로 쓴다)
- 쓰기·행 잠금 없음. `app_api`의 기존 SELECT 권한만 쓴다(migration·새 객체 없음)
- 범위(보완 3-6): 기준 상품과 같은 상품군의 상품 전부, 요청 지역 마트의 마트별 상품에 붙은 가격 중
  **정정 체인 최신본**(`superseded_at IS NULL`, 철회된 최신본 포함). 실효 비활성 매핑의 기록도
  넘겨 제외 사유를 만든다. 다른 지역 마트·다른 상품군은 읽지 않는다
- 텍스트 키는 T07 `app.product_text_key`(DB와 같은 정규화)
"""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from app.modules.comparison.model import (
    ComparisonInput,
    PriceRecord,
    PriceType,
    ProductInfo,
    PromotionInfo,
)

_QUERY = """
with base as (
  select p.group_id from app.products p where p.id = %(product_id)s
), prods as (
  select p.id, p.group_id, p.product_type,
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
), recs as (
  select pr.id, pr.store_id, sp.product_id,
         (sp.active and s.active and r.active and pp.active) as mapping_active,
         pr.price_type, pr.sale_price, pr.regular_price,
         pr.quantity::text as quantity, pr.quantity_unit, pr.pack_count,
         pr.buy_count, pr.free_count, pr.conditions,
         pr.observed_at, pr.valid_from, pr.valid_until,
         pr.superseded_at is not null as superseded, pr.revoked_at is not null as revoked,
         pm.id as promotion_id, pm.active as promotion_active,
         pm.valid_from as promotion_valid_from, pm.valid_until as promotion_valid_until
    from prods pp
    join app.store_products sp on sp.product_id = pp.id
    join app.stores s on s.id = sp.store_id and s.region_id = %(region_id)s
    join app.regions r on r.id = s.region_id
    join app.price_records pr on pr.store_product_id = sp.id and pr.superseded_at is null
    left join app.promotions pm on pm.id = pr.promotion_id
)
select exists (select 1 from base) as found,
       (select coalesce(json_agg(prods order by prods.id), '[]'::json) from prods) as products,
       (select coalesce(json_agg(recs order by recs.id), '[]'::json) from recs) as records
"""


def _ts(value: Any) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def _dec(value: Any) -> Decimal | None:
    return None if value is None else Decimal(value)


def _product(row: dict[str, Any]) -> ProductInfo:
    base_quantity = _dec(row["base_quantity"])
    assert base_quantity is not None
    return ProductInfo(
        id=UUID(row["id"]),
        group_id=UUID(row["group_id"]),
        product_type=row["product_type"],
        active=row["active"],
        brand_key=row["brand_key"],
        origin_key=row["origin_key"],
        grade_key=row["grade_key"],
        variety_key=row["variety_key"],
        storage=row["storage"],
        quantity=_dec(row["quantity"]),
        quantity_unit=row["quantity_unit"],
        pack_count=row["pack_count"],
        base_quantity=base_quantity,
        base_unit=row["base_unit"],
    )


def _record(row: dict[str, Any]) -> PriceRecord:
    conditions: dict[str, Any] = row["conditions"] or {}
    observed_at = _ts(row["observed_at"])
    assert observed_at is not None
    promotion = (
        None
        if row["promotion_id"] is None
        else PromotionInfo(
            id=UUID(row["promotion_id"]),
            active=row["promotion_active"],
            valid_from=_ts(row["promotion_valid_from"]),
            valid_until=_ts(row["promotion_valid_until"]),
        )
    )
    return PriceRecord(
        id=UUID(row["id"]),
        store_id=UUID(row["store_id"]),
        product_id=UUID(row["product_id"]),
        mapping_active=row["mapping_active"],
        price_type=PriceType(row["price_type"]),
        sale_price=row["sale_price"],
        regular_price=row["regular_price"],
        quantity=_dec(row["quantity"]),
        quantity_unit=row["quantity_unit"],
        pack_count=row["pack_count"],
        buy_count=row["buy_count"],
        free_count=row["free_count"],
        bundle_quantity=conditions.get("bundle_quantity"),
        conditions=tuple(sorted(conditions.items())),
        observed_at=observed_at,
        valid_from=_ts(row["valid_from"]),
        valid_until=_ts(row["valid_until"]),
        superseded=row["superseded"],
        revoked=row["revoked"],
        promotion=promotion,
    )


def load_comparison_input(
    conn: psycopg.Connection[Any], product_id: UUID, region_id: UUID
) -> ComparisonInput | None:
    """기준 상품이 없으면 None. 지역이 없거나 마트가 없으면 기록이 빈 입력."""
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(_QUERY, {"product_id": product_id, "region_id": region_id}).fetchone()
    assert row is not None
    if not row["found"]:
        return None
    return ComparisonInput(
        base_product_id=product_id,
        products=tuple(_product(p) for p in row["products"]),
        records=tuple(_record(r) for r in row["records"]),
    )
