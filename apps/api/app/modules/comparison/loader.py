"""비교 계산 입력을 DB에서 읽는다(T09 계약 3절, 읽기 전용).

- **한 SQL 문장**으로 읽는다. 문장 하나는 어느 격리 수준에서든 한 스냅숏이므로, 읽는 도중 커밋된
  정정·기준량 변경·행사 확정이 반쯤 섞이지 않는다(트랜잭션 격리 수준을 바꿀 필요가 없어 요청 단위
  트랜잭션 안에서도 그대로 쓴다)
- 쓰기·행 잠금 없음. `app_api`의 기존 SELECT 권한만 쓴다(migration·새 객체 없음)
- 범위(보완 3-6): 기준 상품과 같은 상품군의 상품 전부, 요청 지역 마트의 마트별 상품에 붙은 가격 중
  **정정 체인 최신본**(`superseded_at IS NULL`, 철회된 최신본 포함). 실효 비활성 매핑의 기록도
  넘겨 제외 사유를 만든다. 다른 지역 마트·다른 상품군은 읽지 않는다
- 읽기 창(리뷰 1차 claude S2-1): 통계 후보가 될 수 있는 기록 = `observed_at >= now - 168시간`(경계
  포함, 하한은 Python에서 절대 시각으로 계산해 세션 TimeZone과 무관) 또는 now가 연결 행사 기간
  안인 행사가. 그 밖의 기록은 (마트별 상품, 가격 묶음)마다 (a) 철회 아님 ∧ 기록 기간이 now에
  ACTIVE인 최신본 중 가장 최근 1건(재확인 표시, 재리뷰 2) + (b) 전체 중 가장 최근 1건(감사,
  재리뷰 1 S2-R1-1). 비활성 매핑 기록도 같은 범위다. 가격 묶음 매핑은 `engine.BUCKET_OF`와
  같다(테스트가 확인). now와 읽은 시각은 모두 UTC로 바꿔 쓴다(재리뷰 2)
- 해석할 수 없는 시각(±infinity, Python datetime 범위 밖)은 행 단위로 `unreadable_time` 표시하고
  나머지 행은 그대로 계산한다(리뷰 1차 codex S2-1)
- 텍스트 키는 T07 `app.product_text_key`(DB와 같은 정규화)
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from app.modules.comparison.engine import STALE_AFTER
from app.modules.comparison.model import (
    UNREADABLE_OBSERVED,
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
), maps as (
  select sp.id, sp.store_id, sp.product_id,
         (sp.active and s.active and r.active and pp.active) as mapping_active
    from prods pp
    join app.store_products sp on sp.product_id = pp.id
    join app.stores s on s.id = sp.store_id and s.region_id = %(region_id)s
    join app.regions r on r.id = s.region_id
), picked as (
  -- 창 안 1: 관측 7일 이내(경계 포함)
  select pr.id, m.product_id, m.mapping_active
    from maps m
    join app.price_records pr
      on pr.store_product_id = m.id and pr.store_id = m.store_id and pr.superseded_at is null
     and pr.observed_at >= %(since)s::timestamptz
  union
  -- 창 안 2: now가 연결 행사 기간 안인 행사가(관측 나이 무관)
  select pr.id, m.product_id, m.mapping_active
    from maps m
    join app.promotions pm
      on pm.store_id = m.store_id
     and pm.valid_from <= %(now)s::timestamptz and %(now)s::timestamptz < pm.valid_until
    join app.price_records pr
      on pr.promotion_id = pm.id and pr.store_id = m.store_id and pr.store_product_id = m.id
     and pr.superseded_at is null and pr.price_type = 'PROMOTION'
  union
  -- 창 밖: (마트별 상품, 가격 묶음)마다 (a) 재확인 표시 가능한(철회 아님, 기록 기간이 now에
  --        ACTIVE) 최신본 중 가장 최근 1건
  --        + (b) 전체 중 가장 최근 1건(감사). 같으면 UNION이 1건으로 합친다
  select x.id, m.product_id, m.mapping_active
    from maps m
   cross join (values ('REGULAR'), ('PROMOTION'), ('CONDITIONAL')) b(bucket)
   cross join (values (true), (false)) k(live)
   cross join lateral (
     select pr.id
       from app.price_records pr
       left join app.promotions pm on pm.id = pr.promotion_id
      where pr.store_product_id = m.id and pr.store_id = m.store_id
        and pr.superseded_at is null
        and pr.observed_at < %(since)s::timestamptz
        and (not k.live or (pr.revoked_at is null
                            and (pr.valid_from is null or pr.valid_from <= %(now)s::timestamptz)
                            and (pr.valid_until is null or %(now)s::timestamptz < pr.valid_until)))
        and case pr.price_type when 'REGULAR' then 'REGULAR' when 'PROMOTION' then 'PROMOTION'
                 else 'CONDITIONAL' end = b.bucket
        and not coalesce(pr.price_type = 'PROMOTION'
                         and pm.valid_from <= %(now)s::timestamptz
                         and %(now)s::timestamptz < pm.valid_until, false)
      order by pr.observed_at desc, pr.id
      limit 1
   ) x
), recs as (
  select pr.id, pr.store_id, picked.product_id, picked.mapping_active,
         pr.price_type, pr.sale_price, pr.regular_price,
         pr.quantity::text as quantity, pr.quantity_unit, pr.pack_count,
         pr.buy_count, pr.free_count, pr.conditions,
         pr.observed_at, pr.valid_from, pr.valid_until,
         pr.superseded_at is not null as superseded, pr.revoked_at is not null as revoked,
         pm.id as promotion_id, pm.active as promotion_active,
         pm.valid_from as promotion_valid_from, pm.valid_until as promotion_valid_until
    from picked
    join app.price_records pr on pr.id = picked.id
    left join app.promotions pm on pm.id = pr.promotion_id
)
select exists (select 1 from base) as found,
       (select coalesce(json_agg(prods order by prods.id), '[]'::json) from prods) as products,
       (select coalesce(json_agg(recs order by recs.id), '[]'::json) from recs) as records
"""


# Python datetime으로 안전하게 다룰 수 있는 범위(시간대 변환 여유 하루). 밖이면 읽을 수 없음
_READABLE_MIN = datetime(1, 1, 2, tzinfo=UTC)
_READABLE_MAX = datetime(9999, 12, 31, tzinfo=UTC)


class _Unreadable(Exception):
    pass


def _ts(value: Any) -> datetime | None:
    """JSON 시각 → datetime. ±infinity·연도 범위 밖이면 `_Unreadable`."""
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise _Unreadable from None
    if parsed.tzinfo is None or not _READABLE_MIN <= parsed < _READABLE_MAX:
        raise _Unreadable
    return parsed.astimezone(UTC)


def _times(row: dict[str, Any], *names: str) -> tuple[dict[str, datetime | None], bool]:
    """시각 열을 읽는다. 읽을 수 없는 열은 None으로 두고 표시(행의 나머지는 그대로 쓴다)."""
    out: dict[str, datetime | None] = {}
    unreadable = False
    for name in names:
        try:
            out[name] = _ts(row[name])
        except _Unreadable:
            out[name] = None
            unreadable = True
    return out, unreadable


def _dec(value: Any) -> Decimal | None:
    return None if value is None else Decimal(value)


def product_from_row(row: dict[str, Any]) -> ProductInfo:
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


def record_from_row(row: dict[str, Any]) -> PriceRecord:
    conditions: dict[str, Any] = row["conditions"] or {}
    times, unreadable = _times(
        row,
        "observed_at",
        "valid_from",
        "valid_until",
        "promotion_valid_from",
        "promotion_valid_until",
    )
    observed_at = times["observed_at"] or UNREADABLE_OBSERVED
    promotion = (
        None
        if row["promotion_id"] is None
        else PromotionInfo(
            id=UUID(row["promotion_id"]),
            active=row["promotion_active"],
            valid_from=times["promotion_valid_from"],
            valid_until=times["promotion_valid_until"],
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
        valid_from=times["valid_from"],
        valid_until=times["valid_until"],
        superseded=row["superseded"],
        revoked=row["revoked"],
        promotion=promotion,
        unreadable_time=unreadable,
    )


def load_comparison_input(
    conn: psycopg.Connection[Any], product_id: UUID, region_id: UUID, now: datetime
) -> ComparisonInput | None:
    """테스트의 기준값 전용이다(앱은 product/price_loader.py를 쓴다).

    기준 상품이 없으면 None. 지역이 없거나 마트가 없으면 기록이 빈 입력.

    now는 읽기 창의 기준이며 계산(`compare`)에 넘기는 now와 같아야 한다.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now는 시간대가 있는 시각이어야 합니다")
    now = now.astimezone(UTC)  # 168시간 하한을 절대 시간으로(DST ZoneInfo 벽시계 연산 방지)
    # 창 하한은 Python에서 절대 시각으로 계산해 넘긴다. SQL의 interval '7 days'는 세션 TimeZone의
    # 일광 절약 시간에 따라 168시간이 아니게 된다(재리뷰 1 S1-R1-1). 엔진과 같은 상수를 쓴다
    params = {
        "product_id": product_id,
        "region_id": region_id,
        "now": now,
        "since": now - STALE_AFTER,
    }
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(_QUERY, params).fetchone()
    assert row is not None
    if not row["found"]:
        return None
    return ComparisonInput(
        base_product_id=product_id,
        products=tuple(product_from_row(p) for p in row["products"]),
        records=tuple(record_from_row(r) for r in row["records"]),
    )
