"""T09 비교 계산 예제(codex 사전 테스트 전략 .codex-out/T09-test-plan.md E01~E19).

기대값은 손으로 계산한 값이다(제품의 환산·반올림 함수로 기대값을 만들지 않는다).
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any

import pytest

from app.modules.comparison.engine import compare, unit_price
from app.modules.comparison.model import (
    Bucket,
    ComparisonInput,
    ComparisonType,
    Exclusion,
    Freshness,
    PriceRecord,
    PriceStatus,
    PriceType,
    SampleStatus,
    ValueKind,
)
from app.modules.comparison.output import decimal2, group_output, percent1, won
from tests.comparison.factories import (
    EPS,
    P_ID,
    N,
    product,
    promo_record,
    promotion,
    record,
    run,
    store,
    uid,
)

EXACT, UNIT, SIMILAR = ComparisonType.EXACT, ComparisonType.UNIT, ComparisonType.SIMILAR
REG, PROMO, COND = Bucket.REGULAR, Bucket.PROMOTION, Bucket.CONDITIONAL


def s2(value: Fraction | None) -> str:
    assert value is not None
    return format(decimal2(value), "f")


# ── E01 단위 환산 ──


@pytest.mark.parametrize(
    ("quantity", "unit", "pack", "price", "base_q", "base_u", "expected"),
    [
        ("0.5", "kg", 2, 4000, "100", "g", "400.00"),  # 1,000 g
        ("1000", "g", 1, 4000, "100", "g", "400.00"),
        ("1.5", "L", 1, 3000, "100", "mL", "200.00"),  # 1,500 mL
        ("1500", "mL", 1, 3000, "100", "mL", "200.00"),
        ("30", "ea", 1, 7500, "1", "ea", "250.00"),
    ],
)
def test_e01_unit_conversion(
    quantity: str, unit: str, pack: int, price: int, base_q: str, base_u: str, expected: str
) -> None:
    p = product(
        quantity=quantity, unit=unit, pack_count=pack, base_quantity=base_q, base_unit=base_u
    )
    result = run([record(1, 1, price, of=p)], [p])
    assert s2(result.record(uid(1)).value) == expected


@pytest.mark.parametrize(
    ("unit", "base_unit"), [("mL", "g"), ("g", "mL"), ("ea", "g"), ("g", "ea")]
)
def test_e01_dimensions_do_not_convert(unit: str, base_unit: str) -> None:
    p = product(quantity="100", unit=unit, base_quantity="100", base_unit=base_unit)
    assert unit_price(record(1, 1, 1000, of=p), p) is None


# ── E02 N+M·묶음·할인율 ──

RAMEN = product(quantity="120", unit="g", pack_count=5, base_quantity="100", base_unit="g")


@pytest.mark.parametrize(
    ("kind", "extra", "sale", "regular", "unit_price_", "discount"),
    [
        ("1+1", {"buy_count": 1, "free_count": 1}, 4580, 4580, "381.67", "50.0"),
        ("2+1", {"buy_count": 2, "free_count": 1}, 8000, 9000, "444.44", "40.7"),
        ("bulk2", {"bundle_quantity": 2}, 7900, 9160, "658.33", "13.8"),
        ("2+1 no regular", {"buy_count": 2, "free_count": 1}, 8000, None, "444.44", None),
        ("regular same", {}, 4580, 4580, "763.33", "0.0"),
    ],
)
def test_e02_multibuy_bulk_unit_price_and_discount(
    kind: str,
    extra: dict[str, Any],
    sale: int,
    regular: int | None,
    unit_price_: str,
    discount: str | None,
) -> None:
    price_type = (
        PriceType.MULTIBUY
        if "+" in kind
        else PriceType.BULK
        if kind.startswith("bulk")
        else PriceType.REGULAR
    )
    r = record(1, 1, sale, of=RAMEN, price_type=price_type, regular_price=regular, **extra)
    res = run([r], [RAMEN]).record(uid(1))
    assert s2(res.unit_price) == unit_price_
    rate = None if res.discount_rate is None else format(percent1(res.discount_rate * 100), "f")
    assert rate == discount


# ── E03·E04 대표가(D1) ──


def test_e03_same_kst_day_lowest_then_id() -> None:
    day = N.replace(hour=0)
    records = [
        record(3, 1, 1000, observed=day.replace(hour=8)),
        record(1, 1, 1100, observed=day.replace(hour=11)),  # 더 늦은 시각·작은 id지만 비싸다
        record(2, 1, 1000, observed=day.replace(hour=7), conditions=(("purchase_limit", 2),)),
        record(4, 1, 1, observed=day.replace(hour=12), revoked=True),  # 가장 싼 철회 기록
    ]
    g = run(records).group(EXACT, REG)
    assert g.representatives == (uid(2),)
    assert g.not_representative == (uid(1), uid(3))


def test_e03_same_time_same_price_smaller_id_wins() -> None:
    records = [record(9, 1, 1000), record(8, 1, 1000)]
    assert run(records).group(EXACT, REG).representatives == (uid(8),)


@pytest.mark.parametrize("utc_form", [False, True])
def test_e04_kst_midnight(utc_form: bool) -> None:
    """12-12T14:59:59.999999Z(KST 12일)와 12-12T15:00Z(KST 13일)는 UTC로 같은 날이다."""
    late = N.replace(day=12, hour=23, minute=59, second=59, microsecond=999999)
    midnight = N.replace(day=13, hour=0)
    if utc_form:  # 같은 순간을 UTC 오프셋으로 넘겨도 KST 날짜는 같다
        late, midnight = late.astimezone(UTC), midnight.astimezone(UTC)
    records = [record(1, 1, 700, observed=late), record(2, 1, 1200, observed=midnight)]
    g = run(records).group(EXACT, REG)
    assert g.representatives == (uid(2),)
    assert g.single == 1200


# ── E05 최신성·7일 ──


@pytest.mark.parametrize(
    ("ago", "fresh", "included"),
    [
        (timedelta(hours=24) - EPS, Freshness.FRESH, True),
        (timedelta(hours=24), Freshness.FRESH, True),
        (timedelta(hours=24) + EPS, Freshness.RECENT, True),
        (timedelta(hours=72), Freshness.RECENT, True),
        (timedelta(hours=72) + EPS, Freshness.AGING, True),
        (timedelta(hours=168), Freshness.AGING, True),
        (timedelta(hours=168) + EPS, Freshness.STALE, False),
        (-timedelta(minutes=5), Freshness.FRESH, True),  # 허용 미래 관측은 나이 0
    ],
)
def test_e05_freshness_and_seven_day_bound(
    ago: timedelta, fresh: Freshness, included: bool
) -> None:
    result = run([record(1, 1, 1000, observed=N - ago)])
    r = result.record(uid(1))
    assert r.freshness == fresh
    assert (r.excluded is None) == included
    assert result.group(EXACT, REG).store_count == (1 if included else 0)
    if not included:
        assert r.excluded == Exclusion.STALE and r.status == PriceStatus.STALE


def test_e05_future_beyond_skew_excluded() -> None:
    r = run([record(1, 1, 1000, observed=N + timedelta(minutes=5) + EPS)]).record(uid(1))
    assert r.excluded == Exclusion.FUTURE_OBSERVED


# ── E06·E07 행사 기간 ──


@pytest.mark.parametrize(
    ("now", "state", "included"),
    [
        (N - EPS, PriceStatus.UPCOMING, False),
        (N, PriceStatus.ACTIVE, True),
        (N + timedelta(hours=1) - EPS, PriceStatus.ACTIVE, True),
        (N + timedelta(hours=1), PriceStatus.EXPIRED, False),
        (N + timedelta(hours=1) + EPS, PriceStatus.EXPIRED, False),
    ],
)
def test_e06_promotion_period_edges(now: datetime, state: PriceStatus, included: bool) -> None:
    promo = promotion(N, N + timedelta(hours=1))
    rec = promo_record(1, 1, 900, promo, observed=N - timedelta(days=10))
    result = run([rec], now=now)
    r = result.record(uid(1))
    assert r.status == state
    assert r.freshness == Freshness.STALE  # 표시 최신성은 따로
    assert result.group(EXACT, PROMO).store_count == (1 if included else 0)


@pytest.mark.parametrize(
    ("start", "end"),
    [(None, None), (N - timedelta(days=1), None), (None, N + timedelta(days=1))],
)
def test_e07_unconfirmed_promotion_excluded(start: datetime | None, end: datetime | None) -> None:
    promo = promotion(start, end)
    result = run([promo_record(1, 1, 900, promo)])
    r = result.record(uid(1))
    assert r.excluded == Exclusion.PERIOD_UNKNOWN
    assert r.status == PriceStatus.UNCONFIRMED_PERIOD
    assert result.group(EXACT, PROMO).sample == SampleStatus.NONE


def test_e07_inactive_or_replaced_promotion_excluded() -> None:
    result = run([promo_record(1, 1, 900, promotion(active=False))])
    assert result.record(uid(1)).excluded == Exclusion.INACTIVE_PROMOTION
    assert result.group(EXACT, PROMO).store_count == 0


def test_e07_inactive_beats_period_unknown() -> None:
    r = run([promo_record(1, 1, 900, promotion(None, None, active=False))]).record(uid(1))
    assert r.excluded == Exclusion.INACTIVE_PROMOTION


def test_e07_promotion_needs_both_record_and_promotion_period() -> None:
    # 행사 기간 안이지만 기록 기간이 이미 끝남 → 만료
    promo = promotion()
    rec = promo_record(1, 1, 900, promo, valid_until=N - timedelta(hours=1))
    assert run([rec]).record(uid(1)).excluded == Exclusion.EXPIRED
    # 기록 기간 안이지만 행사 기간이 시작 전 → 예정
    promo2 = promotion(N + timedelta(hours=1), N + timedelta(days=2))
    rec2 = promo_record(2, 1, 900, promo2, valid_from=N - timedelta(days=1))
    assert run([rec2]).record(uid(2)).excluded == Exclusion.UPCOMING


@pytest.mark.parametrize("price_type", [PriceType.REGULAR, PriceType.MEMBER])
@pytest.mark.parametrize(
    ("start", "end"),
    [(None, None), (N - timedelta(days=30), None), (None, N + timedelta(days=1))],
)
def test_e07_observed_price_open_ends(
    price_type: PriceType, start: datetime | None, end: datetime | None
) -> None:
    rec = record(
        1,
        1,
        800,
        price_type=price_type,
        valid_from=start,
        valid_until=end,
        conditions=(("description", "회원"),) if price_type == PriceType.MEMBER else (),
    )
    assert run([rec]).record(uid(1)).excluded is None


# ── E08 조건부 분리 ──


def _e08(with_clearance: bool) -> list[PriceRecord]:
    day = N - timedelta(hours=2)
    rows = [
        record(1, 1, 1000, observed=day),
        promo_record(2, 1, 900, observed=day),
        record(3, 1, 800, price_type=PriceType.MEMBER, observed=day),
        record(4, 1, 790, price_type=PriceType.CARD, observed=day),
        record(5, 1, 1500, price_type=PriceType.BULK, bundle_quantity=2, observed=day),
        record(6, 1, 1400, price_type=PriceType.MULTIBUY, buy_count=1, free_count=1, observed=day),
    ]
    if with_clearance:
        rows.append(record(7, 1, 600, price_type=PriceType.CLEARANCE, observed=day))
    return rows


def test_e08_conditional_separated() -> None:
    result = run(_e08(True))
    assert result.group(EXACT, REG).single == 1000
    assert result.group(EXACT, PROMO).single == 900
    cond = result.group(EXACT, COND)
    assert cond.single == 600 and cond.representatives == (uid(7),)
    assert all(result.group(EXACT, b).store_count == 1 for b in Bucket)


def test_e08_without_clearance_multibuy_wins() -> None:
    result = run(_e08(False))
    cond = result.group(EXACT, COND)
    assert cond.representatives == (uid(6),)
    assert cond.single == 700
    rep = result.record(uid(6))
    assert rep.sale_price == 1400 and rep.unit_amount == 700


# ── E09 표본 ──


def test_e09_sample_progression() -> None:
    a = [
        record(1, 1, 1000),
        record(2, 1, 1100),  # 같은 날 더 비쌈
        record(3, 1, 500, observed=N - timedelta(days=1)),  # 전날
    ]
    b, c = record(4, 2, 1400), record(5, 3, 2000)
    assert run([]).group(EXACT, REG).sample == SampleStatus.NONE
    one = run(a).group(EXACT, REG)
    assert (one.sample, one.single, one.lowest, one.average) == (
        SampleStatus.SINGLE,
        1000,
        None,
        None,
    )
    two = run([*a, b]).group(EXACT, REG)
    assert two.sample == SampleStatus.LOW_SAMPLE
    assert (two.lowest, two.highest, s2(two.average)) == (1000, 1400, "1200.00")
    three = run([*a, b, c]).group(EXACT, REG)
    assert three.sample == SampleStatus.OK and three.store_count == 3
    assert (three.lowest, three.highest, s2(three.average)) == (1000, 2000, "1466.67")
    assert three.lowest_stores == (store(1),) and three.highest_stores == (store(3),)


# ── E10·E11 비교 유형 ──


def test_e10_classification() -> None:
    p = product(quantity="500", unit="g", brand_key="신라면", base_quantity="100", base_unit="g")
    unit_ = product(
        uid(2), quantity="1", unit="kg", brand_key="신라면", base_quantity="100", base_unit="g"
    )
    origin = product(
        uid(3),
        quantity="500",
        unit="g",
        brand_key="신라면",
        origin_key="호주",
        base_quantity="100",
        base_unit="g",
    )
    null_vs_value = product(
        uid(4),
        quantity="1",
        unit="kg",
        brand_key="신라면",
        grade_key="1",
        base_quantity="100",
        base_unit="g",
    )
    same_spec_other_name = product(
        uid(5), quantity="0.5", unit="kg", brand_key="신라면", base_quantity="100", base_unit="g"
    )
    both_unknown = product(
        uid(6), quantity=None, unit=None, brand_key="신라면", base_quantity="100", base_unit="g"
    )
    other_group = product(
        uid(7), quantity="1", unit="kg", group_id=uid(0xB000), base_quantity="100", base_unit="g"
    )
    other_type = product(
        uid(8),
        quantity="1",
        unit="kg",
        brand_key="신라면",
        product_type="FRESH",
        base_quantity="100",
        base_unit="g",
    )
    products = [
        p,
        unit_,
        origin,
        null_vs_value,
        same_spec_other_name,
        both_unknown,
        other_group,
        other_type,
    ]
    rows = [record(10 + i, 1, 1000, of=x) for i, x in enumerate(products)]
    result = run(rows, products)
    kinds = {r.product_id: r.comparison_type for r in result.records}
    assert kinds == {
        P_ID: EXACT,
        uid(2): UNIT,
        uid(3): SIMILAR,
        uid(4): SIMILAR,
        uid(5): SIMILAR,
        uid(6): UNIT,
        uid(8): SIMILAR,
    }  # 다른 상품군(7)은 결과에 없다
    differs = {d.product_id: d.differs for d in result.similar}
    assert differs == {uid(3): ("origin",), uid(4): ("grade",), uid(5): (), uid(8): ()}


def test_e10_similar_not_mixed_into_exact_or_unit() -> None:
    p = product(quantity="500", unit="g", base_quantity="100", base_unit="g")
    cheap = product(
        uid(3), quantity="500", unit="g", origin_key="호주", base_quantity="100", base_unit="g"
    )
    result = run([record(1, 1, 2000, of=p), record(2, 2, 500, of=cheap)], [p, cheap])
    assert result.group(EXACT, REG).single == 400
    assert result.group(UNIT, REG).store_count == 0
    assert result.group(SIMILAR, REG).single == 100


def test_e11_unit_uses_base_product_quantity() -> None:
    p = product(quantity="300", unit="g", base_quantity="100", base_unit="g")
    a = product(uid(2), quantity="500", unit="g", base_quantity="100", base_unit="g")
    b = product(uid(3), quantity="2", unit="kg", base_quantity="1000", base_unit="g")
    liter = product(
        uid(4), quantity="1", unit="L", origin_key="x", base_quantity="100", base_unit="mL"
    )
    products = [p, a, b, liter]
    result = run(
        [record(1, 1, 1000, of=a), record(2, 2, 3600, of=b), record(3, 3, 500, of=liter)], products
    )
    g = result.group(UNIT, REG)
    assert (g.lowest, g.highest, s2(g.average)) == (180, 200, "190.00")
    assert result.record(uid(3)).excluded == Exclusion.UNIT_INCOMPATIBLE
    assert [(d.product_id, d.comparable) for d in result.similar] == [(uid(4), False)]
    same_store = run([record(1, 1, 1000, of=a), record(2, 1, 3600, of=b)], products)
    assert same_store.group(UNIT, REG).representatives == (uid(2),)


# ── E12 환산 불가 ──


def test_e12_fresh_without_quantity() -> None:
    p = product(quantity=None, unit=None, product_type="FRESH", base_quantity="100", base_unit="g")
    rows = [
        record(1, 1, 2400, of=p, quantity=Decimal(2), quantity_unit="net"),
        record(2, 2, 1400, of=p, quantity=Decimal(1), quantity_unit="net"),
        record(3, 3, 800, of=p, quantity=Decimal(1), quantity_unit="bunch"),
        record(4, 4, 1600, of=p, quantity=Decimal(200), quantity_unit="g"),
        record(5, 5, 900, of=p),  # 수량 없는 레거시
    ]
    result = run(rows, [p])
    assert [r.excluded for r in result.records] == [Exclusion.UNIT_INCOMPATIBLE] * 3 + [
        None,
        Exclusion.UNIT_INCOMPATIBLE,
    ]
    assert result.group(EXACT, REG).single == 800


def test_e12_fresh_without_quantity_ea_base_counts_units() -> None:
    p = product(quantity=None, unit=None, product_type="FRESH")
    result = run(
        [record(1, 1, 3000, of=p, pack_count=1), record(2, 2, 5000, of=p, pack_count=2)], [p]
    )
    assert (result.group(EXACT, REG).lowest, result.group(EXACT, REG).highest) == (2500, 3000)


@pytest.mark.parametrize("unit", ["net", "bunch", "pack"])
def test_e12_per_unit_exact(unit: str) -> None:
    p = product(quantity="1", unit=unit, product_type="FRESH", base_quantity="100", base_unit="g")
    other = product(
        uid(2), quantity="2", unit=unit, product_type="FRESH", base_quantity="100", base_unit="g"
    )
    rows = [
        record(1, 1, 1400, of=p),
        record(2, 2, 2400, of=p, quantity=Decimal(2)),  # 레거시 다른 규격
        record(3, 3, 2400, of=other),
    ]
    result = run(rows, [p, other])
    g = result.group(EXACT, REG)
    assert (g.value_kind, g.single) == (ValueKind.PER_UNIT, 1400)
    assert result.per_unit_label == unit
    assert result.record(uid(2)).excluded == Exclusion.UNIT_INCOMPATIBLE
    assert result.record(uid(3)).excluded == Exclusion.UNIT_INCOMPATIBLE  # UNIT 후보, 단가 없음
    assert result.record(uid(3)).comparison_type == UNIT
    assert group_output(result, g)["unit"] == unit


# ── E13 정정·철회 체인 ──


def test_e13_chain() -> None:
    a0 = record(1, 1, 100, observed=N - timedelta(hours=1), superseded=True)
    a1 = record(2, 1, 800, observed=N - timedelta(hours=3), superseded=True)
    a2 = record(3, 1, 1200, observed=N - timedelta(hours=5))
    b = record(4, 2, 1300)
    before = run([a0, a1, a2, b]).group(EXACT, REG)
    assert before.representatives == (uid(3), uid(4)) and s2(before.average) == "1250.00"
    a2r = record(3, 1, 1200, observed=N - timedelta(hours=5), revoked=True)
    after = run([a0, a1, a2r, b])
    assert after.group(EXACT, REG).sample == SampleStatus.SINGLE
    assert after.group(EXACT, REG).representatives == (uid(4),)
    states = {r.record_id: (r.status, r.excluded) for r in after.records}
    assert states[uid(1)] == (PriceStatus.SUPERSEDED, Exclusion.SUPERSEDED)
    assert states[uid(3)] == (PriceStatus.REVOKED, Exclusion.REVOKED)
    a3 = record(5, 1, 1250)
    again = run([a0, a1, a2r, b, a3]).group(EXACT, REG)
    assert again.representatives == (uid(4), uid(5))  # 가격 id 순(리뷰 1차 S3-1)
    assert s2(again.average) == "1275.00"


# ── E14 반올림 전 순위 ──

FRESH_EA = product(quantity=None, unit=None, product_type="FRESH")


def _per_ea(rid: int, store_n: int, sale: int, quantity: int) -> PriceRecord:
    return record(rid, store_n, sale, of=FRESH_EA, quantity=Decimal(quantity), quantity_unit="ea")


def test_e14_rank_before_rounding_same_store() -> None:
    small_id_bigger = _per_ea(1, 1, 1001, 1000)  # 1.001
    big_id_smaller = _per_ea(2, 1, 1000, 1000)  # 1.000
    result = run([small_id_bigger, big_id_smaller], [FRESH_EA])
    assert result.group(EXACT, REG).representatives == (uid(2),)
    assert s2(result.record(uid(1)).value) == s2(result.record(uid(2)).value) == "1.00"


def test_e14_rank_before_rounding_two_stores() -> None:
    result = run([_per_ea(1, 1, 1001, 1000), _per_ea(2, 2, 1000, 1000)], [FRESH_EA])
    assert result.group(EXACT, REG).lowest_stores == (store(2),)


def test_e14_half_up_and_average_of_exact_values() -> None:
    assert s2(Fraction(201, 200)) == "1.01"
    result = run([_per_ea(1, 1, 251, 250), _per_ea(2, 2, 201, 200)], [FRESH_EA])
    g = result.group(EXACT, REG)
    assert g.average == Fraction(10045, 10000)
    assert s2(g.average) == "1.00"  # 표시 단가(1.00, 1.01)의 평균 1.005 → 1.01이 아니다


def test_e14_huge_precision() -> None:
    a = _per_ea(2, 1, 99_999_999, 99_999_998)  # 1 + 1/99,999,998
    b = _per_ea(1, 2, 99_999_998, 99_999_997)  # 1 + 1/99,999,997 (더 크다)
    g = run([a, b], [FRESH_EA]).group(EXACT, REG)
    assert g.lowest_stores == (store(1),)
    assert s2(g.lowest) == s2(g.highest) == "1.00"


# ── 상태 우선순위 ──


@pytest.mark.parametrize(
    ("kw", "expected"),
    [
        ({"revoked": True, "valid_until": N - timedelta(days=1)}, PriceStatus.REVOKED),
        ({"superseded": True, "observed": N - timedelta(days=30)}, PriceStatus.SUPERSEDED),
        (
            {"valid_from": N + timedelta(days=1), "observed": N - timedelta(days=30)},
            PriceStatus.UPCOMING,
        ),
        (
            {"valid_until": N - timedelta(days=1), "observed": N - timedelta(days=30)},
            PriceStatus.EXPIRED,
        ),
    ],
)
def test_status_priority(kw: dict[str, Any], expected: PriceStatus) -> None:
    assert run([record(1, 1, 1000, **kw)]).record(uid(1)).status == expected


def test_exclusion_priority_inactive_mapping_before_period() -> None:
    rec = record(1, 1, 1000, mapping_active=False, valid_until=N - timedelta(days=1))
    assert run([rec]).record(uid(1)).excluded == Exclusion.INACTIVE_MAPPING


def test_inactive_base_product_excludes_exact() -> None:
    p = product(active=False)
    assert (
        run([record(1, 1, 1000, of=p)], [p]).record(uid(1)).excluded == Exclusion.INACTIVE_MAPPING
    )


def test_zero_price_not_counted() -> None:
    result = run([record(1, 1, 0), record(2, 2, 1000)])
    assert result.record(uid(1)).excluded == Exclusion.INVALID_VALUE
    assert result.group(EXACT, REG).store_count == 1


def test_now_must_be_aware() -> None:
    with pytest.raises(ValueError):
        compare(ComparisonInput(P_ID, (product(),), ()), N.replace(tzinfo=None))


def test_output_rounding_helpers() -> None:
    assert format(won(Fraction(5, 2)), "f") == "3"
    assert format(won(Fraction(-5, 2)), "f") == "-3"
    assert format(decimal2(Fraction(-1, 1000)), "f") == "0.00"  # 음수 0 없음
    assert format(percent1(Fraction(1, 20)), "f") == "0.1"
