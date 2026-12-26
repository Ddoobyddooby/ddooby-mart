"""T26 마트 일반가 GET /api/v1/stores/{id}/prices (contract 5.19절 (3)).

서비스는 기준 시각을 직접 넘겨 경계를 본다. 같은 시각의 5.17 REGULAR 묶음 중 이 마트의 가격과
같은 기록인지 대조한다(같은 자료, 같은 대표 규칙).
"""

import time
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.core.cursor import encode_cursor
from app.core.errors import AppError
from app.db.connection import Conn as AppConn
from app.modules.product.price_service import get_prices
from app.modules.store import service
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
from tests.db.test_product_search_prices import (
    TICK,
    WEEK,
    CountingConn,
    code_of,
    mapping,
    mixed,
    promotion,
    regular,
)

__all__ = ["api", "mixed", "price_admin"]

PUBLIC = "/api/v1/stores"


def listing(
    conn: Conn,
    store_id: uuid.UUID,
    now: datetime = N,
    *,
    limit: int = 100,
    cursor: str | None = None,
) -> tuple[list[dict[str, Any]], str | None]:
    old = conn.row_factory
    conn.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
    try:
        counted = CountingConn(conn)
        rows, next_cursor = service.regular_prices(
            cast(AppConn, counted), store_id, now, cursor, limit
        )
        assert counted.calls == 2  # 마트 1 + 기록 1(상품·기록 수와 무관)
        return rows, next_cursor
    finally:
        conn.row_factory = old


def items(conn: Conn, store_id: uuid.UUID, now: datetime = N) -> dict[uuid.UUID, dict[str, Any]]:
    rows, next_cursor = listing(conn, store_id, now)
    assert next_cursor is None
    return {r["product"]["id"]: r for r in rows}


def oracle(
    conn: Conn, w: World, store_id: uuid.UUID, product: uuid.UUID, now: datetime = N
) -> tuple[uuid.UUID, Decimal, Decimal] | None:
    """같은 시각 5.17 REGULAR 묶음에서 이 마트의 (가격 id, 판매가, 비교 값)."""
    region = code_of(conn, w.region)
    old = conn.row_factory
    conn.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
    try:
        body = get_prices(cast(AppConn, conn), product, region, now)
    except AppError as exc:
        assert exc.status_code == 404  # 비활성 상품·상품군·카테고리는 5.17에서도 없다
        return None
    finally:
        conn.row_factory = old
    for group in body.groups:
        if group.bucket == "REGULAR":
            mine = [p for p in group.prices if p.store_id == store_id]
            assert len(mine) <= 1
            if mine:
                assert mine[0].value is not None
                return mine[0].price_id, mine[0].sale_price, mine[0].value
    return None


def assert_matches_517(conn: Conn, w: World, store_id: uuid.UUID, now: datetime = N) -> None:
    got = items(conn, store_id, now)
    products = [
        cast(uuid.UUID, r[0])
        for r in conn.execute(
            "select p.id from app.products p join app.store_products sp on sp.product_id = p.id"
            " where sp.store_id = %s",
            (store_id,),
        ).fetchall()
    ]
    for product in products:
        expected = oracle(conn, w, store_id, product, now)
        item = got.get(product)
        if expected is None:
            assert item is None, product
            continue
        assert item is not None, product
        assert (item["price_id"], item["sale_price"]) == expected[:2]
        assert Decimal(item["unit_price"]["value"]) == expected[2]


def fresh(conn: Conn, w: World, name: str, quantity: Decimal | None, unit: str | None) -> uuid.UUID:
    return insert(
        conn,
        "products",
        product_values(
            w.group, product_type="FRESH", name=name, quantity=quantity, quantity_unit=unit
        ),
    )


# ── 대표 선정과 5.17 대조 ──


def test_one_representative_per_product_matches_517(adb: Conn, aworld: World) -> None:
    w = aworld
    # 같은 날 여러 건 → 낮은 금액. 전날의 더 싼 기록은 밀린다
    regular(adb, w, w.store_a, w.sp_a, 1000, N - timedelta(hours=2))
    same_day = regular(adb, w, w.store_a, w.sp_a, 900, N - timedelta(hours=3))
    regular(adb, w, w.store_a, w.sp_a, 500, N - timedelta(hours=30))
    # 다른 마트의 더 싼 가격은 이 마트 목록과 무관하다
    regular(adb, w, w.store_b, w.sp_b, 100, N - timedelta(hours=1))
    got = items(adb, w.store_a)
    assert set(got) == {w.product}
    item = got[w.product]
    assert item["price_id"] == same_day and item["sale_price"] == Decimal(900)
    assert item["unit_price"] == {
        "value": Decimal("750.00"),
        "base_quantity": Decimal(100),
        "base_unit": "g",
    }
    assert item["source_type"] == "MANUAL"
    product = item["product"]
    assert (product["quantity"], product["quantity_unit"], product["pack_count"]) == (
        Decimal(120),
        "g",
        1,
    )
    assert_matches_517(adb, w, w.store_a)
    assert_matches_517(adb, w, w.store_b)


def test_spec_less_product_uses_record_spec_and_skips_unconvertible(
    adb: Conn, aworld: World
) -> None:
    w = aworld
    loose = fresh(adb, w, "양파(규격 없음)", None, None)
    sp = mapping(adb, w.store_a, loose)
    # 같은 날 500g 1000원(100g 200원)과 1kg 1800원(100g 180원) → 비교 값이 낮은 1kg
    regular(adb, w, w.store_a, sp, 1000, N - timedelta(hours=1), quantity=Decimal(500))
    kg = regular(
        adb, w, w.store_a, sp, 1800, N - timedelta(hours=2), quantity=Decimal(1), quantity_unit="kg"
    )
    # 1망은 g로 환산할 수 없다 → 대표가 될 수 없다
    regular(
        adb, w, w.store_a, sp, 900, N - timedelta(hours=1), quantity=Decimal(1), quantity_unit="net"
    )
    net_only = fresh(adb, w, "대파(규격 없음)", None, None)
    sp_net = mapping(adb, w.store_a, net_only)
    regular(
        adb,
        w,
        w.store_a,
        sp_net,
        900,
        N - timedelta(hours=1),
        quantity=Decimal(1),
        quantity_unit="net",
    )
    got = items(adb, w.store_a)
    assert net_only not in got
    item = got[loose]
    assert item["price_id"] == kg
    assert item["unit_price"]["value"] == Decimal("180.00")
    assert (item["product"]["quantity"], item["product"]["quantity_unit"]) == (Decimal(1), "kg")
    assert_matches_517(adb, w, w.store_a)


def test_legacy_spec_mismatch_is_not_shown(adb: Conn, aworld: World) -> None:
    w = aworld
    # 120g 상품에 붙은 100g 기록은 EXACT 비교 값이 없다(unit_incompatible)
    regular(adb, w, w.store_a, w.sp_a, 300, N - timedelta(hours=1), quantity=Decimal(100))
    assert items(adb, w.store_a) == {}
    assert_matches_517(adb, w, w.store_a)


def test_per_unit_product(adb: Conn, aworld: World) -> None:
    w = aworld
    bunch = fresh(adb, w, "시금치 1단", Decimal(1), "bunch")
    sp = mapping(adb, w.store_a, bunch)
    rid = regular(
        adb,
        w,
        w.store_a,
        sp,
        2500,
        N - timedelta(hours=1),
        quantity=Decimal(1),
        quantity_unit="bunch",
    )
    item = items(adb, w.store_a)[bunch]
    assert item["price_id"] == rid
    assert item["unit_price"] == {
        "value": Decimal("2500.00"),
        "base_quantity": Decimal(1),
        "base_unit": "bunch",
    }
    assert_matches_517(adb, w, w.store_a)


def test_deals_and_conditional_prices_are_not_mixed(adb: Conn, aworld: World) -> None:
    w = aworld
    rid = regular(adb, w, w.store_a, w.sp_a, 1000, N - timedelta(hours=1))
    promo = promotion(adb, w, w.store_a, N - timedelta(days=1), N + timedelta(days=1))
    regular(
        adb,
        w,
        w.store_a,
        w.sp_a,
        100,
        N - timedelta(hours=1),
        price_type="PROMOTION",
        promotion_id=promo,
    )
    period = {"valid_from": N - timedelta(days=1), "valid_until": N + timedelta(days=2)}
    regular(
        adb, w, w.store_a, w.sp_a, 150, N - timedelta(hours=1), price_type="MEMBER",
        conditions=Jsonb({"description": "회원"}), **period,
    )  # fmt: skip
    regular(
        adb, w, w.store_a, w.sp_a, 200, N - timedelta(hours=1), price_type="CLEARANCE", **period
    )
    # 행사가만 있는 상품은 나오지 않는다
    regular(
        adb, w, w.store_a, w.sp_a2, 500, N - timedelta(hours=1), price_type="CARD",
        conditions=Jsonb({"description": "카드", "card_issuer": "가카드"}), **period,
    )  # fmt: skip
    got = items(adb, w.store_a)
    assert set(got) == {w.product} and got[w.product]["price_id"] == rid
    assert_matches_517(adb, w, w.store_a)


def test_corrected_and_revoked(adb: Conn, aworld: World) -> None:
    w = aworld
    old = regular(adb, w, w.store_a, w.sp_a, 1100, N - timedelta(hours=1))
    fixed = regular(adb, w, w.store_a, w.sp_a, 1300, N - timedelta(hours=1), supersedes_id=old)
    revoke(adb, w, regular(adb, w, w.store_a, w.sp_a2, 400, N - timedelta(hours=1)))
    got = items(adb, w.store_a)
    assert set(got) == {w.product} and got[w.product]["price_id"] == fixed
    assert_matches_517(adb, w, w.store_a)


@pytest.mark.parametrize("target", ["store_products", "products", "product_groups", "categories"])
def test_inactive_parent_is_hidden(adb: Conn, aworld: World, target: str) -> None:
    w = aworld
    regular(adb, w, w.store_a, w.sp_a, 1000, N - timedelta(hours=1))
    regular(adb, w, w.store_a, w.sp_a2, 1000, N - timedelta(hours=1))
    assert len(items(adb, w.store_a)) == 2
    row = {
        "store_products": w.sp_a,
        "products": w.product,
        "product_groups": w.group,
        "categories": w.category,
    }[target]
    adb.execute(f"update app.{target} set active = false where id = %s", (row,))  # pyright: ignore[reportArgumentType]
    got = items(adb, w.store_a)
    assert w.product not in got
    assert_matches_517(adb, w, w.store_a)


def test_mixed_region_matches_517_for_every_store(adb: Conn, mixed: dict[str, Any]) -> None:
    """5.16·5.17 테스트의 섞인 자료에서 마트마다 5.17 REGULAR의 그 마트 가격과 같다.

    섞인 자료: 같은 날 여러 건, 정정, 철회, 168시간 정각, 규격 불일치, 단·망·팩, 규격 없는 상품,
    행사·회원·카드가.
    """
    w = mixed["w"]
    stores = [
        cast(uuid.UUID, r[0])
        for r in adb.execute(
            "select id from app.stores where region_id = %s and active", (w.region,)
        ).fetchall()
    ]
    assert len(stores) >= 3
    for store_id in stores:
        assert_matches_517(adb, w, store_id)
    for edge in (N + TICK, N + timedelta(hours=30)):
        for store_id in stores:
            assert_matches_517(adb, w, store_id, edge)
    a = items(adb, w.store_a)
    assert a[w.product]["price_id"] == mixed["reps"][w.store_a]


# ── 시각 경계 ──


def test_168_hour_boundary_and_display_until(adb: Conn, aworld: World) -> None:
    w = aworld
    seen = N - timedelta(hours=5)
    rid = regular(adb, w, w.store_a, w.sp_a, 1000, seen)
    edge = seen + WEEK
    assert items(adb, w.store_a, edge)[w.product]["display_until"] == edge + TICK
    assert_matches_517(adb, w, w.store_a, edge)
    assert items(adb, w.store_a, edge + TICK) == {}
    assert_matches_517(adb, w, w.store_a, edge + TICK)
    # 관측이 기준 시각보다 5분 넘게 미래인 기록은 아직 내지 않는다(5.4 future_observed)
    skew = seen - timedelta(minutes=5)
    assert items(adb, w.store_a, skew)[w.product]["price_id"] == rid
    assert items(adb, w.store_a, skew - TICK) == {}
    assert_matches_517(adb, w, w.store_a, skew - TICK)


def test_regular_with_end_uses_earlier_boundary(adb: Conn, aworld: World) -> None:
    w = aworld
    seen = N - timedelta(hours=1)
    end = N + timedelta(hours=10)
    regular(
        adb, w, w.store_a, w.sp_a, 1000, seen, valid_from=N - timedelta(days=1), valid_until=end
    )
    late = N + timedelta(days=30)
    regular(
        adb, w, w.store_a, w.sp_a2, 1000, seen, valid_from=N - timedelta(days=1), valid_until=late
    )
    got = items(adb, w.store_a)
    assert got[w.product]["display_until"] == end  # 종료가 먼저
    assert got[w.product2]["display_until"] == seen + WEEK + TICK  # 168시간이 먼저
    assert w.product in items(adb, w.store_a, end - TICK)
    assert w.product not in items(adb, w.store_a, end)
    assert_matches_517(adb, w, w.store_a, end)
    # 시작 전인 일반가는 아직 내지 않는다
    regular(
        adb,
        w,
        w.store_b,
        w.sp_b,
        900,
        seen,
        valid_from=N + timedelta(hours=1),
        valid_until=N + timedelta(days=1),
    )
    assert items(adb, w.store_b) == {}
    assert w.product in items(adb, w.store_b, N + timedelta(hours=1))


# ── 정렬·쪽 나누기 ──


def catalog(adb: Conn, w: World) -> list[uuid.UUID]:
    """카테고리 3개(sort_order 2·1·1, 이름 다름) x 상품 3개씩. 기대 순서를 돌려준다."""
    expected: list[uuid.UUID] = []
    tag = uuid.uuid4().hex[:8]
    specs = [(1, "가 채소"), (1, "나 과일"), (2, "가 우유")]
    for order, name in specs:
        category = insert(
            adb,
            "categories",
            {
                "code": f"t26-{tag}-{order}-{len(expected)}",
                "name": name,
                "base_quantity": Decimal(100),
                "base_unit": "g",
                "sort_order": order,
            },
        )
        group = insert(adb, "product_groups", {"category_id": category, "name": f"{name} 묶음"})
        made: list[tuple[str, uuid.UUID]] = []
        for product_name in ("다 상품", "가 상품", "나 상품"):
            pid = insert(adb, "products", product_values(group, name=f"{product_name} {name}"))
            sp = mapping(adb, w.store_a, pid)
            regular(adb, w, w.store_a, sp, 1000, N - timedelta(hours=1))
            made.append((product_name, pid))
        expected.extend(pid for _, pid in sorted(made))
    return expected


def test_sort_by_category_then_product_name(adb: Conn, aworld: World) -> None:
    w = aworld
    expected = catalog(adb, w)
    rows, _ = listing(adb, w.store_a)
    assert [r["product"]["id"] for r in rows] == expected


@pytest.mark.parametrize("limit", [1, 2, 4, 9, 10])
def test_paging_has_no_duplicates_or_gaps(adb: Conn, aworld: World, limit: int) -> None:
    w = aworld
    expected = catalog(adb, w)
    seen: list[uuid.UUID] = []
    cursor: str | None = None
    for _ in range(20):
        rows, cursor = listing(adb, w.store_a, limit=limit, cursor=cursor)
        assert len(rows) <= limit
        seen.extend(r["product"]["id"] for r in rows)
        if cursor is None:
            break
    assert seen == expected


def test_cursor_is_bound_to_store(adb: Conn, aworld: World) -> None:
    w = aworld
    catalog(adb, w)
    regular(adb, w, w.store_b, w.sp_b, 1000, N - timedelta(hours=1))
    _, cursor = listing(adb, w.store_a, limit=1)
    assert cursor is not None
    with pytest.raises(AppError) as caught:
        listing(adb, w.store_b, cursor=cursor)
    assert caught.value.status_code == 400
    # 다른 목록 종류(5.14)의 커서도 거부한다
    other = encode_cursor("promotions", [N.isoformat(), str(uuid.uuid4())])
    with pytest.raises(AppError) as caught:
        listing(adb, w.store_a, cursor=other)
    assert caught.value.status_code == 400


# ── 규모 ──


def test_thousand_products_speed(mdb: Conn, mworld: World) -> None:
    """마트 1곳 상품 1,000개(상품마다 기록 2건). 쿼리 2번(listing이 확인).

    빈 테이블에 막 넣은 행은 통계가 없어 느린 계획을 고를 수 있다(3.4초, ANALYZE 뒤 0.14초).
    그래서 ANALYZE를 할 수 있는 소유자 연결로 넣고 잰다. 소유자는 RLS를 건너뛰므로 API 역할이
    치르는 RLS 비용은 이 시간에 들어 있지 않다.
    """
    w = mworld
    products = [
        {**product_values(w.group, name=f"속도 {i:04d}"), "id": uuid.uuid4()} for i in range(1000)
    ]
    insert_many(mdb, "products", products)
    maps = [{"id": uuid.uuid4(), "store_id": w.store_a, "product_id": p["id"]} for p in products]
    insert_many(mdb, "store_products", maps)
    rows = [
        price_values(
            w,
            store_id=w.store_a,
            store_product_id=m["id"],
            sale_price=1000 + i + j,
            quantity=Decimal(120),
            quantity_unit="g",
            observed_at=N - timedelta(hours=1 + j),
        )
        for i, m in enumerate(maps)
        for j in range(2)
    ]
    insert_many(mdb, "price_records", rows)
    mdb.execute("analyze app.products, app.store_products, app.price_records, app.stores")
    started = time.perf_counter()
    first, cursor = listing(mdb, w.store_a, limit=100)
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert len(first) == 100 and cursor is not None
    total = len(first)
    while cursor is not None:
        page, cursor = listing(mdb, w.store_a, limit=100, cursor=cursor)
        total += len(page)
    assert total == 1000
    check_speed(2000, store_prices=elapsed_ms)


# ── HTTP ──


def test_http_status_and_cache_headers(api: Api) -> None:
    w = api.world()
    path = f"{PUBLIC}/{w.store}/prices"
    empty = api.client.get(path)
    assert empty.status_code == 200 and empty.headers["cache-control"] == "no-store"
    assert set(empty.json()) == {"as_of", "items", "next_cursor"}
    assert empty.json()["items"] == []
    api.ok_price(w, sale_price="1200")
    body = api.client.get(path).json()
    (item,) = body["items"]
    assert set(item) == {
        "price_id", "sale_price", "unit_price", "observed_at", "display_until", "source_type",
        "product",
    }  # fmt: skip
    assert item["sale_price"] == "1200" and item["unit_price"]["value"] == "1000.00"
    assert set(item["product"]) == {
        "id", "name", "brand", "origin", "category_code", "quantity", "quantity_unit", "pack_count",
    }  # fmt: skip
    for hidden in ("전단지", "label", "created_by", "가격 담당", w.sp, w.source):
        assert hidden not in api.client.get(path).text
    for url, status in [
        (f"{PUBLIC}/bad/prices", 422),
        (f"{PUBLIC}/{uuid.uuid4()}/prices", 404),
        (f"{path}?cursor=x", 400),
        (f"{path}?limit=0", 422),
    ]:
        r = api.client.get(url)
        assert r.status_code == status and r.headers["cache-control"] == "no-store", url
    # 기존 /stores·/stores/{id}의 헤더는 그대로(no-store 없음)
    code = api.client.get(f"{PUBLIC}/{w.store}").json()["region_code"]
    for url in (f"{PUBLIC}/{w.store}", f"{PUBLIC}?region={code}", f"{PUBLIC}/{uuid.uuid4()}"):
        assert "cache-control" not in api.client.get(url).headers, url


@pytest.mark.parametrize("target", ["stores", "regions"])
def test_inactive_store_or_region_is_404(api: Api, target: str) -> None:
    w = api.world()
    api.ok_price(w)
    path = f"{PUBLIC}/{w.store}/prices"
    assert api.client.get(path).status_code == 200
    target_id = w.store if target == "stores" else w.region
    assert api.patch(target, target_id, {"active": False}).status_code == 200
    r = api.client.get(path)
    assert r.status_code == 404 and r.headers["cache-control"] == "no-store"


def test_db_unavailable(client: TestClient) -> None:
    """DB에 닿지 못하면 503이고 이 오류도 캐시하지 않는다(마트 일반가)."""
    r = client.get(f"{PUBLIC}/{uuid.uuid4()}/prices")
    assert r.status_code == 503 and r.headers["cache-control"] == "no-store"
    assert r.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
