"""가격 체크(F-04) 예제 E15·E16·E17·E19와 수량 입력(보완 1-2). 기대값은 손계산."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest

from app.modules.comparison.model import PriceType, SampleStatus
from app.modules.comparison.output import price_check_output
from app.modules.comparison.price_check import (
    CheckMode,
    Judgement,
    PriceCheckError,
    check_price,
)
from tests.comparison.factories import N, product, promo_record, record, run, uid

P250 = product(quantity="250", unit="g", base_quantity="100", base_unit="g")


def _result(prices: list[int], p: Any = P250) -> Any:
    return run([record(i + 1, i + 1, price, of=p) for i, price in enumerate(prices)], [p])


def test_e15_amount_mode_low_sample() -> None:
    rows = [
        record(1, 1, 1000, of=P250),
        record(2, 2, 1500, of=P250),
        promo_record(3, 3, 500, of=P250),
        record(4, 4, 400, of=P250, price_type=PriceType.MEMBER),
    ]
    out = price_check_output(check_price(run(rows, [P250]), 1200))
    assert out == {
        "mode": "AMOUNT",
        "input": "1200",
        "sample": "LOW_SAMPLE",
        "store_count": 2,
        "value": None,
        "lowest": "1000",
        "highest": "1500",
        "average": "1250.00",
        "difference": "200",
        "ratio_percent": "-4.0",
        "judgement": "BELOW_AVERAGE",
        "representatives": [str(uid(1)), str(uid(2))],
    }


def test_e15_single_and_none() -> None:
    single = check_price(_result([1000]), 1200)
    assert (single.sample, single.difference, single.ratio_percent, single.judgement) == (
        SampleStatus.SINGLE,
        200,
        None,
        None,
    )
    none = check_price(_result([]), 1200)
    assert (none.sample, none.difference, none.ratio_percent) == (SampleStatus.NONE, None, None)


@pytest.mark.parametrize(
    ("prices", "amount", "difference", "ratio", "average"),
    [
        ([1500, 2500], 1999, "499", "-0.1", "2000.00"),
        ([1500, 2500], 2001, "501", "0.1", "2000.00"),
        ([1000, 1001], 1000, "0", "0.0", "1000.50"),  # -0.04998% → 음수 0 없음
        ([1000, 1010, 1016], 989, "-11", "-1.9", "1008.67"),  # E19: 반올림 전 평균 사용
    ],
)
def test_e16_e19_rounding(
    prices: list[int], amount: int, difference: str, ratio: str, average: str
) -> None:
    out = price_check_output(check_price(_result(prices), amount))
    assert (out["difference"], out["ratio_percent"], out["average"]) == (difference, ratio, average)


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        (999, Judgement.LOWEST),
        (1000, Judgement.LOWEST),
        (1100, Judgement.BELOW_AVERAGE),
        (1200, Judgement.AVERAGE),
        (1300, Judgement.ABOVE_AVERAGE),
        (1400, Judgement.ABOVE_AVERAGE),
        (1401, Judgement.HIGHEST),
    ],
)
def test_judgement(amount: int, expected: Judgement) -> None:
    assert check_price(_result([1000, 1200, 1400]), amount).judgement == expected


@pytest.mark.parametrize("amount", [1, 99_999_999])
def test_e17_amount_edges_valid(amount: int) -> None:
    assert check_price(_result([1000, 1100]), amount).input_value == amount


@pytest.mark.parametrize("amount", [0, -1, 100_000_000, True, None, 1.5, "1000", Decimal(1000)])
def test_e17_amount_invalid(amount: object) -> None:
    with pytest.raises(PriceCheckError) as caught:
        check_price(_result([1000, 1100]), amount)
    assert caught.value.code == "invalid_amount"


def test_unit_price_mode() -> None:
    result = _result([1000, 1500])  # 100g당 400·600
    check = check_price(result, 1200, Decimal(300), "g")  # 100g당 400
    out = price_check_output(check)
    assert check.mode == CheckMode.UNIT_PRICE
    assert (out["input"], out["lowest"], out["average"]) == ("400.00", "400.00", "500.00")
    assert (out["difference"], out["ratio_percent"], out["judgement"]) == (
        "0.00",
        "-20.0",
        "LOWEST",
    )
    kg = check_price(result, 1200, Decimal("0.3"), "kg")
    assert kg.input_value == check.input_value


@pytest.mark.parametrize(
    ("quantity", "unit", "code"),
    [
        (Decimal(300), "mL", "unit_incompatible"),
        (Decimal(1), "net", "unit_incompatible"),
        (Decimal(0), "g", "invalid_quantity"),
        (Decimal("NaN"), "g", "invalid_quantity"),
        (Decimal(300), None, "invalid_quantity"),
        (None, "g", "invalid_quantity"),
    ],
)
def test_quantity_input_errors(quantity: Decimal | None, unit: str | None, code: str) -> None:
    with pytest.raises(PriceCheckError) as caught:
        check_price(_result([1000, 1500]), 1200, quantity, unit)
    assert caught.value.code == code


def test_quantity_required_for_fresh_without_quantity() -> None:
    fresh = product(
        quantity=None, unit=None, product_type="FRESH", base_quantity="100", base_unit="g"
    )
    result = run([record(1, 1, 1600, of=fresh, quantity=Decimal(200), quantity_unit="g")], [fresh])
    with pytest.raises(PriceCheckError) as caught:
        check_price(result, 1000)
    assert caught.value.code == "quantity_required"
    assert check_price(result, 1000, Decimal(100), "g").difference == 200


def test_uses_same_representatives_as_stats() -> None:
    rows = [
        record(1, 1, 1000, of=P250),
        record(2, 1, 900, of=P250, observed=N - timedelta(days=1)),  # 전날: 대표 아님
        record(3, 2, 1500, of=P250),
    ]
    result = run(rows, [P250])
    check = check_price(result, 1200)
    assert check.representatives == (uid(1), uid(3))
    assert check.lowest == 1000
