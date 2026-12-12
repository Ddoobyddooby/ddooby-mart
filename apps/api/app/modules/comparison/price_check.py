"""가격 체크(F-04, 계약 2절 + 보완 1-1·1-2·3-3). 순수 함수 `check_price`.

EXACT·REGULAR 통계와 **같은 대표 기록**으로 비교한다.
- 수량 없는 입력 = 구매 단위 1개 금액. 기준 상품에 수량이 있어야 한다(아니면 `quantity_required`).
  대표 기록의 `sale_price`와 원 단위로 비교(같은 상품·같은 규격이라 순서 = 단위가격 순서)
- 수량 있는 입력 = 단위가격(기준 상품의 실효 기준량)으로 비교. 차원이 다르면 `unit_incompatible`
- 0곳: 값 없음. 1곳: 그 가격과의 차액만. 2곳부터 차액(입력 - 최저)·평균 대비 비율·판단,
  2곳은 표본 부족 안내(sample LOW_SAMPLE). 비교는 모두 반올림 전 값
"""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from uuid import UUID

from app.modules.comparison.model import (
    Bucket,
    ComparisonResult,
    ComparisonType,
    SampleStatus,
    ValueKind,
)
from app.modules.comparison.units import CONVERTIBLE

AMOUNT_MIN = 1
AMOUNT_MAX = 99_999_999  # 가격 기록 금액 상한(T04)과 같다


class CheckMode(StrEnum):
    AMOUNT = "AMOUNT"  # 원 단위 금액 비교. 차액은 원
    UNIT_PRICE = "UNIT_PRICE"  # 단위가격 비교. 차액은 단위가격 차


class Judgement(StrEnum):
    LOWEST = "LOWEST"  # 입력 ≤ 최저
    BELOW_AVERAGE = "BELOW_AVERAGE"  # 최저 < 입력 < 평균
    AVERAGE = "AVERAGE"  # 입력 = 평균
    ABOVE_AVERAGE = "ABOVE_AVERAGE"  # 평균 < 입력 ≤ 최고
    HIGHEST = "HIGHEST"  # 입력 > 최고


class PriceCheckError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class PriceCheckResult:
    mode: CheckMode
    input_value: Fraction  # AMOUNT면 입력 금액, UNIT_PRICE면 입력 단위가격
    sample: SampleStatus
    store_count: int
    representatives: tuple[UUID, ...]
    single: Fraction | None
    lowest: Fraction | None
    highest: Fraction | None
    average: Fraction | None
    difference: Fraction | None  # 입력 - 최저(1곳이면 입력 - 그 가격)
    ratio_percent: Fraction | None  # (입력 - 평균) ÷ 평균 x 100, 2곳부터
    judgement: Judgement | None  # 2곳부터


def _amount(value: object) -> int:
    if type(value) is not int or not AMOUNT_MIN <= value <= AMOUNT_MAX:
        raise PriceCheckError(
            "invalid_amount", f"금액은 {AMOUNT_MIN}~{AMOUNT_MAX:,}원 정수여야 합니다"
        )
    return value


def _judge(x: Fraction, lowest: Fraction, average: Fraction, highest: Fraction) -> Judgement:
    if x <= lowest:
        return Judgement.LOWEST
    if x < average:
        return Judgement.BELOW_AVERAGE
    if x == average:
        return Judgement.AVERAGE
    if x <= highest:
        return Judgement.ABOVE_AVERAGE
    return Judgement.HIGHEST


def check_price(
    result: ComparisonResult,
    amount: object,
    quantity: Decimal | None = None,
    quantity_unit: str | None = None,
) -> PriceCheckResult:
    paid = _amount(amount)
    group = result.group(ComparisonType.EXACT, Bucket.REGULAR)
    reps = [result.record(i) for i in group.representatives]
    if quantity is None and quantity_unit is None:
        if not result.base_has_quantity:
            raise PriceCheckError(
                "quantity_required", "규격이 정해지지 않은 상품은 수량과 단위를 함께 입력합니다"
            )
        mode = CheckMode.AMOUNT
        x = Fraction(paid)
        values = [Fraction(r.sale_price) for r in reps]
    else:
        if quantity is None or quantity_unit is None or not quantity.is_finite() or quantity <= 0:
            raise PriceCheckError("invalid_quantity", "수량은 0보다 큰 수와 단위를 함께 입력합니다")
        conversion = CONVERTIBLE.get(quantity_unit)
        if (
            conversion is None
            or conversion[0] != result.base_unit
            or group.value_kind != ValueKind.UNIT_PRICE
        ):
            raise PriceCheckError("unit_incompatible", "이 상품의 기준 단위로 환산할 수 없습니다")
        mode = CheckMode.UNIT_PRICE
        x = Fraction(paid) / (Fraction(quantity) * conversion[1]) * Fraction(result.base_quantity)
        values = [r.value for r in reps if r.value is not None]
    count = len(values)
    many = count >= 2
    lowest = min(values) if many else None
    highest = max(values) if many else None
    average = sum(values, Fraction(0)) / count if many else None
    single = values[0] if count == 1 else None
    difference = None
    ratio = None
    judgement = None
    if single is not None:
        difference = x - single
    if lowest is not None and highest is not None and average is not None:
        difference = x - lowest
        ratio = (x - average) / average * 100
        judgement = _judge(x, lowest, average, highest)
    return PriceCheckResult(
        mode=mode,
        input_value=x,
        sample=group.sample,
        store_count=count,
        representatives=group.representatives,
        single=single,
        lowest=lowest,
        highest=highest,
        average=average,
        difference=difference,
        ratio_percent=ratio,
        judgement=judgement,
    )
