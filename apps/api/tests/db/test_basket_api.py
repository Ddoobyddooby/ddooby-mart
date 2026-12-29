"""T33 장바구니 마트별 총액(계약 5.22). 실제 DB에서 5.17과 대조한다."""

import logging
import random
import time
from datetime import datetime, timedelta
from decimal import Decimal, localcontext
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.core.errors import AppError
from app.db.connection import Conn as AppConn
from app.modules.product.basket import BasketComparison, BasketLine, BasketRequest, BasketStore
from app.modules.product.basket_service import compare_basket
from app.modules.product.price_loader import load_basket
from app.modules.product.prices import StorePrice
from tests.comparison.factories import N
from tests.db.helpers import (
    Conn,
    World,
    check_speed,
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

PATH = "/api/v1/basket-comparison"
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


def basket(
    conn: Conn, w: World, items: list[tuple[UUID, int]], now: datetime = N
) -> BasketComparison:
    request = BasketRequest.model_validate_json(
        BasketRequest.model_construct(
            region=code_of(conn, w.region),
            items=[{"product_id": str(p), "quantity": q} for p, q in items],  # pyright: ignore[reportArgumentType]
        ).model_dump_json(warnings=False)
    )
    old = conn.row_factory
    conn.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
    try:
        counted = CountingConn(conn)
        result = compare_basket(cast(AppConn, counted), request, now)
        # 지역 1 + 상품·기록·마트 1. 상품·마트·기록 수와 무관하다
        assert counted.calls == 2
    finally:
        conn.row_factory = old
    invariants(result, items)
    return result


def invariants(result: BasketComparison, items: list[tuple[UUID, int]]) -> None:
    assert result.item_count == len(items)
    assert [i.product_id for i in result.items] == [p for p, _ in items]
    for s in result.stores:
        assert [(ln.product_id, ln.quantity) for ln in s.lines] == items
        priced = [ln.price for ln in s.lines if ln.price is not None]
        assert s.priced_count == len(priced) and s.complete == (len(priced) == len(items))
        assert s.total == (sum(p.subtotal for p in priced) if priced else None)
        assert s.oldest_observed_at == min((p.observed_at for p in priced), default=None)
        assert any(ln.price or ln.past or ln.offers for ln in s.lines)
        for ln in s.lines:
            assert ln.price is None or ln.past is None
            if ln.price is not None:
                assert ln.price.subtotal == ln.price.sale_price * ln.quantity
                assert ln.price.price_id not in {o.price_id for o in ln.offers}
        if not s.complete:
            assert s.lowest is False and s.difference is None


def at(result: BasketComparison, store_id: UUID) -> BasketStore:
    return next(s for s in result.stores if s.store_id == store_id)


def line(conn: Conn, w: World, quantity: int = 1, now: datetime = N) -> BasketLine:
    """기준 상품 1개를 담았을 때 A마트의 줄."""
    return at(basket(conn, w, [(w.product, quantity)], now), w.store_a).lines[0]


def promo_price(
    conn: Conn,
    w: World,
    sale: int,
    observed: datetime = N - HOUR,
    *,
    start: datetime = N - DAY,
    end: datetime = N + DAY,
    limit: int | None = None,
    **kw: object,
) -> UUID:
    made = promotion(conn, w, w.store_a, start, end)
    if limit is not None:
        kw["conditions"] = Jsonb({"purchase_limit": limit})
    return regular(
        conn, w, w.store_a, w.sp_a, sale, observed, price_type="PROMOTION", promotion_id=made, **kw
    )


def member(conn: Conn, w: World, sale: int, name: str = "회원", **kw: object) -> UUID:
    values: dict[str, object] = {
        "price_type": "MEMBER",
        "conditions": Jsonb({"description": name}),
        "valid_from": N - DAY,
        "valid_until": N + DAY,
        **kw,
    }
    return regular(conn, w, w.store_a, w.sp_a, sale, N - HOUR, **values)


def used(ln: BasketLine) -> tuple[UUID, str] | None:
    return None if ln.price is None else (ln.price.price_id, ln.price.price_type)


# ── 행사가와 일반가 ──


def test_promotion_wins_even_when_regular_is_cheaper(adb: Conn, aworld: World) -> None:
    w = aworld
    plain = regular(adb, w, w.store_a, w.sp_a, 900, N - HOUR)
    assert used(line(adb, w)) == (plain, "REGULAR")
    deal = promo_price(adb, w, 1000)
    got = line(adb, w, 3)
    assert used(got) == (deal, "PROMOTION") and got.offers == []
    assert got.price is not None
    assert (got.price.sale_price, got.price.subtotal, got.price.valid_until) == (
        1000,
        3000,
        N + DAY,
    )
    assert (got.price.source_type, got.price.freshness) == ("MANUAL", "FRESH")


def test_promotion_period_boundaries(adb: Conn, aworld: World) -> None:
    w = aworld
    plain = regular(adb, w, w.store_a, w.sp_a, 1200, N - DAY)
    deal = promo_price(adb, w, 1000, N - DAY, start=N, end=N + HOUR)
    for now, expected in [
        (N - TICK, plain),
        (N, deal),
        (N + HOUR - TICK, deal),
        (N + HOUR, plain),
    ]:
        assert used(line(adb, w, now=now)) == (
            expected,
            "PROMOTION" if expected == deal else "REGULAR",
        ), now


def test_old_unknown_and_inactive_promotions(adb: Conn, aworld: World) -> None:
    w = aworld
    plain = regular(adb, w, w.store_a, w.sp_a, 1200, N - HOUR)
    # 기간 불명 행사(promo_a)와 비활성 행사는 쓰지 않는다
    regular(
        adb, w, w.store_a, w.sp_a, 500, N - HOUR, price_type="PROMOTION", promotion_id=w.promo_a
    )
    off = promotion(adb, w, w.store_a, N - DAY, N + DAY)
    regular(adb, w, w.store_a, w.sp_a, 400, N - HOUR, price_type="PROMOTION", promotion_id=off)
    adb.execute("update app.promotions set active = false where id = %s", (off,))
    got = line(adb, w)
    assert used(got) == (plain, "REGULAR") and got.offers == []
    # 기간이 확정된 행사가는 관측한 지 7일이 넘어도 쓴다
    old = promo_price(adb, w, 1100, N - WEEK * 3, start=N - WEEK * 4)
    got = line(adb, w)
    assert used(got) == (old, "PROMOTION")
    assert got.price is not None and got.price.freshness == "STALE"


def test_regular_168h_boundary(adb: Conn, aworld: World) -> None:
    w = aworld
    edge = regular(adb, w, w.store_a, w.sp_a, 1200, N - WEEK)
    result = basket(adb, w, [(w.product, 1)])
    assert used(at(result, w.store_a).lines[0]) == (edge, "REGULAR")
    assert result.refresh_at == N + TICK
    after = basket(adb, w, [(w.product, 1)], N + TICK)
    got = at(after, w.store_a)
    assert got.lines[0].price is None and got.lines[0].past is not None
    assert got.lines[0].past.price_id == edge
    # 0원으로 채우지 않는다(BR-006)
    assert (got.total, got.priced_count, got.complete) == (None, 0, False)
    assert got.oldest_observed_at is None and after.refresh_at is None


def test_representative_not_lowest_across_days(adb: Conn, aworld: World) -> None:
    """며칠 전의 더 싼 값이 아니라 가장 최근 관측일의 값(5.4 대표가)."""
    w = aworld
    regular(adb, w, w.store_a, w.sp_a, 900, N - DAY * 3)
    latest = regular(adb, w, w.store_a, w.sp_a, 1000, N - HOUR)
    assert used(line(adb, w)) == (latest, "REGULAR")
    promo_price(adb, w, 700, N - DAY * 3, start=N - DAY * 4)
    deal = promo_price(adb, w, 800)
    assert used(line(adb, w)) == (deal, "PROMOTION")


def test_same_amount_uses_id_order(adb: Conn, aworld: World) -> None:
    w = aworld
    ids = sorted(uuid4() for _ in range(3))
    for i, pid in enumerate(reversed(ids)):
        regular(adb, w, w.store_a, w.sp_a, 1000, N - HOUR, id=pid, regular_price=2000 + i)
    assert used(line(adb, w)) == (ids[0], "REGULAR")
    deals = sorted(uuid4() for _ in range(3))
    for pid in reversed(deals):
        promo_price(adb, w, 800, id=pid)
    assert used(line(adb, w)) == (deals[0], "PROMOTION")


# ── 구매 수량 제한 ──


def test_purchase_limit_boundary(adb: Conn, aworld: World) -> None:
    w = aworld
    deal = promo_price(adb, w, 800, limit=2)
    at_limit = line(adb, w, 2)
    assert used(at_limit) == (deal, "PROMOTION") and at_limit.offers == []
    # 일반가가 없으면 가격 없음. 행사가는 offers에 보인다
    over = basket(adb, w, [(w.product, 3)])
    got = at(over, w.store_a)
    assert got.total is None and got.lines[0].price is None
    [offer] = got.lines[0].offers
    assert (offer.price_id, offer.price_type, offer.sale_price) == (deal, "PROMOTION", 800)
    assert offer.conditions.purchase_limit == 2 and offer.valid_until == N + DAY
    assert over.refresh_at == N + DAY
    plain = regular(adb, w, w.store_a, w.sp_a, 1000, N - HOUR)
    mixed_line = line(adb, w, 3)
    assert used(mixed_line) == (plain, "REGULAR")
    assert [o.price_id for o in mixed_line.offers] == [deal]


def test_several_limits(adb: Conn, aworld: World) -> None:
    w = aworld
    small = promo_price(adb, w, 700, limit=2)
    middle = promo_price(adb, w, 800, limit=5)
    # 대표에서 밀린 행사가도 제한 안이면 쓴다. 전날 관측이어도 같다
    free = promo_price(adb, w, 900, N - DAY, start=N - DAY * 2)
    for quantity, expected, shown in [
        (2, small, []),
        (3, middle, [small]),
        (5, middle, [small]),
        (6, free, [small]),
    ]:
        got = line(adb, w, quantity)
        assert used(got) == (expected, "PROMOTION"), quantity
        assert [o.price_id for o in got.offers] == shown, quantity


def test_regular_purchase_limit(adb: Conn, aworld: World) -> None:
    """일반가의 수량 제한도 행사가와 같다."""
    w = aworld
    regular(adb, w, w.store_a, w.sp_a, 500, N - WEEK * 2)
    capped = regular(
        adb, w, w.store_a, w.sp_a, 800, N - HOUR, conditions=Jsonb({"purchase_limit": 2})
    )
    fits = line(adb, w, 2)
    assert used(fits) == (capped, "REGULAR") and fits.offers == []
    result = basket(adb, w, [(w.product, 3)])
    over = result.stores[0].lines[0]
    # 현재 일반가가 있으므로 지난 가격은 싣지 않는다(5.17)
    assert over.price is None and over.past is None
    [offer] = over.offers
    assert (offer.price_id, offer.price_type) == (capped, "REGULAR")
    assert offer.conditions.purchase_limit == 2
    assert result.refresh_at == N - HOUR + WEEK + TICK
    # 대표에서 밀린 일반가라도 제한이 없으면 쓴다
    free = regular(adb, w, w.store_a, w.sp_a, 1000, N - DAY)
    both = line(adb, w, 3)
    assert used(both) == (free, "REGULAR") and [o.price_id for o in both.offers] == [capped]
    deal = promo_price(adb, w, 900, limit=2)
    order = line(adb, w, 3)
    assert used(order) == (free, "REGULAR")
    assert [o.price_id for o in order.offers] == [capped, deal]
    covered = line(adb, w, 2)
    assert used(covered) == (deal, "PROMOTION") and covered.offers == []


def test_promotion_with_description_is_not_for_everyone(adb: Conn, aworld: World) -> None:
    w = aworld
    terms = Jsonb({"description": "3만원 이상 구매", "purchase_limit": 5})
    tied = promo_price(adb, w, 700, conditions=terms)
    alone = line(adb, w)
    assert alone.price is None and [o.price_id for o in alone.offers] == [tied]
    assert alone.offers[0].conditions.description == "3만원 이상 구매"
    plain = regular(adb, w, w.store_a, w.sp_a, 1000, N - HOUR)
    assert used(line(adb, w)) == (plain, "REGULAR")
    deal = promo_price(adb, w, 900)
    got = line(adb, w)
    assert used(got) == (deal, "PROMOTION") and [o.price_id for o in got.offers] == [tied]


# ── 조건부·지난 가격·없음 ──


def test_offers_past_and_nothing(adb: Conn, aworld: World) -> None:
    w = aworld
    cheap, dear = member(adb, w, 600, "가"), member(adb, w, 700, "나")
    bulk = member(adb, w, 1500, price_type="BULK", conditions=Jsonb({"bundle_quantity": 2}))
    multi = member(
        adb, w, 1200, price_type="MULTIBUY", conditions=Jsonb({}), buy_count=1, free_count=1
    )
    sale = member(adb, w, 500, price_type="CLEARANCE", conditions=Jsonb({}))
    card = member(
        adb,
        w,
        650,
        price_type="CARD",
        conditions=Jsonb({"description": "결제", "card_issuer": "가카드"}),
    )
    past = regular(adb, w, w.store_b, w.sp_b, 900, N - WEEK * 2)
    empty = store(adb, w.region, "빈 마트")
    result = basket(adb, w, [(w.product, 1)])
    a, b = at(result, w.store_a), at(result, w.store_b)
    assert [o.price_id for o in a.lines[0].offers] == [cheap, dear, card, bulk, multi, sale]
    assert a.total is None and a.lines[0].past is None
    offer = a.lines[0].offers[4]
    assert (offer.buy_count, offer.free_count) == (1, 1)
    assert b.lines[0].past is not None and b.lines[0].past.price_id == past
    assert b.lines[0].offers == [] and b.total is None
    assert empty not in {s.store_id for s in result.stores}
    assert result.stores_without_prices == 1


def test_no_prices_at_all(adb: Conn, aworld: World) -> None:
    result = basket(adb, aworld, [(aworld.product, 1)])
    assert result.stores == [] and result.stores_without_prices == 2
    assert result.refresh_at is None and result.items[0].status == "OK"


# ── 합계·순서·최저 ──


def test_order_lowest_and_difference(adb: Conn, aworld: World) -> None:
    w = aworld
    items = [(w.product, 2), (w.product2, 1)]

    def add(name: str, first: int | None, second: int | None) -> UUID:
        s = store(adb, w.region, name)
        for product, sale in ((w.product, first), (w.product2, second)):
            if sale is not None:
                regular(adb, w, s, mapping(adb, s, product), sale, N - HOUR)
        return s

    part = add("가 부분", 1, None)
    assert [s.store_id for s in basket(adb, w, items).stores] == [part]
    only = add("하 전부", 1000, 1000)
    one = basket(adb, w, items)
    # 부분 합계(2원)가 전체 합계(3000원)보다 낮아도 뒤에 온다. 1곳뿐이면 최저를 말하지 않는다
    assert [s.store_id for s in one.stores] == [only, part]
    assert (one.stores[0].lowest, one.stores[0].difference) == (False, None)
    tied = add("나 전부", 1200, 600)
    dear = add("다 전부", 1500, 1000)
    other = add("나 부분", None, 5)
    full = basket(adb, w, items)
    assert [(s.store_id, s.total, s.lowest, s.difference, s.priced_count) for s in full.stores] == [
        (tied, 3000, True, 0, 2),
        (only, 3000, True, 0, 2),
        (dear, 4000, False, 1000, 2),
        (part, 2, False, None, 1),
        (other, 5, False, None, 1),
    ]


def test_more_priced_items_come_first(adb: Conn, aworld: World) -> None:
    w = aworld
    third = insert(adb, "products", product_values(w.group))
    items = [(w.product, 1), (w.product2, 1), (third, 1)]
    regular(adb, w, w.store_b, w.sp_b, 1, N - HOUR)  # B 1개
    late = store(adb, w.region, "하마트")  # 2개
    for product in (w.product, w.product2):
        regular(adb, w, late, mapping(adb, late, product), 5000, N - HOUR)
    member(adb, w, 500)  # A 0개(회원가만)
    result = basket(adb, w, items)
    assert [(s.store_id, s.priced_count) for s in result.stores] == [
        (late, 2),
        (w.store_b, 1),
        (w.store_a, 0),
    ]


def test_same_name_uses_id_order(adb: Conn, aworld: World) -> None:
    w = aworld
    made = [store(adb, w.region, f"같은 이름 {i}") for i in range(3)]
    for s in made:
        regular(adb, w, s, mapping(adb, s, w.product), 1000, N - HOUR)
    ordered = [s.store_name for s in basket(adb, w, [(w.product, 1)]).stores]
    assert ordered == sorted(ordered)


def test_large_amounts_are_exact(adb: Conn, aworld: World) -> None:
    w = aworld
    items = [(w.product, 99), (w.product2, 99)]
    regular(adb, w, w.store_a, w.sp_a, 99_999_999, N - HOUR)
    regular(adb, w, w.store_a, w.sp_a2, 99_999_998, N - HOUR)
    with localcontext() as ctx:
        ctx.prec = 5  # 호출자의 Decimal 정밀도와 무관하다
        request = BasketRequest.model_validate(
            {
                "region": code_of(adb, w.region),
                "items": [{"product_id": p, "quantity": q} for p, q in items],
            }
        )
        adb.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
        result = compare_basket(cast(AppConn, adb), request, N)
    [only] = result.stores
    assert only.total == Decimal(99 * 99_999_999 + 99 * 99_999_998)
    assert '"total":"19799999703"' in only.model_dump_json()


# ── 상품 상태·규격 ──


def test_item_status(adb: Conn, aworld: World) -> None:
    w = aworld
    regular(adb, w, w.store_a, w.sp_a, 1000, N - HOUR)
    loose = insert(
        adb,
        "products",
        product_values(w.group, product_type="FRESH", quantity=None, quantity_unit=None),
    )
    regular(adb, w, w.store_a, mapping(adb, w.store_a, loose), 500, N - HOUR)
    off = insert(adb, "products", product_values(w.group, active=False))
    result = basket(adb, w, [(uuid4(), 1), (w.product, 1), (loose, 1), (off, 1)])
    assert [i.status for i in result.items] == ["UNAVAILABLE", "OK", "NO_QUANTITY", "UNAVAILABLE"]
    assert [i.product is None for i in result.items] == [True, False, False, True]
    product, no_spec = result.items[1].product, result.items[2].product
    assert product is not None and (product.quantity, product.quantity_unit) == (120, "g")
    assert no_spec is not None and no_spec.quantity is None
    [only] = result.stores
    assert (only.priced_count, only.complete, only.total) == (1, False, 1000)
    for i in (0, 2, 3):
        assert (only.lines[i].price, only.lines[i].past, only.lines[i].offers) == (None, None, [])
    # 규격 없는 상품의 가격만 있는 마트는 가격 없는 마트로 센다
    alone = basket(adb, w, [(loose, 1)])
    assert alone.stores == [] and alone.stores_without_prices == 2


@pytest.mark.parametrize("table", ["product_groups", "categories"])
def test_inactive_parent_is_unavailable(adb: Conn, aworld: World, table: str) -> None:
    w = aworld
    regular(adb, w, w.store_a, w.sp_a, 1000, N - HOUR)
    rid = w.group if table == "product_groups" else w.category
    query = {
        "product_groups": "update app.product_groups set active = false where id = %s",
        "categories": "update app.categories set active = false where id = %s",
    }
    adb.execute(query[table].encode(), (rid,))
    result = basket(adb, w, [(w.product, 1)])
    assert result.items[0].status == "UNAVAILABLE" and result.stores == []


def test_other_spec_record_is_nowhere(adb: Conn, aworld: World) -> None:
    """기록 규격이 상품과 다르면 유형과 관계없이 싣지 않는다. 응답에 규격이 없어서다."""
    w = aworld
    other = Decimal(100)
    regular(adb, w, w.store_a, w.sp_a, 10, N - HOUR, quantity=other)
    regular(adb, w, w.store_a, w.sp_a, 20, N - WEEK * 2, quantity=other)
    promo_price(adb, w, 30, quantity=other)
    promo_price(adb, w, 40, quantity=other, limit=1)
    member(adb, w, 50, quantity=other)
    member(adb, w, 60, pack_count=2)
    empty = basket(adb, w, [(w.product, 2)])
    assert empty.stores == [] and empty.stores_without_prices == 2
    # 5.17에는 규격과 함께 보인다
    assert [g.bucket for g in prices(adb, w).groups] == ["PROMOTION", "MEMBER"]
    same = regular(
        adb, w, w.store_a, w.sp_a, 1000, N - HOUR, quantity=Decimal("0.12"), quantity_unit="kg"
    )
    assert used(line(adb, w)) == (same, "REGULAR")


def test_other_size_in_group_does_not_mix(adb: Conn, aworld: World) -> None:
    w = aworld
    big = insert(adb, "products", product_values(w.group, quantity=Decimal(240)))
    regular(adb, w, w.store_a, mapping(adb, w.store_a, big), 100, N - HOUR, quantity=Decimal(240))
    assert basket(adb, w, [(w.product, 1)]).stores == []
    mine = regular(adb, w, w.store_a, w.sp_a, 1000, N - HOUR)
    result = basket(adb, w, [(w.product, 1), (big, 1)])
    assert result.stores[0].total == 1100
    assert used(result.stores[0].lines[0]) == (mine, "REGULAR")


@pytest.mark.parametrize("unit", ["net", "bunch", "pack"])
def test_per_unit_products(adb: Conn, aworld: World, unit: str) -> None:
    w = aworld
    spec: dict[str, Any] = {"quantity": Decimal(1), "quantity_unit": unit}
    p = insert(adb, "products", product_values(w.group, product_type="FRESH", **spec))
    regular(adb, w, w.store_a, mapping(adb, w.store_a, p), 3000, N - HOUR, **spec)
    assert basket(adb, w, [(p, 2)]).stores[0].total == 6000


# ── 정정·철회·미래·비활성·지역 ──


def test_corrected_revoked_and_future(adb: Conn, aworld: World) -> None:
    w = aworld
    first = regular(adb, w, w.store_a, w.sp_a, 700, N - HOUR)
    fixed = regular(adb, w, w.store_a, w.sp_a, 1100, N - HOUR, supersedes_id=first)
    regular(adb, w, w.store_a, w.sp_a, 100, N + timedelta(minutes=5) + TICK)
    assert used(line(adb, w)) == (fixed, "REGULAR")
    skew = regular(adb, w, w.store_a, w.sp_a, 1000, N + timedelta(minutes=5))
    assert used(line(adb, w)) == (skew, "REGULAR")
    revoke(adb, w, skew)
    revoke(adb, w, fixed)
    assert basket(adb, w, [(w.product, 1)]).stores == []


@pytest.mark.parametrize("what", ["store", "mapping"])
def test_inactive_store_or_mapping(adb: Conn, aworld: World, what: str) -> None:
    w = aworld
    regular(adb, w, w.store_a, w.sp_a, 1000, N - HOUR)
    member(adb, w, 500)
    if what == "store":
        adb.execute("update app.stores set active = false where id = %s", (w.store_a,))
    else:
        adb.execute("update app.store_products set active = false where id = %s", (w.sp_a,))
    result = basket(adb, w, [(w.product, 1)])
    assert result.stores == []
    # 닫힌 마트는 가격 없는 마트로도 세지 않는다
    assert result.stores_without_prices == (1 if what == "store" else 2)


def test_other_region_and_region_errors(adb: Conn, aworld: World) -> None:
    w = aworld
    region = insert(adb, "regions", {"code": f"t33-{uuid4().hex[:10]}", "name": "다른 지역"})
    far = store(adb, region, "먼 마트")
    regular(adb, w, far, mapping(adb, far, w.product), 1, N - HOUR)
    result = basket(adb, w, [(w.product, 1)])
    assert result.stores == [] and result.stores_without_prices == 2
    adb.execute("update app.regions set active = false where id = %s", (w.region,))
    with pytest.raises(AppError) as raised:
        basket(adb, w, [(w.product, 1)])
    assert raised.value.status_code == 404


# ── 5.17과 대조·결정성 ──


def open_to_all(p: StorePrice, quantity: int) -> bool:
    limit = p.conditions.purchase_limit
    return p.conditions.description is None and (limit is None or quantity <= limit)


def check_against_detail(conn: Conn, w: World, items: list[tuple[UUID, int]], now: datetime) -> int:
    """담은 상품마다 같은 시각의 5.17과 견준다. 견준 줄 수를 준다."""
    result = basket(conn, w, items, now)
    compared = 0
    for index, (pid, quantity) in enumerate(items):
        if result.items[index].status != "OK":
            continue
        detail = prices(conn, w, pid, now)
        spec = result.items[index].product
        assert spec is not None
        groups: dict[str, list[StorePrice]] = {
            g.bucket: [
                p
                for p in g.prices
                if (p.quantity, p.quantity_unit, p.pack_count)
                == (spec.quantity, spec.quantity_unit, spec.pack_count)
            ]
            for g in detail.groups
        }
        reps = {p.store_id: p for p in groups.get("REGULAR", []) if p.representative}
        deals = {p.store_id: p for p in groups.get("PROMOTION", []) if p.representative}
        pasts = {p.store_id: p for p in detail.past}
        seen: set[UUID] = set()
        for s in result.stores:
            ln = s.lines[index]
            seen.add(s.store_id)
            compared += 1
            deal, rep = deals.get(s.store_id), reps.get(s.store_id)
            if deal is not None and open_to_all(deal, quantity):
                assert used(ln) == (deal.price_id, "PROMOTION")
            elif ln.price is not None and ln.price.price_type == "REGULAR":
                assert rep is not None
                if open_to_all(rep, quantity):
                    assert ln.price.price_id == rep.price_id
                    assert ln.price.sale_price == rep.sale_price
            elif ln.price is None:
                assert rep is None or not open_to_all(rep, quantity)
                past = pasts.get(s.store_id)
                assert (ln.past and ln.past.price_id) == (past and past.price_id)
            assert [o.price_id for o in ln.offers] == [
                p.price_id
                for bucket, rows in groups.items()
                for p in sorted(rows, key=lambda p: (p.sale_price, p.price_id))
                if p.store_id == s.store_id
                and (bucket not in ("REGULAR", "PROMOTION") or not open_to_all(p, quantity))
            ]
        assert (reps.keys() | deals.keys() | pasts.keys()) <= seen
    return compared


def test_matches_product_prices(adb: Conn, mixed: dict[str, Any]) -> None:
    w: World = mixed["w"]
    items = [
        (w.product, 2),
        (w.product2, 1),
        (mixed["deal_only"], 1),
        (mixed["net"], 3),
        (mixed["pack"], 1),
        (mixed["loose"], 1),
    ]
    for now in (N, N + TICK, N + DAY, N + timedelta(hours=100), N + WEEK * 2):
        assert check_against_detail(adb, w, items, now) > 0


def test_random_data_matches_and_is_order_free(adb: Conn, aworld: World) -> None:
    """무작위 자료를 여러 시각에서 5.17과 대조하고, 담은 순서를 바꿔도 결과가 같은지 본다."""
    w = aworld
    rng = random.Random(33)
    stores = [w.store_a, w.store_b, *(store(adb, w.region, f"무작위 {i}") for i in range(3))]
    products = [insert(adb, "products", product_values(w.group)) for _ in range(6)]
    deals = {
        s: [
            promotion(adb, w, s, N + DAY * start, N + DAY * end)
            for start, end in ((-20, 2), (-1, 1), (0, 3), (-5, 0))
        ]
        for s in stores
    }
    rows: list[dict[str, object]] = []
    for s in stores:
        for p in products:
            sp = mapping(adb, s, p)
            for _ in range(rng.randrange(7)):
                kind = rng.choice(["REGULAR", "REGULAR", "PROMOTION", "PROMOTION", "MEMBER"])
                conditions: dict[str, object] = {}
                if kind == "MEMBER":
                    conditions["description"] = rng.choice(["가", "나"])
                elif kind == "PROMOTION" and rng.random() < 0.3:
                    conditions["description"] = "조건"
                if rng.random() < 0.5:
                    conditions["purchase_limit"] = rng.randint(1, 4)
                rows.append(
                    price_values(
                        w,
                        store_id=s,
                        store_product_id=sp,
                        price_type=kind,
                        sale_price=rng.randint(500, 99999),
                        quantity=Decimal(120),
                        quantity_unit="g",
                        observed_at=N - HOUR * rng.choice([1, 2, 30, 100, 168, 169, 400]),
                        promotion_id=rng.choice(deals[s]) if kind == "PROMOTION" else None,
                        conditions=Jsonb(conditions),
                        valid_from=N - WEEK * 3 if kind == "MEMBER" else None,
                        valid_until=N + DAY if kind == "MEMBER" else None,
                    )
                )
    insert_many(adb, "price_records", rows)
    items = [(p, rng.randint(1, 5)) for p in products]
    for now in (N - TICK, N, N + TICK, N + DAY, N + DAY * 2):
        assert check_against_detail(adb, w, items, now) > 0

    def outcome(order: list[tuple[UUID, int]]) -> list[object]:
        return [
            (s.store_id, s.total, s.lowest, s.difference, s.priced_count, s.oldest_observed_at,
             {ln.product_id: ln for ln in s.lines})
            for s in basket(adb, w, order).stores
        ]  # fmt: skip

    expected = outcome(items)
    for _ in range(5):
        rng.shuffle(items)
        assert outcome(items) == expected


def test_refresh_at_ignores_past_and_unused(adb: Conn, aworld: World) -> None:
    w = aworld
    regular(adb, w, w.store_b, w.sp_b, 1000, N - WEEK * 2)
    assert basket(adb, w, [(w.product, 1)]).refresh_at is None
    regular(adb, w, w.store_a, w.sp_a, 1000, N - DAY)
    assert basket(adb, w, [(w.product, 1)]).refresh_at == N - DAY + WEEK + TICK
    member(adb, w, 900, valid_until=N + HOUR * 5)
    assert basket(adb, w, [(w.product, 1)]).refresh_at == N + HOUR * 5
    promo_price(adb, w, 800, end=N + HOUR * 2)
    assert basket(adb, w, [(w.product, 1)]).refresh_at == N + HOUR * 2


# ── 시작 전 가격과 refresh_at ──


def refresh(conn: Conn, w: World, quantity: int = 1, now: datetime = N) -> datetime | None:
    return basket(conn, w, [(w.product, quantity)], now).refresh_at


@pytest.mark.parametrize("observed", [N - HOUR, N - WEEK * 2])
def test_refresh_at_upcoming_promotion(adb: Conn, aworld: World, observed: datetime) -> None:
    """관측한 지 7일이 넘은 행사가도 시작하면 쓴다(5.4 D2). 내용은 시작 전에 싣지 않는다."""
    w = aworld
    start = N + HOUR * 3
    deal = promo_price(adb, w, 800, observed, start=start, end=N + DAY)
    before = basket(adb, w, [(w.product, 1)])
    assert before.refresh_at == start and before.stores == []
    assert str(deal) not in before.model_dump_json()
    # 5.17은 앞으로 시작될 가격의 시각을 알리지 않는다
    assert prices(adb, w).refresh_at is None
    assert refresh(adb, w, now=start - TICK) == start
    after = basket(adb, w, [(w.product, 1)], start)
    assert used(at(after, w.store_a).lines[0]) == (deal, "PROMOTION")
    assert after.refresh_at == N + DAY


def test_refresh_at_is_the_earliest_of_start_and_end(adb: Conn, aworld: World) -> None:
    w = aworld
    promo_price(adb, w, 900, end=N + HOUR * 5)
    assert refresh(adb, w) == N + HOUR * 5
    promo_price(adb, w, 800, start=N + HOUR * 6, end=N + DAY)
    assert refresh(adb, w) == N + HOUR * 5
    promo_price(adb, w, 700, start=N + HOUR * 4, end=N + DAY)
    promo_price(adb, w, 700, start=N + HOUR * 3, end=N + DAY)
    assert refresh(adb, w) == N + HOUR * 3


def test_refresh_at_upcoming_other_types(adb: Conn, aworld: World) -> None:
    w = aworld
    regular(adb, w, w.store_a, w.sp_a, 900, N - HOUR, valid_from=N + HOUR * 4)
    assert refresh(adb, w) == N + HOUR * 4
    member(adb, w, 800, valid_from=N + HOUR * 3)
    assert refresh(adb, w) == N + HOUR * 3
    # 수량 제한을 넘어도 offers에 실린다
    promo_price(adb, w, 700, start=N + HOUR * 2, end=N + DAY, limit=1)
    assert refresh(adb, w, 5) == N + HOUR * 2


def test_refresh_at_uses_the_later_of_promotion_and_record_start(adb: Conn, aworld: World) -> None:
    w = aworld
    promo_price(adb, w, 700, start=N + HOUR, end=N + DAY, valid_from=N + HOUR * 2)
    assert refresh(adb, w) == N + HOUR * 2
    promo_price(adb, w, 700, N - WEEK * 2, start=N - DAY, end=N + DAY, valid_from=N + TICK)
    assert refresh(adb, w) == N + TICK


def test_refresh_at_ignores_upcoming_that_cannot_appear(adb: Conn, aworld: World) -> None:
    w = aworld
    soon: dict[str, Any] = {"start": N + HOUR, "end": N + DAY}
    revoke(adb, w, promo_price(adb, w, 700, **soon))
    # 정정된 원본은 1시간 뒤, 정정본은 이미 끝난 행사
    first = member(adb, w, 700, valid_from=N + HOUR)
    member(adb, w, 710, valid_from=N - DAY * 2, valid_until=N - DAY, supersedes_id=first)
    off = promotion(adb, w, w.store_a, N + HOUR, N + DAY)
    regular(adb, w, w.store_a, w.sp_a, 600, N - HOUR, price_type="PROMOTION", promotion_id=off)
    adb.execute("update app.promotions set active = false where id = %s", (off,))
    promo_price(adb, w, 500, quantity=Decimal(100), **soon)  # 규격이 다른 기록
    # 시작할 때는 이미 7일이 넘은 관측(지난 가격으로만 보인다)
    regular(adb, w, w.store_a, w.sp_a, 900, N - WEEK + HOUR, valid_from=N + HOUR * 2)
    # 시작하기 전에 끝난다: 행사 기간과 기록 기간이 겹치지 않는다
    promo_price(adb, w, 400, start=N + HOUR * 5, end=N + DAY, valid_until=N + HOUR * 2)
    region = insert(adb, "regions", {"code": f"r01-{uuid4().hex[:10]}", "name": "다른 지역"})
    far = store(adb, region, "먼 마트")
    regular(adb, w, far, mapping(adb, far, w.product), 1, N - HOUR, valid_from=N + HOUR)
    # 담지 않은 상품
    regular(adb, w, w.store_a, w.sp_a2, 1, N - HOUR, valid_from=N + HOUR)
    assert refresh(adb, w) is None
    promo_price(adb, w, 700, start=N + HOUR * 7, end=N + DAY)
    assert refresh(adb, w) == N + HOUR * 7


@pytest.mark.parametrize("table", ["stores", "store_products", "products", "product_groups"])
def test_refresh_at_ignores_inactive(adb: Conn, aworld: World, table: str) -> None:
    w = aworld
    promo_price(adb, w, 700, N - WEEK * 2, start=N + HOUR, end=N + DAY)
    member(adb, w, 700, valid_from=N + HOUR)
    assert refresh(adb, w) == N + HOUR
    ids = {
        "stores": w.store_a,
        "store_products": w.sp_a,
        "products": w.product,
        "product_groups": w.group,
    }
    adb.execute(f"update app.{table} set active = false where id = %s".encode(), (ids[table],))
    assert refresh(adb, w) is None


def test_loader_requires_aware_now(adb: Conn, aworld: World) -> None:
    with pytest.raises(ValueError, match="시간대"):
        load_basket(cast(AppConn, adb), [aworld.product], aworld.region, N.replace(tzinfo=None))


# ── 규모 ──


def test_fifty_products_twenty_stores_speed(mdb: Conn, mworld: World) -> None:
    """상품 50 x 마트 20, 기록 10,000건. 쿼리 2번(basket이 확인).

    통계가 있어야 실제와 같은 계획을 고르므로 소유자 연결로 넣고 ANALYZE한 뒤 잰다(RLS 비용 제외).
    """
    w = mworld
    stores = [store(mdb, w.region, f"속도 {i:02d}") for i in range(20)]
    products = [{**product_values(w.group), "id": uuid4()} for _ in range(50)]
    insert_many(mdb, "products", products)
    maps = [{"id": uuid4(), "store_id": s, "product_id": p["id"]} for s in stores for p in products]
    insert_many(mdb, "store_products", maps)
    deals = {s: promotion(mdb, w, s, N - DAY * 30, N + DAY) for s in stores}
    # 시작 전 행사가(refresh_at만 바꾼다)도 상품·마트마다 1건씩, 오래전 관측으로 둔다
    later = {s: promotion(mdb, w, s, N + HOUR, N + DAY) for s in stores}
    rows: list[dict[str, object]] = []
    for i, m in enumerate(maps):
        for j in range(9):
            kind = "PROMOTION" if j == 7 and i % 3 == 0 else "MEMBER" if j == 8 else "REGULAR"
            rows.append(
                price_values(
                    w,
                    store_id=m["store_id"],
                    store_product_id=m["id"],
                    price_type=kind,
                    sale_price=1000 + i + j,
                    quantity=Decimal(120),
                    quantity_unit="g",
                    observed_at=N - DAY * (j * 3 if j < 7 else 1) - HOUR,
                    promotion_id=deals[cast(UUID, m["store_id"])] if kind == "PROMOTION" else None,
                    conditions=Jsonb({"description": "회원"} if kind == "MEMBER" else {}),
                    valid_from=N - DAY * 2 if kind == "MEMBER" else None,
                    valid_until=N + DAY if kind == "MEMBER" else None,
                )
            )
    rows += [
        price_values(
            w,
            store_id=m["store_id"],
            store_product_id=m["id"],
            price_type="PROMOTION",
            sale_price=900,
            quantity=Decimal(120),
            quantity_unit="g",
            observed_at=N - DAY * 10,
            promotion_id=later[cast(UUID, m["store_id"])],
            conditions=Jsonb({}),
            valid_from=None,
            valid_until=None,
        )
        for m in maps
    ]
    for start in range(0, len(rows), 3000):
        insert_many(mdb, "price_records", rows[start : start + 3000])
    mdb.execute(
        "analyze app.products, app.store_products, app.price_records, app.promotions, app.stores,"
        " app.regions, app.product_groups, app.categories, app.price_sources"
    )
    items = [(cast(UUID, p["id"]), 99) for p in products]
    started = time.perf_counter()
    result = basket(mdb, w, items)
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert len(result.stores) == 20 and all(s.complete for s in result.stores)
    assert all(len(ln.offers) == 1 for s in result.stores for ln in s.lines)
    assert result.refresh_at == N + HOUR
    check_speed(3000, basket=elapsed_ms)


# ── HTTP ──


def test_http(api: Api) -> None:
    w = api.world()
    region = region_code(api, w)
    base = {"region": region, "items": [{"product_id": w.product, "quantity": 2}]}
    empty = api.client.post(PATH, json=base)
    assert empty.status_code == 200 and empty.json()["stores"] == []
    api.ok_price(w, sale_price="1200")
    response = api.client.post(PATH, json=base)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    body = response.json()
    [only] = body["stores"]
    assert (only["total"], only["complete"], only["lowest"]) == ("2400", True, False)
    assert set(only["lines"][0]) == {"product_id", "quantity", "price", "past", "offers"}
    assert set(only["lines"][0]["price"]) == {
        "price_id", "price_type", "sale_price", "subtotal", "observed_at", "freshness",
        "valid_until", "source_type",
    }  # fmt: skip
    assert body["items"][0]["product"]["quantity"] == "120"
    for hidden in ("전단지", "label", "created_by", "가격 담당", w.sp, w.source, "excluded",
                   "mapping", "note"):  # fmt: skip
        assert hidden not in response.text
    for payload, status in [
        ({**base, "region": "unknown"}, 404),
        ({**base, "region": "a b"}, 422),
        ({**base, "items": [{"product_id": str(uuid4()), "quantity": 1}]}, 200),
    ]:
        got = api.client.post(PATH, json=payload)
        assert got.status_code == status and got.headers["cache-control"] == "no-store"
    assert api.patch("regions", w.region, {"active": False}).status_code == 200
    assert api.client.post(PATH, json=base).status_code == 404
    for method in ("get", "put", "delete"):
        got = getattr(api.client, method)(PATH)
        assert got.status_code == 405 and got.headers["cache-control"] == "no-store"


PID = "11111111-1111-4111-8111-111111111111"
ITEM = {"product_id": PID, "quantity": 1}


def many(count: int) -> list[dict[str, object]]:
    return [{"product_id": str(uuid4()), "quantity": 1} for _ in range(count)]


@pytest.mark.parametrize(
    ("change", "loc", "kind"),
    [
        ({"items": []}, ["items"], "too_short"),
        ({"items": many(51)}, ["items"], "too_long"),
        ({"items": [ITEM, {**ITEM, "quantity": 2}]}, ["items"], "duplicate_product"),
        ({"items": [ITEM, {**ITEM, "product_id": PID.upper()}]}, ["items"], "duplicate_product"),
        ({"items": [{**ITEM, "quantity": 0}]}, ["items", 0, "quantity"], "greater_than_equal"),
        ({"items": [{**ITEM, "quantity": 100}]}, ["items", 0, "quantity"], "less_than_equal"),
        ({"items": [{**ITEM, "quantity": "1"}]}, ["items", 0, "quantity"], "int_type"),
        ({"items": [{**ITEM, "quantity": 1.5}]}, ["items", 0, "quantity"], "int_type"),
        ({"items": [{**ITEM, "quantity": True}]}, ["items", 0, "quantity"], "int_type"),
        ({"items": [{**ITEM, "quantity": None}]}, ["items", 0, "quantity"], "int_type"),
        ({"items": [{**ITEM, "product_id": "x"}]}, ["items", 0, "product_id"], "uuid_parsing"),
        ({"items": [{**ITEM, "price": 1}]}, ["items", 0, "price"], "extra_forbidden"),
        ({"items": None}, ["items"], "list_type"),
        ({"store_id": "x"}, ["store_id"], "extra_forbidden"),
        ({"region": None}, ["region"], "string_type"),
    ],
)
def test_format_errors(
    api: Api, change: dict[str, object], loc: list[str | int], kind: str
) -> None:
    response = api.client.post(PATH, json={"region": "test", "items": [ITEM], **change})
    assert response.status_code == 422 and response.headers["cache-control"] == "no-store"
    [detail] = response.json()["error"]["details"]
    assert (detail["loc"], detail["type"]) == (["body", *loc], kind)
    assert PID not in response.text


def test_limits_are_accepted(api: Api) -> None:
    w = api.world()
    payload = {
        "region": region_code(api, w),
        "items": [{"product_id": w.product, "quantity": 99}, *many(49)],
    }
    response = api.client.post(PATH, json=payload)
    assert response.status_code == 200 and response.json()["item_count"] == 50


def test_basket_is_not_logged(api: Api, caplog: pytest.LogCaptureFixture) -> None:
    w = api.world()
    region = region_code(api, w)
    caplog.set_level(logging.DEBUG)
    for items in (
        [{"product_id": w.product, "quantity": 87}],
        [{"product_id": w.product, "quantity": 87}] * 2,
        [{"product_id": w.product, "quantity": 8765}],
    ):
        api.client.post(PATH, json={"region": region, "items": items})
    assert w.product not in caplog.text and "87" not in [
        str(a) for r in caplog.records for a in (r.args if isinstance(r.args, tuple) else ())
    ]


def test_db_unavailable(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    response = client.post(PATH, json={"region": "test", "items": [ITEM]})
    assert response.status_code == 503 and response.headers["cache-control"] == "no-store"
    assert PID not in response.text and PID not in caplog.text
