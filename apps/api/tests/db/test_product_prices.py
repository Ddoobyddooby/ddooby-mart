"""T23 공개 가격 비교, 실제 DB와 5.4·5.16 대조."""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.db.connection import Conn as AppConn
from app.modules.comparison import engine
from app.modules.comparison.loader import load_comparison_input
from app.modules.comparison.model import ComparisonInput, ComparisonType, PriceType
from app.modules.comparison.output import decimal2
from app.modules.product.price_loader import load_public
from app.modules.product.price_service import get_prices
from app.modules.product.prices import ProductPrices
from app.modules.product.schemas import RegularSummary
from app.modules.promotion import service as promotion_service
from tests.comparison.factories import N
from tests.db.helpers import Conn, World, insert, product_values, revoke
from tests.db.test_price_api import Api, api, price_admin
from tests.db.test_product_search_prices import (
    TICK,
    WEEK,
    CountingConn,
    by_id,
    code_of,
    mapping,
    mixed,
    promotion,
    regular,
    search,
    store,
)
from tests.db.test_public_product_search_api import PUBLIC, region_code

__all__ = ["api", "mixed", "price_admin"]


def prices(conn: Conn, w: World, pid: UUID | None = None, now: datetime = N) -> ProductPrices:
    region = code_of(conn, w.region)
    old = conn.row_factory
    conn.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
    try:
        counted = CountingConn(conn)
        body = get_prices(cast(AppConn, counted), pid or w.product, region, now)
        assert counted.calls == 2
        return body
    finally:
        conn.row_factory = old


def test_http(api: Api) -> None:
    w = api.world()
    region = region_code(api, w)
    path = f"{PUBLIC}/{w.product}/prices"
    for url, params, status in [
        (path, {}, 422),
        (path, {"region": "a b"}, 422),
        (path, {"region": "unknown"}, 404),
        (f"{PUBLIC}/bad/prices", {"region": region}, 422),
        (f"{PUBLIC}/{uuid4()}/prices", {"region": region}, 404),
        (path, {"region": region}, 200),
    ]:
        response = api.client.get(url, params=params)
        assert response.status_code == status and response.headers["cache-control"] == "no-store"
    assert response.json()["groups"] == [] and response.json()["refresh_at"] is None
    api.ok_price(w, sale_price="1200")
    response = api.client.get(path, params={"region": region})
    assert response.json()["groups"][0]["value"] == "1000.00"
    for hidden in (
        "전단지",
        "label",
        "created_by",
        "가격 담당",
        w.sp,
        w.source,
        "excluded",
        "mapping",
        "note",
    ):
        assert hidden not in response.text
    for suffix in (w.product, "barcode/prices", "barcode/123"):
        assert "cache-control" not in api.client.get(f"{PUBLIC}/{suffix}").headers


@pytest.mark.parametrize("resource", ["regions", "products", "product-groups", "categories"])
def test_inactive(api: Api, resource: str) -> None:
    w = api.world()
    region = region_code(api, w)
    rid = {
        "regions": w.region,
        "products": w.product,
        "product-groups": w.group,
        "categories": w.category,
    }[resource]
    assert api.patch(resource, rid, {"active": False}).status_code == 200
    response = api.client.get(f"{PUBLIC}/{w.product}/prices", params={"region": region})
    assert response.status_code == 404 and response.headers["cache-control"] == "no-store"


def test_mixed(adb: Conn, mixed: dict[str, Any]) -> None:
    w = mixed["w"]
    body = prices(adb, w)
    assert [g.bucket for g in body.groups] == ["REGULAR", "PROMOTION", "MEMBER"]
    assert {p.price_id for p in body.groups[0].prices} == set(mixed["reps"].values())
    assert body.refresh_at == N + TICK and not body.past
    assert [i.id for i in body.similar.items if i.comparable] == [mixed["loose"]]
    assert {i.id for i in body.similar.items if i.value is None} == {mixed["net"], mixed["pack"]}
    assert prices(adb, w, mixed["loose"]).groups[0].average_sale_price is None
    for name in ("net", "pack"):
        other = prices(adb, w, mixed[name])
        assert other.value_kind == "PER_UNIT" and other.base_quantity == 1


def test_average_and_sample(adb: Conn, aworld: World) -> None:
    w = aworld
    regular(adb, w, w.store_a, w.sp_a, 2980, N)
    regular(adb, w, w.store_a, w.sp_a, 9000, N)
    first = prices(adb, w).groups[0]
    assert first.sample == "SINGLE" and first.average_sale_price is None
    b = regular(adb, w, w.store_b, w.sp_b, 3181, N)
    two = prices(adb, w).groups[0]
    assert two.sample == "LOW_SAMPLE" and two.average_sale_price == 3081
    regular(adb, w, w.store_b, w.sp_b, 3180, N, supersedes_id=b)
    c = store(adb, w.region, "세 번째")
    regular(adb, w, c, mapping(adb, c, w.product), 3380, N)
    three = prices(adb, w).groups[0]
    assert three.sample == "OK" and three.average_sale_price == 3180
    assert three.average == 2650 and len(three.prices) == 3


def test_past(adb: Conn, aworld: World) -> None:
    w = aworld

    def add(amount: int, age: timedelta, **kw: object) -> UUID:
        return regular(adb, w, w.store_a, w.sp_a, amount, N - age, **kw)

    add(900, WEEK * 3)
    valid = add(800, WEEK * 2)
    add(600, WEEK + TICK, quantity=Decimal(450))
    add(500, WEEK + TICK, valid_until=N - TICK)
    bad = add(100, WEEK + TICK)
    revoke(adb, w, add(200, WEEK + TICK, supersedes_id=bad))
    regular(adb, w, w.store_b, w.sp_b, 900, N - WEEK * 2)
    latest = regular(adb, w, w.store_b, w.sp_b, 700, N - WEEK)
    for now in (N - TICK, N):
        body = prices(adb, w, now=now)
        assert body.refresh_at == N + TICK
        assert [p.price_id for p in body.past] == [valid]
    after = prices(adb, w, now=N + TICK)
    assert not after.groups and after.refresh_at is None
    assert [p.price_id for p in after.past] == [latest, valid]
    assert all(not p.representative and p.freshness == "STALE" for p in after.past)
    adb.execute("update app.store_products set active=false where id=%s", (w.sp_a,))
    assert [p.price_id for p in prices(adb, w, now=N + TICK).past] == [latest]


def test_conditional_and_loader_parity(adb: Conn, aworld: World) -> None:
    w = aworld
    regular(adb, w, w.store_a, w.sp_a, 1200, N)
    regular(adb, w, w.store_a, w.sp_a2, 900, N)
    unit = insert(adb, "products", product_values(w.group, quantity=240))
    regular(adb, w, w.store_a, mapping(adb, w.store_a, unit), 1900, N, quantity=240)
    promo = promotion(adb, w, w.store_a, N - WEEK, N + TICK)
    regular(
        adb,
        w,
        w.store_a,
        w.sp_a,
        990,
        N - WEEK * 2,
        price_type="PROMOTION",
        promotion_id=promo,
        valid_from=N - timedelta(days=1),
        valid_until=N + WEEK,
    )

    def offer(kind: str, amount: int, **kw: object) -> None:
        regular(
            adb,
            w,
            w.store_a,
            w.sp_a,
            amount,
            N,
            price_type=kind,
            valid_from=N - WEEK,
            valid_until=N + WEEK,
            **kw,
        )

    for name, amount in [("가", 1000), ("나", 1100), ("가", 1200)]:
        offer("CARD", amount, conditions=Jsonb({"description": "카드", "card_issuer": name}))
        offer("MEMBER", amount, conditions=Jsonb({"description": name}))
    offer("BULK", 2000, conditions=Jsonb({"bundle_quantity": 2}))
    offer("MULTIBUY", 1200, buy_count=1, free_count=1)
    offer("CLEARANCE", 800)
    body = prices(adb, w)
    assert body.refresh_at == N + TICK
    assert [g.bucket for g in body.groups] == list(PriceType)
    assert all(g.average_sale_price is None for g in body.groups)
    deal = body.groups[1].prices[0]
    assert (deal.valid_from, deal.valid_until) == (N - timedelta(days=1), N + TICK)
    assert not any(g.bucket == "PROMOTION" for g in prices(adb, w, now=N + TICK).groups)
    for g in body.groups[2:4]:
        assert [(p.sale_price, p.representative) for p in g.prices] == [(1000, True), (1100, False)]
    bulk, multi = body.groups[4].prices[0], body.groups[5].prices[0]
    assert (bulk.sale_price, bulk.value, bulk.conditions.bundle_quantity) == (
        2000,
        Decimal("833.33"),
        2,
    )
    assert (multi.sale_price, multi.value, multi.buy_count, multi.free_count) == (1200, 500, 1, 1)
    original = load_comparison_input(adb, w.product, w.region, N)
    assert original is not None
    old = adb.row_factory
    adb.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
    try:
        public = load_public(cast(AppConn, adb), w.product, w.region, N).data
    finally:
        adb.row_factory = old
    assert engine.compare(original, N).groups == engine.compare(public, N).groups
    for g in body.groups:
        records = tuple(
            r for r in original.records if r.product_id == w.product and r.price_type == g.bucket
        )
        result = engine.compare(ComparisonInput(w.product, original.products, records), N)
        stats = result.group(ComparisonType.EXACT, engine.BUCKET_OF[g.bucket])
        assert stats.single is not None and g.value == decimal2(stats.single)
        assert {p.price_id for p in g.prices if p.representative} == set(stats.representatives)
        assert all(result.record(p.price_id).excluded is None for p in g.prices)


@pytest.mark.parametrize("brand", [None, "다른 브랜드"])
def test_related(adb: Conn, aworld: World, brand: str | None) -> None:
    w = aworld
    # 100g당 표시 값이 같아도 반올림 전에는 Z가 A보다 싸다.
    ids: list[UUID] = []
    for n in range(22):
        name = ["Z", "A"][n] if n < 2 else str(n)
        product = insert(
            adb,
            "products",
            product_values(
                w.group, name=name, brand=brand, quantity=50000, base_quantity=1000, base_unit="g"
            ),
        )
        sp = mapping(adb, w.store_a, product)
        ids.append(product)
        regular(adb, w, w.store_a, sp, 1000 + n, N, quantity=50000)
        if n == 0:
            regular(
                adb,
                w,
                w.store_a,
                sp,
                900,
                N,
                quantity=50000,
                price_type="MEMBER",
                conditions=Jsonb({"description": "회원"}),
                valid_from=N - WEEK,
                valid_until=N + TICK,
            )
    body = prices(adb, w)
    section = body.similar if brand else body.unit
    assert section.total == 22 and [i.id for i in section.items] == ids[:20]
    first, second = section.items[:2]
    assert first.value == second.value == Decimal("2.00")
    assert first.differs == (["brand"] if brand else [])
    assert first.regular.unit_price.value == 20
    assert first.regular == RegularSummary.model_validate(by_id(search(adb, w))[ids[0]]["regular"])
    assert first.on_deal and not second.on_deal and body.refresh_at == N + TICK
    later = prices(adb, w, now=N + TICK)
    assert not (later.similar if brand else later.unit).items[0].on_deal


def test_bunch(adb: Conn, aworld: World) -> None:
    w = aworld
    p = insert(
        adb,
        "products",
        product_values(w.group, product_type="FRESH", quantity=2, quantity_unit="bunch"),
    )
    regular(
        adb, w, w.store_a, mapping(adb, w.store_a, p), 3000, N, quantity=2, quantity_unit="bunch"
    )
    body = prices(adb, w, p)
    assert (body.base_quantity, body.base_unit, body.groups[0].value) == (1, "bunch", 1500)


def test_db_unavailable(client: TestClient) -> None:
    response = client.get(f"{PUBLIC}/{uuid4()}/prices", params={"region": "test"})
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"


def test_two_store_offers_have_no_sale_average(adb: Conn, aworld: World) -> None:
    w = aworld
    for sid, sp in ((w.store_a, w.sp_a), (w.store_b, w.sp_b)):
        promo = promotion(adb, w, sid, N - WEEK, N + WEEK)
        regular(
            adb, w, sid, sp, 900, N, price_type="PROMOTION", promotion_id=promo, regular_price=1200
        )
        regular(
            adb,
            w,
            sid,
            sp,
            800,
            N,
            price_type="MEMBER",
            conditions=Jsonb({"description": "가입"}),
            valid_from=N - WEEK,
            valid_until=N + WEEK,
        )
    groups = prices(adb, w).groups
    assert [g.bucket for g in groups] == ["PROMOTION", "MEMBER"]
    assert all(g.store_count == 2 and g.average_sale_price is None for g in groups)
    assert groups[0].prices[0].discount_rate == Decimal("25.0")


def loose_product(adb: Conn, w: World) -> UUID:
    return insert(
        adb,
        "products",
        product_values(
            w.group, name="양파", product_type="FRESH", quantity=None, quantity_unit=None
        ),
    )


def test_unconvertible_offer_and_home_parity(adb: Conn, aworld: World) -> None:
    w = aworld
    pid = loose_product(adb, w)
    a = mapping(adb, w.store_a, pid)
    b = mapping(adb, w.store_b, pid)
    promo = promotion(adb, w, w.store_a, N - WEEK, N + TICK)
    net = regular(
        adb,
        w,
        w.store_a,
        a,
        3900,
        N,
        price_type="PROMOTION",
        promotion_id=promo,
        quantity=1,
        quantity_unit="net",
    )
    alone = prices(adb, w, pid)
    (group,) = alone.groups
    (item,) = group.prices
    assert (item.price_id, item.sale_price, item.value, item.representative) == (
        net,
        3900,
        None,
        False,
    )
    assert group.sample == "NONE" and group.store_count == 0
    assert (group.value, group.lowest, group.highest, group.average, group.average_sale_price) == (
        None,
    ) * 5
    assert alone.refresh_at == N + TICK
    assert not prices(adb, w, pid, N + TICK).groups
    regular(adb, w, w.store_a, a, 1200, N, quantity=500, valid_until=N + timedelta(hours=2))
    assert by_id(search(adb, w))[pid]["on_deal"]
    related = prices(adb, w)
    assert related.similar.items[0].on_deal and related.refresh_at == N + TICK
    other = promotion(adb, w, w.store_b, N - WEEK, N + WEEK)
    grams = regular(
        adb, w, w.store_b, b, 1500, N, price_type="PROMOTION", promotion_id=other, quantity=500
    )
    member = regular(
        adb,
        w,
        w.store_a,
        a,
        3000,
        N,
        price_type="MEMBER",
        quantity=1,
        quantity_unit="net",
        conditions=Jsonb({"description": "회원"}),
        valid_from=N - WEEK,
        valid_until=N + WEEK,
    )
    body = prices(adb, w, pid)
    _, group, conditional = body.groups
    assert [(p.price_id, p.value, p.representative) for p in group.prices] == [
        (grams, 300, True),
        (net, None, False),
    ]
    assert (group.store_count, group.sample, group.value) == (1, "SINGLE", 300)
    assert conditional.prices[0].price_id == member and conditional.value is None
    code = code_of(adb, w.region)
    old = adb.row_factory
    adb.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
    try:
        home, _ = promotion_service.list_public(cast(AppConn, adb), code, N, None, 100)
    finally:
        adb.row_factory = old
    ids = {o["id"] for o in home if o["product_id"] == pid}
    assert ids == {net, grams, member}
    assert ids <= {p.price_id for g in body.groups for p in g.prices}


def test_latest_past_across_specs_and_future_start(adb: Conn, aworld: World) -> None:
    w = aworld
    pid = loose_product(adb, w)
    sp = mapping(adb, w.store_a, pid)
    regular(adb, w, w.store_a, sp, 3000, N - WEEK * 3, quantity=300)
    latest = regular(adb, w, w.store_a, sp, 4000, N - WEEK * 2, quantity=500)
    regular(adb, w, w.store_a, sp, 2000, N - WEEK - TICK, quantity=500, valid_from=N + TICK)
    assert [p.price_id for p in prices(adb, w, pid).past] == [latest]
    regular(adb, w, w.store_a, sp, 1300, N, quantity=300)
    rep = regular(adb, w, w.store_a, sp, 1500, N, quantity=500)
    assert [p.price_id for p in prices(adb, w, pid).groups[0].prices] == [rep]


def test_related_open_period_and_regular_expiry(adb: Conn, aworld: World) -> None:
    w = aworld
    regular(adb, w, w.store_a, w.sp_a2, 1200, N, valid_until=N + TICK)
    regular(
        adb,
        w,
        w.store_a,
        w.sp_a2,
        900,
        N,
        price_type="MEMBER",
        conditions=Jsonb({"description": "회원"}),
        valid_from=N - WEEK,
    )
    regular(
        adb,
        w,
        w.store_a,
        w.sp_a2,
        800,
        N,
        price_type="MEMBER",
        quantity=1,
        quantity_unit="net",
        conditions=Jsonb({"description": "회원"}),
        valid_from=N - WEEK,
    )
    body = prices(adb, w)
    assert not body.similar.items[0].on_deal
    assert body.refresh_at == N + TICK
    assert prices(adb, w, now=N + TICK).similar.total == 0
    assert [p.sale_price for p in prices(adb, w, w.product2).groups[1].prices] == [900]


def test_tied_values_and_best_record(adb: Conn, aworld: World) -> None:
    w = aworld
    lo, hi = sorted([uuid4(), uuid4()])
    regular(adb, w, w.store_b, w.sp_b, 1200, N, id=lo)
    regular(adb, w, w.store_a, w.sp_a, 1200, N, id=hi)
    z, a = sorted([uuid4(), uuid4()])
    for pid, name in ((z, "Z"), (a, "A")):
        insert(adb, "products", product_values(w.group, id=pid, name=name, quantity=240))
        s1, s2 = mapping(adb, w.store_a, pid), mapping(adb, w.store_b, pid)
        first, last = sorted([uuid4(), uuid4()])
        regular(adb, w, w.store_a, s1, 3600, N, id=first, quantity=240)
        regular(adb, w, w.store_b, s2, 2400, N, id=last, quantity=240)
    body = prices(adb, w)
    assert [p.price_id for p in body.groups[0].prices] == [hi, lo]
    assert [(i.name, i.value) for i in body.unit.items] == [("A", 1000), ("Z", 1000)]


def test_public_loader_requires_aware_now(adb: Conn, aworld: World) -> None:
    old = adb.row_factory
    adb.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
    try:
        with pytest.raises(ValueError, match="시간대"):
            load_public(cast(AppConn, adb), aworld.product, aworld.region, N.replace(tzinfo=None))
    finally:
        adb.row_factory = old
