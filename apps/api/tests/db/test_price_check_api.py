"""T25 가격 체크(계약 5.18). 실제 DB에서 5.4 `check_price`·5.17 가격 목록과 대조한다."""

import logging
import time
from collections.abc import Iterator
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.core.errors import AppError
from app.db.connection import Conn as AppConn
from app.modules.comparison import engine
from app.modules.comparison.model import Bucket, ComparisonInput, ComparisonType
from app.modules.comparison.output import decimal2, won
from app.modules.comparison.price_check import check_price
from app.modules.product.checks import PriceCheck, PriceCheckRequest
from app.modules.product.price_loader import load_public
from app.modules.product.price_service import check
from app.modules.product.prices import ProductPrices
from tests.comparison.factories import N
from tests.db.helpers import (
    Conn,
    World,
    insert,
    insert_many,
    price_values,
    product_values,
    revoke,
)
from tests.db.test_price_api import Api, api, price_admin
from tests.db.test_product_prices import prices
from tests.db.test_product_search_prices import (
    TICK,
    WEEK,
    CountingConn,
    code_of,
    mapping,
    mixed,
    promotion,
    regular,
    store,
)
from tests.db.test_public_product_search_api import region_code

__all__ = ["api", "mixed", "price_admin"]

PATH = "/api/v1/price-check"


def body(
    conn: Conn,
    w: World,
    amount: str,
    quantity: str | None = None,
    unit: str | None = None,
    pid: UUID | None = None,
) -> PriceCheckRequest:
    return PriceCheckRequest.model_validate(
        {
            "region": code_of(conn, w.region),
            "product_id": str(pid or w.product),
            "amount": amount,
            "quantity": quantity,
            "quantity_unit": unit,
        }
    )


def run(conn: Conn, request: PriceCheckRequest, now: datetime = N) -> PriceCheck:
    old = conn.row_factory
    conn.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
    try:
        counted = CountingConn(conn)
        result = check(cast(AppConn, counted), request, now)
        # 지역 1 + 상품·기록 1. 기록·마트·상품 수와 무관하다
        assert counted.calls == 2
        return result
    finally:
        conn.row_factory = old


def checked(
    conn: Conn,
    w: World,
    amount: str,
    quantity: str | None = None,
    unit: str | None = None,
    pid: UUID | None = None,
    now: datetime = N,
) -> PriceCheck:
    result = run(conn, body(conn, w, amount, quantity, unit, pid), now)
    assert result.store_count == len(result.prices)
    return result


def rejected(
    conn: Conn,
    w: World,
    amount: str,
    quantity: str | None = None,
    unit: str | None = None,
    pid: UUID | None = None,
) -> tuple[list[str | int], str]:
    with pytest.raises(AppError) as raised:
        run(conn, body(conn, w, amount, quantity, unit, pid))
    assert raised.value.status_code == 422 and raised.value.code == "VALIDATION_ERROR"
    [detail] = raised.value.details
    return detail.loc, detail.type


def stats(snapshot: ProductPrices, bucket: str = "REGULAR") -> Any:
    return next((g for g in snapshot.groups if g.bucket == bucket), None)


def summary(result: PriceCheck) -> tuple[object, ...]:
    return (
        result.sample,
        result.store_count,
        result.value,
        result.lowest,
        result.highest,
        result.average,
        result.ratio_percent,
        result.judgement,
        result.difference,
    )


def add_stores(conn: Conn, w: World, sales: list[int], hours: int = 1) -> list[UUID]:
    """기준 상품(120g)에 새 마트마다 일반가 1건씩."""
    made: list[UUID] = []
    for i, sale in enumerate(sales):
        s = store(conn, w.region, f"S{i}-{uuid4().hex[:6]}")
        made.append(
            regular(conn, w, s, mapping(conn, s, w.product), sale, N - timedelta(hours=hours))
        )
    return made


# ── 0·1·2·3곳 ──


def test_store_counts(adb: Conn, aworld: World) -> None:
    w = aworld
    empty = checked(adb, w, "1000")
    assert summary(empty) == ("NONE", 0, None, None, None, None, None, None, None)
    assert (empty.mode, empty.input, empty.prices, empty.deals) == ("AMOUNT", 1000, [], [])
    assert (empty.value_kind, empty.base_quantity, empty.base_unit) == ("UNIT_PRICE", 100, "g")

    add_stores(adb, w, [1200])
    one = checked(adb, w, "1000")
    assert summary(one) == ("SINGLE", 1, 1200, None, None, None, None, None, -200)

    add_stores(adb, w, [1500])
    two = checked(adb, w, "1000")
    assert summary(two) == ("LOW_SAMPLE", 2, None, 1200, 1500, Decimal("1350.00"),
                            Decimal("-25.9"), "LOWEST", -200)  # fmt: skip

    add_stores(adb, w, [1800])
    three = checked(adb, w, "1600")
    assert summary(three) == ("OK", 3, None, 1200, 1800, Decimal("1500.00"),
                              Decimal("6.7"), "ABOVE_AVERAGE", 400)  # fmt: skip
    # 비교한 값이 낮은 순
    assert [p.sale_price for p in three.prices] == [1200, 1500, 1800]
    assert all(p.representative and p.price_type == "REGULAR" for p in three.prices)


@pytest.mark.parametrize(
    ("amount", "judgement", "difference", "ratio"),
    [
        ("999", "LOWEST", -1, "-33.4"),
        ("1000", "LOWEST", 0, "-33.3"),
        ("1001", "BELOW_AVERAGE", 1, "-33.3"),
        ("1499", "BELOW_AVERAGE", 499, "-0.1"),
        ("1500", "AVERAGE", 500, "0.0"),
        ("1501", "ABOVE_AVERAGE", 501, "0.1"),
        ("1999", "ABOVE_AVERAGE", 999, "33.3"),
        ("2000", "ABOVE_AVERAGE", 1000, "33.3"),
        ("2001", "HIGHEST", 1001, "33.4"),
    ],
)
def test_judgement_boundaries(
    adb: Conn, aworld: World, amount: str, judgement: str, difference: int, ratio: str
) -> None:
    add_stores(adb, aworld, [1000, 1500, 2000])
    result = checked(adb, aworld, amount)
    assert (result.judgement, result.difference, result.ratio_percent) == (
        judgement,
        difference,
        Decimal(ratio),
    )
    assert (result.lowest, result.average, result.highest) == (1000, Decimal("1500.00"), 2000)


def test_average_is_not_rounded_before_judgement(adb: Conn, aworld: World) -> None:
    # 평균 1000.666...: 표시는 1000.67, 1001은 평균보다 위(최고와 같음), 비율은 0.0
    add_stores(adb, aworld, [1000, 1001, 1001])
    above = checked(adb, aworld, "1001")
    assert (above.average, above.judgement, above.ratio_percent) == (
        Decimal("1000.67"),
        "ABOVE_AVERAGE",
        Decimal("0.0"),
    )
    below = checked(adb, aworld, "1000")
    assert (below.judgement, below.difference) == ("LOWEST", 0)


# ── 5.17과 같은 자료 ──


def test_matches_product_prices(adb: Conn, mixed: dict[str, Any]) -> None:
    """같은 마트 여러 건·정정·철회·168시간·다른 지역·비활성 마트·행사·회원가가 섞인 자료."""
    w = mixed["w"]
    snapshot = prices(adb, w)
    regular_group = stats(snapshot)
    requests: list[tuple[str, str | None, str | None]] = [
        ("1000", None, None),
        ("900", "120", "g"),
        ("7500", "1", "kg"),
    ]
    for amount, quantity, unit in requests:
        result = checked(adb, w, amount, quantity, unit)
        assert result.prices == regular_group.prices
        assert {p.price_id for p in result.prices} == set(mixed["reps"].values())
        assert (result.sample, result.store_count) == (
            regular_group.sample,
            regular_group.store_count,
        )
        # 행사·조건부는 묶음 순서대로 참고로만
        assert result.deals == [p for g in snapshot.groups[1:] for p in g.prices]
        assert [p.price_type for p in result.deals] == ["PROMOTION", "MEMBER"]
        assert (result.value_kind, result.base_quantity, result.base_unit) == (
            snapshot.value_kind,
            snapshot.base_quantity,
            snapshot.base_unit,
        )
    unit = checked(adb, w, "900", "120", "g")
    # 단위가격 모드의 통계는 5.17 REGULAR 통계와 같다
    assert (unit.mode, unit.lowest, unit.highest, unit.average) == (
        "UNIT_PRICE",
        regular_group.lowest,
        regular_group.highest,
        regular_group.average,
    )
    assert unit.input == Decimal("750.00")
    amount = checked(adb, w, "1000")
    # 원 모드는 같은 대표의 판매가. 평균을 원으로 반올림하면 5.17 average_sale_price와 같다
    sales = [p.sale_price for p in regular_group.prices]
    assert (amount.lowest, amount.highest) == (min(sales), max(sales))
    assert won(Fraction(amount.average or 0)) == regular_group.average_sale_price
    assert amount.average == decimal2(Fraction(sum(sales)) / len(sales))


def test_matches_check_price_engine(adb: Conn, mixed: dict[str, Any]) -> None:
    """응답의 판단이 같은 스냅숏의 REGULAR 기록으로 5.4 엔진을 직접 부른 값과 같다."""
    w = mixed["w"]
    old = adb.row_factory
    adb.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
    try:
        snapshot = load_public(cast(AppConn, adb), w.product, w.region, N)
    finally:
        adb.row_factory = old
    base = next(p for p in snapshot.data.products if p.id == w.product)
    records = tuple(
        r for r in snapshot.data.records if r.product_id == base.id and r.price_type == "REGULAR"
    )
    result = engine.compare(ComparisonInput(base.id, (base,), records), N)
    group = result.group(ComparisonType.EXACT, Bucket.REGULAR)
    for amount in (600, 933, 1300):
        expected = check_price(result, amount)
        got = checked(adb, w, str(amount))
        assert {p.price_id for p in got.prices} == set(group.representatives)
        assert (got.judgement, got.store_count, got.difference) == (
            expected.judgement,
            expected.store_count,
            expected.difference,
        )


def test_deal_only_has_no_judgement(adb: Conn, mixed: dict[str, Any]) -> None:
    result = checked(adb, mixed["w"], "800", pid=mixed["deal_only"])
    assert summary(result) == ("NONE", 0, None, None, None, None, None, None, None)
    assert result.prices == [] and [p.price_type for p in result.deals] == ["CARD"]
    assert result.refresh_at == N + timedelta(days=3)


# ── 규격 없는 상품·단·망·팩·환산 불가 ──


def test_loose_product_needs_quantity(adb: Conn, mixed: dict[str, Any]) -> None:
    w, loose = mixed["w"], mixed["loose"]
    assert rejected(adb, w, "2500", pid=loose) == (["body", "quantity"], "quantity_required")
    # A 2500원/500g(100g 500), B 3000원/500g(100g 600)
    grams = checked(adb, w, "2600", "500", "g", pid=loose)
    kilos = checked(adb, w, "5200", "1", "kg", pid=loose)
    assert summary(grams) == summary(kilos)
    assert (grams.mode, grams.input, grams.judgement) == ("UNIT_PRICE", Decimal("520.00"),
                                                          "BELOW_AVERAGE")  # fmt: skip
    assert (grams.lowest, grams.highest, grams.average, grams.difference) == (
        Decimal("500.00"),
        Decimal("600.00"),
        Decimal("550.00"),
        Decimal("20.00"),
    )
    for unit in ("ea", "mL", "L"):
        assert rejected(adb, w, "2500", "1", unit, pid=loose) == (
            ["body", "quantity_unit"],
            "unit_incompatible",
        )


def test_loose_records_that_cannot_compare_stay_out(adb: Conn, mixed: dict[str, Any]) -> None:
    """무게가 다른 기록은 함께 비교하고, 무게를 알 수 없는 기록은 마트 수와 목록에 넣지 않는다."""
    w, loose = mixed["w"], mixed["loose"]
    kg = store(adb, w.region, "킬로마트")
    regular(adb, w, kg, mapping(adb, kg, loose), 4800, N - timedelta(hours=1),
            quantity=Decimal(1), quantity_unit="kg")  # fmt: skip
    net = store(adb, w.region, "망마트")
    regular(adb, w, net, mapping(adb, net, loose), 10, N - timedelta(hours=1),
            quantity=Decimal(1), quantity_unit="net")  # fmt: skip
    result = checked(adb, w, "2600", "500", "g", pid=loose)
    assert result.store_count == 3 and len(result.prices) == 3
    assert net not in {p.store_id for p in result.prices}
    assert [p.value for p in result.prices] == [Decimal("480.00"), Decimal("500.00"),
                                                Decimal("600.00")]  # fmt: skip
    assert stats(prices(adb, w, loose)).prices == result.prices
    # 기록이 모두 망이면 비교할 일반가가 없다
    none = checked(adb, w, "2500", "500", "g", pid=mixed["loose_net"])
    assert summary(none) == ("NONE", 0, None, None, None, None, None, None, None)
    assert none.prices == []


@pytest.mark.parametrize("name", ["net", "pack"])
def test_per_unit_product(adb: Conn, mixed: dict[str, Any], name: str) -> None:
    w, pid = mixed["w"], mixed[name]
    result = checked(adb, w, "3200", pid=pid)
    snapshot = prices(adb, w, pid)
    assert (result.mode, result.value_kind, result.base_quantity) == ("AMOUNT", "PER_UNIT", 1)
    assert result.base_unit == snapshot.base_unit == name
    assert result.prices == stats(snapshot).prices and result.store_count == 2
    for unit in ("g", "ea"):
        assert rejected(adb, w, "3000", "1", unit, pid=pid) == (
            ["body", "quantity_unit"],
            "unit_incompatible",
        )


def test_standard_product_with_quantity(adb: Conn, aworld: World) -> None:
    add_stores(adb, aworld, [1200, 1500])
    # 120g 상품을 240g에 2000원으로 봤다 → 100g 833.33
    result = checked(adb, aworld, "2000", "240", "g")
    assert (result.mode, result.input, result.lowest) == (
        "UNIT_PRICE",
        Decimal("833.33"),
        Decimal("1000.00"),
    )
    assert (result.judgement, result.difference) == ("LOWEST", Decimal("-166.67"))
    for quantity, unit in (("0", "g"), ("0.000", "g"), ("120", None), (None, "g")):
        assert rejected(adb, aworld, "1000", quantity, unit) == (
            ["body", "quantity"],
            "invalid_quantity",
        )


# ── 정정·철회·비활성·168시간 ──


def test_correction_revoke_inactive_and_window(adb: Conn, aworld: World) -> None:
    w = aworld
    a = regular(adb, w, w.store_a, w.sp_a, 1000, N - timedelta(hours=1))
    regular(adb, w, w.store_a, w.sp_a, 1300, N - timedelta(hours=1), supersedes_id=a)
    revoke(adb, w, regular(adb, w, w.store_b, w.sp_b, 500, N - timedelta(hours=1)))
    edge = store(adb, w.region, "경계마트")
    regular(adb, w, edge, mapping(adb, edge, w.product), 1100, N - WEEK)
    old = store(adb, w.region, "지난마트")
    regular(adb, w, old, mapping(adb, old, w.product), 100, N - WEEK - TICK)
    off = store(adb, w.region, "닫힌마트")
    regular(adb, w, off, mapping(adb, off, w.product), 100, N - timedelta(hours=1))
    adb.execute("update app.stores set active = false where id = %s", (off,))
    result = checked(adb, w, "1200")
    assert [p.sale_price for p in result.prices] == [1100, 1300]
    assert result.refresh_at == N + TICK  # 168시간 정각 기록이 다음 순간 빠진다
    later = checked(adb, w, "1200", now=N + TICK)
    assert [p.sale_price for p in later.prices] == [1300]


def test_inactive_product_or_region_is_404(adb: Conn, aworld: World) -> None:
    w = aworld
    with pytest.raises(AppError) as raised:
        run(adb, body(adb, w, "1000", pid=uuid4()))
    assert raised.value.status_code == 404
    request = body(adb, w, "1000", "0", "g")  # 상품을 읽기 전에는 양을 판단하지 않는다
    adb.execute("update app.products set active = false where id = %s", (w.product,))
    with pytest.raises(AppError) as raised:
        run(adb, request)
    assert raised.value.status_code == 404
    adb.execute("update app.regions set active = false where id = %s", (w.region,))
    with pytest.raises(AppError) as raised:
        run(adb, request)
    assert raised.value.status_code == 404


# ── refresh_at ──


def test_refresh_at_covers_only_prices_and_deals(adb: Conn, aworld: World) -> None:
    w = aworld
    regular(adb, w, w.store_a, w.sp_a, 1000, N - timedelta(hours=1))
    # 다른 상품(5.17 unit·similar)의 더 이른 만료는 보지 않는다
    other = insert(adb, "products", product_values(w.group, quantity=Decimal(240)))
    regular(adb, w, w.store_a, mapping(adb, w.store_a, other), 1500, N - timedelta(hours=100),
            quantity=Decimal(240))  # fmt: skip
    assert prices(adb, w).refresh_at == N - timedelta(hours=100) + WEEK + TICK
    assert checked(adb, w, "1000").refresh_at == N - timedelta(hours=1) + WEEK + TICK
    promo = promotion(adb, w, w.store_b, N - timedelta(days=1), N + timedelta(hours=5))
    regular(adb, w, w.store_b, w.sp_b, 800, N - timedelta(hours=1), price_type="PROMOTION",
            promotion_id=promo)  # fmt: skip
    result = checked(adb, w, "1000")
    assert result.refresh_at == N + timedelta(hours=5)
    assert [p.price_type for p in result.deals] == ["PROMOTION"] and result.store_count == 1


def test_query_count_and_speed(adb: Conn, aworld: World) -> None:
    """상품군 200개 x 마트 5곳. 쿼리 2번(run이 확인), 통계가 있을 때와 없을 때 모두 빠르다."""
    w = aworld
    stores = [store(adb, w.region, f"속도{i}") for i in range(5)]
    spec = {w.product: Decimal(120)}
    for i in range(199):
        spec[insert(adb, "products", product_values(w.group, quantity=Decimal(100 + i)))] = Decimal(
            100 + i
        )
    maps = {(s, p): mapping(adb, s, p) for s in stores for p in spec}
    started = time.perf_counter()
    empty = checked(adb, w, "1000")
    empty_ms = (time.perf_counter() - started) * 1000
    assert empty.sample == "NONE"
    rows = [
        price_values(
            w,
            store_id=s,
            store_product_id=maps[(s, p)],
            sale_price=1000 + i * 10 + j,
            quantity=quantity,
            quantity_unit="g",
            observed_at=N - timedelta(hours=1 + j),
        )
        for i, s in enumerate(stores)
        for p, quantity in spec.items()
        for j in range(3)
    ]
    insert_many(adb, "price_records", rows)
    started = time.perf_counter()
    full = checked(adb, w, "1000")
    full_ms = (time.perf_counter() - started) * 1000
    assert full.sample == "OK" and full.store_count == 5
    print(f"price-check: empty {empty_ms:.1f}ms, {len(rows)} records {full_ms:.1f}ms")
    assert empty_ms < 1000 and full_ms < 2000


# ── HTTP ──


@pytest.fixture
def http(api: Api) -> Iterator[tuple[Api, dict[str, Any]]]:
    w = api.world()
    base = {"region": region_code(api, w), "product_id": w.product, "amount": "1000"}
    api.ok_price(w, sale_price="1200")
    yield api, base


def post(api: Api, payload: dict[str, Any]) -> Any:
    return api.client.post(PATH, json=payload)


def test_http_status_and_no_store(http: tuple[Api, dict[str, Any]]) -> None:
    api, base = http
    for payload, status in [
        (base, 200),
        ({**base, "region": "unknown"}, 404),
        ({**base, "product_id": str(uuid4())}, 404),
        ({**base, "amount": "0"}, 422),
    ]:
        response = post(api, payload)
        assert response.status_code == status, response.text
        assert response.headers["cache-control"] == "no-store"
    for method in ("get", "put", "delete"):
        response = getattr(api.client, method)(PATH)
        assert response.status_code == 405 and response.headers["cache-control"] == "no-store"
        assert "POST" in response.headers["allow"]
    assert api.client.post(f"{PATH}/x", json=base).headers["cache-control"] == "no-store"
    ok = post(api, base).json()
    picked = (ok["sample"], ok["value"], ok["difference"], ok["input"])
    assert picked == ("SINGLE", "1200", "-200", "1000")
    for hidden in ("전단지", "label", "created_by", "excluded", "mapping", "note"):
        assert hidden not in str(ok)


FORMAT_CASES: list[tuple[str, object]] = [
    ("amount", 1290),
    ("amount", 12.9),
    ("amount", True),
    ("amount", None),
    ("amount", "12.90"),
    ("amount", "1E+3"),
    ("amount", "NaN"),
    ("amount", "Infinity"),
    ("amount", "1,290"),
    ("amount", "\uff11\uff12\uff19\uff10"),
    ("amount", " 1290"),
    ("amount", "1290 "),
    ("amount", "1290\n"),
    ("amount", "+1290"),
    ("amount", ""),
    ("amount", ".5"),
    ("amount", "9" * 41),
    ("amount", "9" * 100000),
    ("quantity", 500),
    ("quantity", "1E+3"),
    ("quantity", "NaN"),
    ("quantity", "1,000"),
    ("quantity", "\uff15\uff10\uff10"),
    ("quantity", " 500"),
    ("quantity", "500\n"),
    ("quantity", "-1"),
    ("quantity", "500.0001"),
    ("quantity", "1234567890"),
    ("quantity", ".5"),
    ("quantity", "5."),
    ("quantity_unit", "bunch"),
    ("quantity_unit", "KG"),
    ("region", "a b"),
    ("product_id", "bad"),
]


@pytest.mark.parametrize(("field", "value"), FORMAT_CASES)
def test_format_errors(http: tuple[Api, dict[str, Any]], field: str, value: object) -> None:
    api, base = http
    payload = {**base, "quantity": "500", "quantity_unit": "g", field: value}
    started = time.perf_counter()
    response = post(api, payload)
    assert time.perf_counter() - started < 1
    assert response.status_code == 422 and response.headers["cache-control"] == "no-store"
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert [d["loc"] for d in error["details"]] == [["body", field]]
    assert "input" not in error["details"][0]


@pytest.mark.parametrize(
    ("amount", "status"),
    [
        ("-1", 422),
        ("0", 422),
        ("1", 200),
        ("99999999", 200),
        ("100000000", 422),
        ("9" * 40, 422),
        ("0" * 36 + "1000", 200),  # 40자, 앞자리 0은 값으로 정규화
    ],
)
def test_amount_range(http: tuple[Api, dict[str, Any]], amount: str, status: int) -> None:
    api, base = http
    response = post(api, {**base, "amount": amount})
    assert response.status_code == status, response.text
    if status == 422:
        [detail] = response.json()["error"]["details"]
        assert (detail["loc"], detail["type"]) == (["body", "amount"], "invalid_amount")


def test_unknown_and_missing_fields(http: tuple[Api, dict[str, Any]]) -> None:
    api, base = http
    response = post(api, {**base, "store_id": "x"})
    [detail] = response.json()["error"]["details"]
    assert (detail["loc"], detail["type"]) == (["body", "store_id"], "extra_forbidden")
    for field in ("region", "product_id", "amount"):
        response = post(api, {k: v for k, v in base.items() if k != field})
        [detail] = response.json()["error"]["details"]
        assert (detail["loc"], detail["type"]) == (["body", field], "missing")
    assert post(api, {**base, "quantity": None, "quantity_unit": None}).status_code == 200
    response = api.client.post(PATH, content=b"{", headers={"content-type": "application/json"})
    assert response.status_code == 422 and response.headers["cache-control"] == "no-store"


def test_domain_errors_over_http(http: tuple[Api, dict[str, Any]]) -> None:
    api, base = http
    for extra, loc, kind in [
        ({"quantity": "0", "quantity_unit": "g"}, ["body", "quantity"], "invalid_quantity"),
        ({"quantity": "120"}, ["body", "quantity"], "invalid_quantity"),
        ({"quantity_unit": "g"}, ["body", "quantity"], "invalid_quantity"),
        ({"quantity": "1", "quantity_unit": "mL"}, ["body", "quantity_unit"], "unit_incompatible"),
    ]:
        response = post(api, {**base, **extra})
        assert response.status_code == 422 and response.headers["cache-control"] == "no-store"
        [detail] = response.json()["error"]["details"]
        assert (detail["loc"], detail["type"]) == (loc, kind)
    loose = api.product(api.group(api.category()), product_type="FRESH", quantity=None,
                        quantity_unit=None)  # fmt: skip
    response = post(api, {**base, "product_id": loose})
    [detail] = response.json()["error"]["details"]
    assert (detail["loc"], detail["type"]) == (["body", "quantity"], "quantity_required")


def test_input_is_not_logged_or_echoed(
    http: tuple[Api, dict[str, Any]], caplog: pytest.LogCaptureFixture
) -> None:
    api, base = http
    amount, quantity = "73519", "864.25"
    caplog.set_level(logging.DEBUG)
    payloads = [
        {**base, "amount": amount},
        {**base, "amount": amount, "quantity": quantity, "quantity_unit": "g"},
        {**base, "amount": amount, "quantity": quantity},
        {**base, "amount": amount, "quantity": quantity, "quantity_unit": "mL"},
        {**base, "amount": amount + "1" * 10, "quantity": quantity, "quantity_unit": "g"},
        {**base, "amount": amount, "quantity": quantity + "1", "quantity_unit": "g"},
        {**base, "amount": amount, "quantity": quantity, "quantity_unit": "g", "x": quantity},
    ]
    for payload in payloads:
        response = post(api, payload)
        text = response.text
        if response.status_code != 200:
            assert amount not in text and quantity not in text, text
    assert amount not in caplog.text and quantity not in caplog.text


def test_db_unavailable(client: TestClient) -> None:
    payload = {"region": "test", "product_id": str(uuid4()), "amount": "73519"}
    response = client.post(PATH, json=payload)
    assert response.status_code == 503 and response.headers["cache-control"] == "no-store"
    assert "73519" not in response.text
