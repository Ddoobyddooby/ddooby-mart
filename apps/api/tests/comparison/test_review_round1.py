"""T09 리뷰 1차 회귀(순수 모듈). 기대값은 손계산."""

from datetime import datetime, timedelta
from decimal import Decimal, localcontext
from fractions import Fraction

import pytest

from app.modules.comparison.engine import comparable
from app.modules.comparison.model import (
    UNREADABLE_OBSERVED,
    Bucket,
    ComparisonType,
    Exclusion,
    PriceStatus,
    ProductInfo,
    SampleStatus,
)
from app.modules.comparison.output import decimal2, group_output, percent1, round_half_up, won
from tests.comparison.factories import (
    EPS,
    P_ID,
    N,
    product,
    promo_record,
    promotion,
    record,
    replace,
    run,
    store,
    uid,
)

EXACT, UNIT, SIMILAR = ComparisonType.EXACT, ComparisonType.UNIT, ComparisonType.SIMILAR
REG, PROMO = Bucket.REGULAR, Bucket.PROMOTION
P100G = product(quantity="500", unit="g", base_quantity="100", base_unit="g")


# ── 1. 차원 판정: 상품·기록 모두(codex S1-1 = claude S3-1) ──


def test_cross_dimension_record_on_unit_and_similar_excluded() -> None:
    unit_ml = product(
        uid(2), quantity="500", unit="mL", base_quantity="100", base_unit="mL"
    )  # 속성 같음 → UNIT
    sim_ml = product(
        uid(3), quantity="500", unit="mL", origin_key="수입", base_quantity="100", base_unit="mL"
    )
    g_unit = product(uid(4), quantity="1", unit="kg")
    rows = [
        record(10, 1, 2000, of=P100G),
        record(11, 2, 120, of=unit_ml, quantity=Decimal(120), quantity_unit="g"),
        record(12, 3, 120, of=sim_ml, quantity=Decimal(120), quantity_unit="g"),
        record(13, 4, 3000, of=g_unit),
    ]
    result = run(rows, [P100G, unit_ml, sim_ml, g_unit])
    assert result.record(uid(11)).comparison_type == UNIT
    assert result.record(uid(11)).excluded == Exclusion.UNIT_INCOMPATIBLE
    assert result.record(uid(12)).comparison_type == SIMILAR
    assert result.record(uid(12)).excluded == Exclusion.UNIT_INCOMPATIBLE
    assert result.group(UNIT, REG).representatives == (uid(13),)
    assert result.group(UNIT, REG).single == Fraction(300)
    assert result.group(SIMILAR, REG).sample == SampleStatus.NONE


def test_same_dimension_product_with_cross_unit_record_excluded() -> None:
    # 상품은 g인데 기록만 mL(직접 입력) → 기록 차원 불일치
    other = product(uid(2), quantity="1", unit="kg")
    rec = record(11, 2, 3000, of=other, quantity=Decimal(1), quantity_unit="L")
    assert run([rec], [P100G, other]).record(uid(11)).excluded == Exclusion.UNIT_INCOMPATIBLE


def test_fresh_net_candidate_not_comparable_and_record_excluded() -> None:
    net = product(uid(2), quantity="1", unit="net", product_type="FRESH", origin_key="국내")
    result = run([record(11, 2, 1000, of=net)], [P100G, net])
    assert {d.product_id: d.comparable for d in result.similar} == {uid(2): False}
    assert result.record(uid(11)).excluded == Exclusion.UNIT_INCOMPATIBLE
    assert comparable(net, P100G) is False


@pytest.mark.parametrize(
    ("quantity", "unit", "base_unit", "expected"),
    [
        ("1", "kg", "g", True),
        ("500", "mL", "g", False),
        ("1", "L", "mL", False),  # P 기준은 g
        ("1", "bunch", "ea", False),
        (None, None, "g", True),  # 수량 없음 → 상품 기준 단위 차원
        (None, None, "mL", False),
    ],
)
def test_comparable_uses_product_dimension(
    quantity: str | None, unit: str | None, base_unit: str, expected: bool
) -> None:
    candidate = product(uid(2), quantity=quantity, unit=unit, base_unit=base_unit)
    assert comparable(candidate, P100G) is expected


def test_same_dimension_100ml_base_still_compares() -> None:
    p = product(quantity="500", unit="mL", base_quantity="100", base_unit="mL")
    liter = product(uid(2), quantity="1", unit="L", base_quantity="100", base_unit="mL")
    result = run([record(10, 1, 1000, of=p), record(11, 2, 1500, of=liter)], [p, liter])
    assert result.group(EXACT, REG).single == Fraction(200)
    assert result.group(UNIT, REG).single == Fraction(150)


# ── 4. PROMOTION 상태·포함 한 함수(codex S2-2 = claude S3-2) ──


def test_confirmed_promotion_with_open_record_period_active_and_included() -> None:
    promo = promotion(N - timedelta(days=12), N + timedelta(days=3))
    rec = promo_record(
        1, 1, 900, promo, valid_from=None, valid_until=None, observed=N - timedelta(days=10)
    )
    result = run([rec])
    r = result.record(uid(1))
    assert (r.status, r.excluded) == (PriceStatus.ACTIVE, None)
    assert result.group(EXACT, PROMO).store_count == 1


def test_confirmed_promotion_with_one_open_record_end_active() -> None:
    promo = promotion(N - timedelta(days=2), N + timedelta(days=2))
    rec = promo_record(1, 1, 900, promo, valid_from=None)  # 기록 끝만 있음
    r = run([rec]).record(uid(1))
    assert (r.status, r.excluded) == (PriceStatus.ACTIVE, None)


@pytest.mark.parametrize(
    ("start", "end"), [(None, None), (N - timedelta(days=1), None), (None, N + timedelta(days=1))]
)
def test_unknown_promotion_period_unconfirmed(start: datetime | None, end: datetime | None) -> None:
    r = run([promo_record(1, 1, 900, promotion(start, end))]).record(uid(1))
    assert (r.status, r.excluded) == (PriceStatus.UNCONFIRMED_PERIOD, Exclusion.PERIOD_UNKNOWN)


@pytest.mark.parametrize(
    ("record_from", "record_until", "state"),
    [
        (N + EPS, None, PriceStatus.UPCOMING),  # 기록이 아직 시작 전
        (None, N, PriceStatus.EXPIRED),  # 기록이 끝남(종료 제외)
        (N - timedelta(days=5), N - timedelta(days=4), PriceStatus.EXPIRED),
    ],
)
def test_outside_intersection_status_matches_exclusion(
    record_from: datetime | None, record_until: datetime | None, state: PriceStatus
) -> None:
    promo = promotion(N - timedelta(days=7), N + timedelta(days=7))
    r = run([promo_record(1, 1, 900, promo, valid_from=record_from, valid_until=record_until)])
    rec = r.record(uid(1))
    assert rec.status == state
    assert rec.excluded == Exclusion(state.value.lower())
    assert r.group(EXACT, PROMO).store_count == 0


# ── 5. Decimal 문맥과 무관한 출력(codex S2-3) ──


@pytest.mark.parametrize("prec", [1, 3, 28])
def test_output_ignores_decimal_context(prec: int) -> None:
    with localcontext() as ctx:
        ctx.prec = prec
        assert str(decimal2(Fraction(123456, 100))) == "1234.56"
        assert str(decimal2(Fraction(-1, 1000))) == "0.00"  # 음의 0 없음
        assert str(round_half_up(Fraction(-2675, 1000), 2)) == "-2.68"
        assert str(percent1(Fraction(6667, 100))) == "66.7"
        assert str(won(Fraction(99_999_999))) == "99999999"
        assert str(decimal2(Fraction(10**12 + 5, 1000))) == "1000000000.01"


# ── 6. 판매가 None·0 이하 순수 입력(codex S2-4) ──


@pytest.mark.parametrize("bad", [None, 0, -10])
def test_invalid_sale_price_excluded_others_counted(bad: int | None) -> None:
    rows = [record(1, 1, 1000), record(2, 2, 0, sale_price=bad), record(3, 3, 1200)]
    result = run(rows)
    r = result.record(uid(2))
    assert r.excluded == Exclusion.INVALID_VALUE
    assert (r.value, r.unit_price, r.unit_amount, r.discount_rate) == (None, None, None, None)
    group = result.group(EXACT, REG)
    assert (group.store_count, group.lowest, group.highest) == (2, Fraction(1000), Fraction(1200))


def test_invalid_regular_price_gives_no_discount() -> None:
    r = run([record(1, 1, 1000, regular_price=0)]).record(uid(1))
    assert r.discount_rate is None and r.excluded is None


# ── 3. 해석할 수 없는 시각(codex S2-1, 순수 입력 쪽) ──


def test_unreadable_time_excluded_others_counted() -> None:
    rows = [
        record(1, 1, 1000),
        record(2, 2, 500, observed=UNREADABLE_OBSERVED, unreadable_time=True),
    ]
    result = run(rows)
    assert result.record(uid(2)).excluded == Exclusion.UNREADABLE_TIME
    assert result.group(EXACT, REG).representatives == (uid(1),)


def test_unreadable_time_after_invalid_value() -> None:
    rec = record(2, 2, 0, sale_price=None, unreadable_time=True)
    assert run([rec]).record(uid(2)).excluded == Exclusion.INVALID_VALUE


# ── 7. 정렬: 대표 목록은 가격 id 순, 최저·최고 마트는 마트 id 순(codex S3-1) ──


def test_representatives_by_price_id_stores_by_store_id() -> None:
    rows = [record(2, 1, 1000), record(1, 2, 1000), record(3, 3, 1200)]
    group = run(rows).group(EXACT, REG)
    assert group.representatives == (uid(1), uid(2), uid(3))
    assert group.lowest_stores == (store(1), store(2))
    assert group.highest_stores == (store(3),)
    assert [r["price_id"] for r in group_output(run(rows), group)["representatives"]] == [
        str(uid(1)),
        str(uid(2)),
        str(uid(3)),
    ]


def test_record_factory_replace_available() -> None:
    assert replace(record(1, 1, 1), sale_price=2).sale_price == 2
    assert uid(1) == P_ID


# ── 재리뷰 1 S2-R1-2: 비교 불가 기록은 표시 단위가격도 없음 ──


def test_incompatible_record_has_no_display_unit_price() -> None:
    sim_ml = product(
        uid(3), quantity="500", unit="mL", origin_key="수입", base_quantity="100", base_unit="mL"
    )
    unit_ml = product(uid(4), quantity="1", unit="L", base_quantity="100", base_unit="mL")
    g_unit = product(uid(5), quantity="1", unit="kg")
    rows = [
        record(10, 1, 2000, of=P100G),
        record(12, 3, 120, of=sim_ml, quantity=Decimal(120), quantity_unit="g"),
        record(13, 4, 120, of=unit_ml, quantity=Decimal(120), quantity_unit="g"),
        record(14, 5, 3000, of=g_unit),
    ]
    result = run(rows, [P100G, sim_ml, unit_ml, g_unit])
    for rid in (12, 13):
        r = result.record(uid(rid))
        assert r.excluded == Exclusion.UNIT_INCOMPATIBLE
        assert (r.unit_price, r.value) == (None, None)
        assert r.sale_price == 120  # 원 판매가는 유지
    assert result.record(uid(10)).unit_price == Fraction(400)
    assert result.record(uid(14)).unit_price == Fraction(300)


def test_exact_per_unit_kept() -> None:
    p = product(quantity="1", unit="bunch", base_quantity="1", base_unit="ea")
    r = run([record(1, 1, 3000, of=p)], [p]).record(uid(1))
    assert (r.excluded, r.value) == (None, Fraction(3000))
    assert result_kind(p) == "PER_UNIT"


def result_kind(p: ProductInfo) -> str:
    return run([record(1, 1, 3000, of=p)], [p]).group(EXACT, REG).value_kind.value
