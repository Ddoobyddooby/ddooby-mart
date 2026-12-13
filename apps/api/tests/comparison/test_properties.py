"""비교 계산 속성(PLAN 64행, codex 사전 전략 3절). Hypothesis.

기대값은 제품의 대표가·반올림 함수를 쓰지 않고, 입력에서 직접 셀 수 있는 것(마트 수, 배수)과
결과끼리의 관계로만 확인한다.
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from decimal import Decimal
from fractions import Fraction
from zoneinfo import ZoneInfo

from hypothesis import given, settings
from hypothesis import strategies as st

from app.modules.comparison.engine import compare
from app.modules.comparison.model import (
    Bucket,
    ComparisonInput,
    ComparisonResult,
    ComparisonType,
    PriceRecord,
    PriceType,
    ProductInfo,
)
from app.modules.comparison.price_check import check_price
from tests.comparison.factories import EPS, P_ID, N, product, promotion, record, uid

MAX_PRICE = 99_999_999
# 자주 뽑을 관측 나이 경계(24h·72h·168h ± 1µs, KST 자정 주변, 허용 미래)
EDGE_AGES = [
    timedelta(0),
    -timedelta(minutes=5),
    timedelta(hours=24),
    timedelta(hours=72),
    timedelta(hours=168),
    timedelta(hours=168) + EPS,
    timedelta(hours=168) - EPS,
    timedelta(hours=12),  # N(12시 KST) 기준 12시간 전 = KST 자정
    timedelta(hours=12) + EPS,
]
TYPES = list(PriceType)
P = product(quantity="250", unit="g", base_quantity="100", base_unit="g")
UNIT_KG = product(uid(2), quantity="1", unit="kg", base_quantity="1000", base_unit="g")
SIMILAR_G = product(uid(3), quantity="500", unit="g", origin_key="수입")
PRODUCTS = (P, UNIT_KG, SIMILAR_G)


@st.composite
def candidate(draw: st.DrawFn, rid: int) -> PriceRecord:
    of = draw(st.sampled_from(PRODUCTS))
    price_type = draw(st.sampled_from(TYPES))
    sale = draw(st.integers(1, MAX_PRICE // 1000))  # 스케일 k(≤1000)를 곱할 여유
    regular = draw(st.one_of(st.none(), st.integers(sale, MAX_PRICE // 1000)))
    age = draw(
        st.one_of(
            st.sampled_from(EDGE_AGES),
            st.timedeltas(timedelta(0), timedelta(days=10)),
        )
    )
    extra: dict[str, object] = {}
    if price_type == PriceType.MULTIBUY:
        extra = {"buy_count": draw(st.integers(1, 99)), "free_count": draw(st.integers(1, 99))}
    elif price_type == PriceType.BULK:
        extra = {"bundle_quantity": draw(st.integers(2, 99))}
    elif price_type == PriceType.PROMOTION:
        start = N - draw(st.sampled_from([timedelta(days=1), timedelta(0), -EPS]))
        end = N + draw(st.sampled_from([timedelta(days=1), EPS, timedelta(0)]))
        promo = promotion(start, end, active=draw(st.booleans()))
        extra = {"promotion": promo, "valid_from": start, "valid_until": end}
    return record(
        rid,
        draw(st.integers(1, 8)),
        sale,
        of=of,
        price_type=price_type,
        regular_price=regular,
        observed=N - age,
        superseded=draw(st.booleans()) and draw(st.booleans()),
        revoked=draw(st.booleans()) and draw(st.booleans()),
        mapping_active=draw(st.booleans()) or draw(st.booleans()),
        **extra,
    )


@st.composite
def inputs(draw: st.DrawFn) -> list[PriceRecord]:
    count = draw(st.integers(0, 24))
    ids = draw(st.lists(st.integers(1, 10_000), min_size=count, max_size=count, unique=True))
    return [draw(candidate(i)) for i in ids]


# 재리뷰 2: DST가 있는 시간대(전환 직후 7일 창 포함)와 고정 오프셋
ZONES: list[tzinfo] = [
    UTC,
    ZoneInfo("America/New_York"),
    ZoneInfo("Europe/London"),
    ZoneInfo("Australia/Sydney"),
    ZoneInfo("Asia/Seoul"),
    timezone(timedelta(hours=-10)),
]
# N 대신 쓸 평가 순간: 뉴욕 DST 시작(3/8) 직후, 런던 종료(10/25)·뉴욕 종료(11/1) 직후
INSTANTS = [
    N,
    datetime(2026, 3, 10, 12, 0, tzinfo=UTC),
    datetime(2026, 10, 27, 12, 0, tzinfo=UTC),
    datetime(2026, 11, 3, 12, 0, tzinfo=UTC),
    datetime(2026, 4, 6, 12, 0, tzinfo=UTC),  # 시드니 DST 종료(4/5) 직후
]


def _moved(record: PriceRecord, delta: timedelta, zone: tzinfo) -> PriceRecord:
    def at(value: datetime | None) -> datetime | None:
        return None if value is None else (value + delta).astimezone(zone)

    promo = record.promotion
    if promo is not None:
        promo = replace(promo, valid_from=at(promo.valid_from), valid_until=at(promo.valid_until))
    observed = at(record.observed_at)
    assert observed is not None
    return replace(
        record,
        observed_at=observed,
        valid_from=at(record.valid_from),
        valid_until=at(record.valid_until),
        promotion=promo,
    )


def _run(records: list[PriceRecord], now: datetime = N) -> ComparisonResult:
    return compare(ComparisonInput(P_ID, PRODUCTS, tuple(records)), now)


@settings(max_examples=150, deadline=None)
@given(inputs(), st.randoms(use_true_random=False))
def test_order_invariant_and_deterministic(records: list[PriceRecord], rnd: object) -> None:
    shuffled = list(records)
    rnd.shuffle(shuffled)  # type: ignore[attr-defined]
    assert _run(records) == _run(shuffled) == _run(records)
    # 같은 순간의 다른 오프셋 표현
    assert _run(records) == _run(records, N.astimezone(UTC))


@settings(max_examples=200, deadline=None)
@given(inputs(), st.sampled_from(INSTANTS), st.sampled_from(ZONES))
def test_dst_zone_representation_invariant(
    records: list[PriceRecord], instant: datetime, zone: tzinfo
) -> None:
    """같은 순간을 DST 시간대 벽시계로 표현해도(now·관측·기간 모두) 결과가 UTC 표현과 같다."""
    delta = instant - N
    in_utc = [_moved(r, delta, UTC) for r in records]
    in_zone = [_moved(r, delta, zone) for r in records]
    assert _run(in_zone, instant.astimezone(zone)) == _run(in_utc, instant.astimezone(UTC))


@settings(max_examples=150, deadline=None)
@given(inputs())
def test_stats_invariants(records: list[PriceRecord]) -> None:
    result = _run(records)
    by_id = {r.id: r for r in records}
    for g in result.groups:
        stores = {by_id[i].store_id for i in g.representatives}
        assert g.store_count == len(stores) == len(g.representatives)
        eligible = {
            r.store_id
            for r in result.records
            if r.excluded is None
            and r.comparison_type == g.comparison_type
            and r.bucket == g.bucket
        }
        assert stores == eligible  # 마트마다 정확히 1건
        if g.store_count >= 2:
            assert g.lowest is not None and g.average is not None and g.highest is not None
            assert 0 < g.lowest <= g.average <= g.highest
        else:
            assert g.lowest is None and g.average is None
    for r in result.records:
        if r.discount_rate is not None:
            assert 0 <= r.discount_rate < 1


@settings(max_examples=100, deadline=None)
@given(inputs(), st.integers(1, 1000))
def test_scale_invariance(records: list[PriceRecord], k: int) -> None:
    scaled = [
        replace(
            r,
            sale_price=r.sale_price * k,
            regular_price=None if r.regular_price is None else r.regular_price * k,
        )
        for r in records
    ]
    a, b = _run(records), _run(scaled)
    for ga, gb in zip(a.groups, b.groups, strict=True):
        assert ga.representatives == gb.representatives
        assert ga.sample == gb.sample
        for x, y in [(ga.lowest, gb.lowest), (ga.average, gb.average), (ga.single, gb.single)]:
            assert (x is None and y is None) or (x is not None and y == x * k)
    for ra, rb in zip(a.records, b.records, strict=True):
        assert ra.discount_rate == rb.discount_rate
    ca, cb = check_price(a, 1000), check_price(b, 1000 * k)
    assert ca.ratio_percent == cb.ratio_percent and ca.judgement == cb.judgement
    if ca.difference is not None:
        assert cb.difference == ca.difference * k


@settings(max_examples=150, deadline=None)
@given(inputs(), st.integers(1, 8), st.integers(10_001, 20_000))
def test_losing_duplicate_does_not_change_weight(
    records: list[PriceRecord], store_n: int, rid: int
) -> None:
    """같은 마트에 D1에서 확실히 지는 EXACT 일반가(7일 안 가장 이른 KST 날, 최고가)를 더해도
    그 마트에 이미 대표가 있으면 대표·표본·통계가 같다. 다른 묶음은 언제나 같다."""
    before = _run(records)
    loser = record(rid, store_n, MAX_PRICE, of=P, observed=N - timedelta(days=6, hours=23))
    after = _run([*records, loser])
    for gb, ga in zip(before.groups, after.groups, strict=True):
        has_rep = any(before.record(i).store_id == loser.store_id for i in gb.representatives)
        if (gb.comparison_type, gb.bucket) == (
            ComparisonType.EXACT,
            Bucket.REGULAR,
        ) and not has_rep:
            assert ga.store_count == gb.store_count + 1
            continue
        assert (ga.representatives, ga.sample, ga.lowest, ga.average, ga.single) == (
            gb.representatives,
            gb.sample,
            gb.lowest,
            gb.average,
            gb.single,
        )


@settings(max_examples=100, deadline=None)
@given(st.integers(1, 999_999), st.integers(1, MAX_PRICE))
def test_kg_and_g_equivalent(grams: int, price: int) -> None:
    as_g = product(quantity=str(grams), unit="g", base_quantity="100", base_unit="g")
    as_kg = replace(as_g, quantity=Decimal(grams) / 1000, quantity_unit="kg")
    a = compare(ComparisonInput(P_ID, (as_g,), (record(1, 1, price, of=as_g),)), N)
    b = compare(ComparisonInput(P_ID, (as_kg,), (record(1, 1, price, of=as_kg),)), N)
    assert a.records[0].value == b.records[0].value == Fraction(price * 100, grams)


@settings(max_examples=60, deadline=None)
@given(inputs(), st.integers(2, 10))
def test_base_quantity_scale(records: list[PriceRecord], k: int) -> None:
    """같은 차원에서 기준량을 k배 하면 비교 값만 k배, 대표·순위·표본은 같다."""
    bigger = replace(P, base_quantity=P.base_quantity * k)
    a = _run(records)
    b = compare(ComparisonInput(P_ID, (bigger, UNIT_KG, SIMILAR_G), tuple(records)), N)
    for ga, gb in zip(a.groups, b.groups, strict=True):
        assert ga.representatives == gb.representatives
        if ga.lowest is not None:
            assert gb.lowest == ga.lowest * k


def test_exact_bucket_has_only_base_product() -> None:
    result = _run([record(1, 1, 1000, of=UNIT_KG), record(2, 2, 1000, of=SIMILAR_G)])
    assert result.group(ComparisonType.EXACT, Bucket.REGULAR).store_count == 0


def test_productinfo_hashable_inputs() -> None:
    # 입력은 불변 dataclass다
    assert isinstance(P, ProductInfo)
    try:
        P.active = False  # type: ignore[misc]
    except AttributeError:
        pass
    else:  # pragma: no cover
        raise AssertionError("ProductInfo는 불변이어야 한다")
