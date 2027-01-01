"""단위 환산과 받는 양(SPEC 4절, schema "가격 규칙 (T08)" BULK·MULTIBUY).

- 환산: kg→g x1000, L→mL x1000. g·mL·ea 그대로. 단·망·팩(bunch·net·pack)은 환산 불가
- 받는 총량 = quantity x pack_count x 배수. 배수: MULTIBUY = buy + free, BULK = bundle_quantity,
  그 밖 1
- 정상가는 같은 수량 기준: MULTIBUY는 buy_count개, BULK는 묶음 전체, 그 밖 1개
"""

from decimal import Decimal
from fractions import Fraction
from functools import lru_cache

from app.modules.comparison.model import PriceRecord, PriceType

CONVERTIBLE: dict[str, tuple[str, int]] = {
    "g": ("g", 1),
    "kg": ("g", 1000),
    "mL": ("mL", 1),
    "L": ("mL", 1000),
    "ea": ("ea", 1),
}


def dimension(unit: str | None) -> str | None:
    """g·kg → g, mL·L → mL, ea → ea. 단·망·팩·None은 환산 불가(None)."""
    conversion = CONVERTIBLE.get(unit) if unit is not None else None
    return None if conversion is None else conversion[0]


def multiplier(record: PriceRecord) -> int:
    """기록 1건(sale_price)이 뜻하는 구매 단위 수."""
    if record.price_type == PriceType.MULTIBUY:
        assert record.buy_count is not None and record.free_count is not None
        return record.buy_count + record.free_count
    if record.price_type == PriceType.BULK:
        assert record.bundle_quantity is not None
        return record.bundle_quantity
    return 1


def regular_multiplier(record: PriceRecord) -> int:
    """regular_price가 뜻하는 구매 단위 수(같은 수량 기준)."""
    if record.price_type == PriceType.MULTIBUY:
        assert record.buy_count is not None
        return record.buy_count
    return multiplier(record)


def received_in(record: PriceRecord, base_unit: str) -> Fraction | None:
    """받는 총량을 기준 단위(g·mL·ea)로. 환산할 수 없으면 None.

    수량이 없는 기록은 기준 단위가 ea일 때만 구매 단위 1개 = 1 ea로 본다(T09 보완 1 추가 질문 제안).
    """
    count = record.pack_count * multiplier(record)
    return _received(record.quantity, record.quantity_unit, count, base_unit)


@lru_cache(maxsize=4096)
def _received(
    quantity: Decimal | None, unit: str | None, count: int, base_unit: str
) -> Fraction | None:
    if quantity is None:
        return Fraction(count) if base_unit == "ea" else None
    if unit is None:
        return None
    conversion = CONVERTIBLE.get(unit)
    if conversion is None or conversion[0] != base_unit:
        return None
    return Fraction(quantity) * conversion[1] * count


def received_raw(record: PriceRecord) -> Fraction:
    """환산하지 않은 받는 양(그 기록의 단위 그대로, 수량이 없으면 구매 단위 수)."""
    count = record.pack_count * multiplier(record)
    if record.quantity is None:
        return Fraction(count)
    return Fraction(record.quantity) * count
