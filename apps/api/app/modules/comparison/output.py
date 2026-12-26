"""출력 자릿수(contract 1.1절 T09 확정분). 반올림은 출력 직전 한 번만, ROUND_HALF_UP.

- 원 금액·원 단위 차액: 정수(`Won`)
- 평균 금액·단위가격·단위가격 차: 소수 2자리(`DecimalStr`)
- 비율(%)·할인율(%): 소수 1자리
음수 0은 0이다(1.1절). 계산은 `Fraction`이라 Decimal 문맥(정밀도)에 영향받지 않는다.
"""

from decimal import Decimal
from fractions import Fraction
from typing import Any

from app.modules.comparison.model import ComparisonResult, GroupStats, ValueKind
from app.modules.comparison.price_check import CheckMode, PriceCheckResult


def round_half_up(value: Fraction, places: int) -> Decimal:
    """0에서 먼 쪽으로 반올림(Decimal ROUND_HALF_UP과 같음). 결과는 정확히 places 자리.

    Decimal을 (부호, 계수 자릿수, 지수)로 직접 만든다. 산술을 쓰지 않으므로 호출자의 Decimal
    문맥(정밀도·반올림)에 영향받지 않는다(리뷰 1차 codex S2-3). 0은 부호 없이 만든다.
    """
    scaled = abs(value) * 10**places
    rounded = int(scaled + Fraction(1, 2))  # 양수에서 floor(x + 1/2)
    sign = 1 if value < 0 and rounded else 0
    return Decimal((sign, tuple(int(d) for d in str(rounded)), -places))


def won(value: Fraction) -> Decimal:
    return round_half_up(value, 0)


def decimal2(value: Fraction) -> Decimal:
    return round_half_up(value, 2)


def percent1(value: Fraction) -> Decimal:
    return round_half_up(value, 1)


def _opt(value: Fraction | None, places: int) -> str | None:
    return None if value is None else format(round_half_up(value, places), "f")


def group_output(result: ComparisonResult, group: GroupStats) -> dict[str, Any]:
    """그룹 통계의 표시 형태(보완 3-9). 값은 모두 문자열. 테스트의 기준값 전용이다."""
    reps = [result.record(i) for i in group.representatives]
    unit: dict[str, str | None] = (
        {"base_quantity": format(result.base_quantity, "f"), "base_unit": result.base_unit}
        if group.value_kind == ValueKind.UNIT_PRICE
        else {"unit": result.per_unit_label}
    )
    return {
        "comparison_type": group.comparison_type.value,
        "bucket": group.bucket.value,
        "value_kind": group.value_kind.value,
        **unit,
        "sample": group.sample.value,
        "store_count": group.store_count,
        "value": _opt(group.single, 2),
        "lowest": _opt(group.lowest, 2),
        "highest": _opt(group.highest, 2),
        "average": _opt(group.average, 2),
        "lowest_store_ids": [str(s) for s in group.lowest_stores],
        "highest_store_ids": [str(s) for s in group.highest_stores],
        "representatives": [
            {
                "price_id": str(r.record_id),
                "store_id": str(r.store_id),
                "product_id": str(r.product_id),
                "price_type": r.price_type.value,
                "sale_price": format(Decimal(r.sale_price), "f"),
                "value": _opt(r.value, 2),
                "discount_rate": _opt(
                    None if r.discount_rate is None else r.discount_rate * 100, 1
                ),
                "conditions": dict(r.conditions),
            }
            for r in reps
        ],
        "not_representative": [str(i) for i in group.not_representative],
    }


def price_check_output(check: PriceCheckResult) -> dict[str, Any]:
    money = 0 if check.mode == CheckMode.AMOUNT else 2
    return {
        "mode": check.mode.value,
        "input": _opt(check.input_value, money),
        "sample": check.sample.value,
        "store_count": check.store_count,
        "value": _opt(check.single, money),
        "lowest": _opt(check.lowest, money),
        "highest": _opt(check.highest, money),
        "average": _opt(check.average, 2),
        "difference": _opt(check.difference, money),
        "ratio_percent": _opt(check.ratio_percent, 1),
        "judgement": None if check.judgement is None else check.judgement.value,
        "representatives": [str(i) for i in check.representatives],
    }
