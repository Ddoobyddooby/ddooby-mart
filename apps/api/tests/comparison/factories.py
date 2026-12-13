"""순수 비교 모듈 테스트용 입력 생성기. 기대값은 각 테스트가 손으로 계산한 값이다."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.modules.comparison.engine import compare
from app.modules.comparison.model import (
    ComparisonInput,
    ComparisonResult,
    PriceRecord,
    PriceType,
    ProductInfo,
    PromotionInfo,
)

KST = timezone(timedelta(hours=9))
N = datetime(2026, 12, 13, 12, 0, tzinfo=KST)
EPS = timedelta(microseconds=1)
GROUP = UUID(int=0xA000)
PROMO_ID = UUID(int=0x9000)
P_ID = UUID(int=0x1)


def uid(n: int) -> UUID:
    return UUID(int=n)


def store(n: int) -> UUID:
    return UUID(int=0x5000 + n)


def product(
    pid: UUID = P_ID,
    *,
    quantity: str | None = "1",
    unit: str | None = "ea",
    pack_count: int = 1,
    base_quantity: str = "1",
    base_unit: str = "ea",
    **kw: object,
) -> ProductInfo:
    values: dict[str, object] = {
        "id": pid,
        "group_id": GROUP,
        "product_type": "STANDARD",
        "active": True,
        "brand_key": None,
        "origin_key": None,
        "grade_key": None,
        "variety_key": None,
        "storage": None,
        "quantity": None if quantity is None else Decimal(quantity),
        "quantity_unit": unit,
        "pack_count": pack_count,
        "base_quantity": Decimal(base_quantity),
        "base_unit": base_unit,
    }
    values.update(kw)
    return ProductInfo(**values)  # type: ignore[arg-type]


def promotion(
    start: datetime | None = N - timedelta(days=1),
    end: datetime | None = N + timedelta(days=1),
    active: bool = True,
    pid: UUID = PROMO_ID,
) -> PromotionInfo:
    return PromotionInfo(id=pid, active=active, valid_from=start, valid_until=end)


def record(
    rid: int | UUID,
    store_n: int,
    price: int,
    *,
    of: ProductInfo | None = None,
    price_type: PriceType = PriceType.REGULAR,
    observed: datetime = N - timedelta(hours=1),
    **kw: object,
) -> PriceRecord:
    spec = of or product()
    values: dict[str, object] = {
        "id": rid if isinstance(rid, UUID) else uid(rid),
        "store_id": store(store_n),
        "product_id": spec.id,
        "mapping_active": True,
        "price_type": price_type,
        "sale_price": price,
        "regular_price": None,
        "quantity": spec.quantity,
        "quantity_unit": spec.quantity_unit,
        "pack_count": spec.pack_count,
        "buy_count": None,
        "free_count": None,
        "bundle_quantity": None,
        "conditions": (),
        "observed_at": observed,
        "valid_from": None,
        "valid_until": None,
        "superseded": False,
        "revoked": False,
        "promotion": None,
    }
    values.update(kw)
    return PriceRecord(**values)  # type: ignore[arg-type]


def promo_record(
    rid: int, store_n: int, price: int, promo: PromotionInfo | None = None, **kw: object
) -> PriceRecord:
    promo = promo if promo is not None else promotion()
    values: dict[str, Any] = {
        "valid_from": promo.valid_from,
        "valid_until": promo.valid_until,
        "promotion": promo,
    }
    values.update(kw)
    return record(rid, store_n, price, price_type=PriceType.PROMOTION, **values)


def run(
    records: list[PriceRecord],
    products: list[ProductInfo] | None = None,
    now: datetime = N,
    base: UUID = P_ID,
) -> ComparisonResult:
    return compare(
        ComparisonInput(
            base_product_id=base,
            products=tuple(products or [product()]),
            records=tuple(records),
        ),
        now,
    )


__all__ = ["replace"]
