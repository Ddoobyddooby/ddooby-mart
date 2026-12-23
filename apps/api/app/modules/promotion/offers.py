"""공개 행사 가격 선별(T21, contract 5.14절). 순수 함수.

포함 여부·단위가격은 T09 비교 엔진의 함수를 그대로 쓴다. 다른 점은 하나다: 단위 환산만 안 되는
가격(양파 1망 등)은 통계에서는 빠지지만 여기서는 단위가격 없이 보여 준다.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from app.db.connection import Row
from app.modules.comparison.engine import (
    STALE_AFTER,
    comparison_value,
    exclusion,
    kst_day,
    to_utc,
    value_kind,
)
from app.modules.comparison.model import (
    ComparisonType,
    Exclusion,
    PriceRecord,
    PriceType,
    ProductInfo,
    PromotionInfo,
    ValueKind,
)
from app.modules.comparison.output import decimal2

# 같은 상품이라도 서로 다른 거래인 유형. 조건까지 같아야 같은 행사로 본다
_TERMS_MATTER = frozenset({PriceType.MEMBER, PriceType.CARD, PriceType.BULK, PriceType.MULTIBUY})


def _product(row: Row) -> ProductInfo:
    # 자기 자신과의 비교(EXACT)만 하므로 속성 키는 쓰이지 않는다
    return ProductInfo(
        id=row["product_id"],
        group_id=row["group_id"],
        product_type=row["product_type"],
        active=True,
        brand_key=None,
        origin_key=None,
        grade_key=None,
        variety_key=None,
        storage=None,
        quantity=row["product_quantity"],
        quantity_unit=row["product_quantity_unit"],
        pack_count=row["product_pack_count"],
        base_quantity=row["base_quantity"],
        base_unit=row["base_unit"],
    )


def _record(row: Row) -> PriceRecord:
    conditions: dict[str, Any] = row["conditions"] or {}
    promotion = (
        None
        if row["promotion_id"] is None
        else PromotionInfo(
            id=row["promotion_id"],
            active=True,
            valid_from=row["valid_from"],
            valid_until=row["valid_until"],
        )
    )
    return to_utc(
        PriceRecord(
            id=row["id"],
            store_id=row["store_id"],
            product_id=row["product_id"],
            mapping_active=True,
            price_type=PriceType(row["price_type"]),
            sale_price=row["sale_price"],
            regular_price=row["regular_price"],
            quantity=row["quantity"],
            quantity_unit=row["quantity_unit"],
            pack_count=row["pack_count"],
            buy_count=row["buy_count"],
            free_count=row["free_count"],
            bundle_quantity=conditions.get("bundle_quantity"),
            conditions=tuple(sorted(conditions.items())),
            observed_at=row["observed_at"],
            valid_from=row["valid_from"],
            valid_until=row["valid_until"],
            superseded=False,
            revoked=False,
            promotion=promotion,
        )
    )


def displayable(reason: Exclusion | None) -> bool:
    """비교 값만 없는 거래도 판매 조건과 금액은 표시한다."""
    return reason in (None, Exclusion.UNIT_INCOMPATIBLE)


def deal_key(r: PriceRecord) -> tuple[object, ...]:
    """같은 거래의 되풀이된 관측을 묶는 키. 규격이 다르거나 조건이 다르면 다른 거래다."""
    terms = (r.conditions, r.buy_count, r.free_count) if r.price_type in _TERMS_MATTER else ()
    return (
        r.store_id,
        r.product_id,
        r.price_type,
        r.quantity,
        r.quantity_unit,
        r.pack_count,
        terms,
    )


def deal_rank(record: PriceRecord) -> tuple[int, int, str]:
    """같은 규격·조건 안에서 최근 KST 관측일 → 낮은 금액 → id."""
    return (-kst_day(record.observed_at).toordinal(), record.sale_price, str(record.id))


def display_until(r: PriceRecord, valid_until: datetime | None) -> datetime | None:
    """이 시각부터 내지 않는다(제외 경계). 관측 168시간은 포함이라 그다음 1µs가 경계다.

    `PROMOTION`은 관측 나이와 무관하다(D2). 종료가 없는 행사가는 None(T22 일반가도 같은 규칙).
    """
    if r.price_type == PriceType.PROMOTION:
        return valid_until
    stale_at = r.observed_at + STALE_AFTER + timedelta(microseconds=1)
    return stale_at if valid_until is None else min(valid_until, stale_at)


def select(rows: Sequence[Row], now: datetime) -> list[Row]:
    """유효한 행사 가격을 거래마다 1건, 종료 임박순(valid_until, id)으로."""
    best: dict[tuple[object, ...], tuple[tuple[int, int, str], Row]] = {}
    for row in rows:
        record, product = _record(row), _product(row)
        value = comparison_value(record, product, ComparisonType.EXACT, product)
        if not displayable(exclusion(record, product, value, now)):
            continue
        # T09 대표 규칙(D1): 최근 KST 관측일 → 낮은 값 → id. 규격이 같으므로 값 순서 = 금액 순서
        rank = deal_rank(record)
        key = deal_key(record)
        if key in best and best[key][0] <= rank:
            continue
        unit_price = None
        if value is not None:
            per_unit = value_kind(product) == ValueKind.PER_UNIT
            unit_price = {
                "value": decimal2(value),
                "base_quantity": 1 if per_unit else product.base_quantity,
                "base_unit": product.quantity_unit if per_unit else product.base_unit,
            }
        until = display_until(record, row["valid_until"])
        best[key] = (rank, {**row, "unit_price": unit_price, "display_until": until})
    return sorted((row for _, row in best.values()), key=sort_key)


def sort_key(row: Row) -> tuple[datetime, UUID]:
    return row["valid_until"], row["id"]
