"""T22 공개 상품 검색의 가격 판정(contract 5.16절). 기준 시각을 직접 넘기고 DB에 직접 기록을 넣는다.

- 일반가 요약이 단일 상품 비교(T09 로더 + compare)의 EXACT·REGULAR 결과와 같은지 대조한다
- on_deal이 5.14 공개 행사 목록과 같은지, refresh_at 경계, 쿼리 수가 상품 수와 무관한지 본다
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from psycopg.rows import dict_row, tuple_row
from psycopg.types.json import Jsonb

from app.modules.comparison.engine import compare
from app.modules.comparison.loader import load_comparison_input
from app.modules.comparison.model import Bucket, ComparisonType
from app.modules.comparison.output import decimal2
from app.modules.product import service
from app.modules.promotion import service as promotion_service
from tests.comparison.factories import N
from tests.db.helpers import (
    Conn,
    World,
    add_source,
    insert,
    insert_price,
    product_values,
    revoke,
)

TICK = timedelta(microseconds=1)
WEEK = timedelta(hours=168)


def code_of(conn: Conn, region: uuid.UUID) -> str:
    row = conn.execute("select code from app.regions where id = %s", (region,)).fetchone()
    assert row is not None
    return str(row[0])


def search(
    conn: Conn,
    w: World,
    now: datetime = N,
    *,
    q: str | None = None,
    limit: int = 100,
    cursor: str | None = None,
) -> dict[str, Any]:
    region = code_of(conn, w.region)
    conn.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
    try:
        filters = {"q": q, "category": None, "group": w.group}
        return service.search_public(conn, region, filters, now, cursor, limit)  # pyright: ignore[reportArgumentType]
    finally:
        conn.row_factory = tuple_row  # pyright: ignore[reportAttributeAccessIssue]


def by_id(body: dict[str, Any]) -> dict[uuid.UUID, dict[str, Any]]:
    return {item["id"]: item for item in body["items"]}


def oracle(conn: Conn, w: World, product: uuid.UUID, now: datetime) -> dict[str, Any] | None:
    """단일 상품 비교(T09)로 같은 값을 계산한다: EXACT·REGULAR 대표가 중 최저 1건 + 마트 수."""
    data = load_comparison_input(conn, product, w.region, now)
    assert data is not None
    result = compare(data, now)
    group = result.group(ComparisonType.EXACT, Bucket.REGULAR)
    if group.store_count == 0:
        return None
    reps = [result.record(i) for i in group.representatives]
    best = min(reps, key=lambda r: (r.value, str(r.store_id)))
    assert best.value is not None
    observed = next(r.observed_at for r in data.records if r.id == best.record_id)
    return {
        "sale_price": Decimal(best.sale_price),
        "value": decimal2(best.value),
        "store_count": group.store_count,
        "observed_at": observed,
    }


def summary(item: dict[str, Any]) -> dict[str, Any] | None:
    regular = item["regular"]
    if regular is None:
        return None
    return {
        "sale_price": regular["sale_price"],
        "value": regular["unit_price"]["value"],
        "store_count": regular["store_count"],
        "observed_at": regular["observed_at"],
    }


def store(conn: Conn, region: uuid.UUID, name: str) -> uuid.UUID:
    return insert(conn, "stores", {"region_id": region, "name": name})


def mapping(conn: Conn, store_id: uuid.UUID, product: uuid.UUID) -> uuid.UUID:
    return insert(conn, "store_products", {"store_id": store_id, "product_id": product})


def regular(
    conn: Conn,
    w: World,
    store_id: uuid.UUID,
    sp: uuid.UUID,
    sale: int,
    observed: datetime,
    **kw: object,
) -> uuid.UUID:
    values: dict[str, object] = {
        "store_id": store_id,
        "store_product_id": sp,
        "sale_price": sale,
        "quantity": Decimal(120),
        "quantity_unit": "g",
        "observed_at": observed,
    }
    values.update(kw)
    return insert_price(conn, w, **values)


def promotion(
    conn: Conn, w: World, store_id: uuid.UUID, start: datetime, end: datetime
) -> uuid.UUID:
    return insert(
        conn,
        "promotions",
        {
            "store_id": store_id,
            "source_id": w.source,
            "title": "기간 행사",
            "valid_from": start,
            "valid_until": end,
        },
    )


@pytest.fixture
def mixed(adb: Conn, aworld: World) -> Iterator[dict[str, Any]]:
    """여러 규칙이 섞인 한 지역. 값은 기준 시각 N 기준."""
    w, conn = aworld, adb
    store_c = store(conn, w.region, "C마트")
    store_e = store(conn, w.region, "E마트(비활성 예정)")
    other_region = insert(conn, "regions", {"code": f"t22-{uuid.uuid4().hex[:10]}", "name": "다른"})
    store_d = store(conn, other_region, "다른 지역 마트")
    p = w.product
    sp_c, sp_d, sp_e = (mapping(conn, s, p) for s in (store_c, store_d, store_e))

    # A: 같은 마트 여러 기록 — 최근 KST 관측일 → 낮은 값(900) → id
    regular(conn, w, w.store_a, w.sp_a, 1000, N - timedelta(hours=2))
    a_rep = regular(conn, w, w.store_a, w.sp_a, 900, N - timedelta(hours=3))
    regular(conn, w, w.store_a, w.sp_a, 500, N - timedelta(hours=30))  # 전날: 밀린다
    # B: 정정(1100 → 700). 168시간을 1µs 넘긴 기록은 stale
    b0 = regular(conn, w, w.store_b, w.sp_b, 1100, N - timedelta(hours=1))
    b_rep = regular(conn, w, w.store_b, w.sp_b, 700, N - timedelta(hours=1), supersedes_id=b0)
    regular(conn, w, w.store_b, w.sp_b, 50, N - WEEK - TICK)
    # C: 철회, 168시간 정각(포함), 규격이 다른 레거시 기록(unit_incompatible)
    revoke(conn, w, regular(conn, w, store_c, sp_c, 400, N - timedelta(hours=1)))
    c_rep = regular(conn, w, store_c, sp_c, 1200, N - WEEK)
    regular(conn, w, store_c, sp_c, 300, N - timedelta(hours=1), quantity=Decimal(100))
    # 다른 지역·비활성 마트의 싼 가격은 섞이지 않는다
    regular(conn, w, store_d, sp_d, 100, N - timedelta(hours=1))
    regular(conn, w, store_e, sp_e, 200, N - timedelta(hours=1))
    conn.execute("update app.stores set active = false where id = %s", (store_e,))
    # 행사가·회원가는 일반가에 섞이지 않는다(on_deal로만)
    promo = promotion(conn, w, w.store_a, N - timedelta(days=1), N + timedelta(days=1))
    regular(
        conn,
        w,
        w.store_a,
        w.sp_a,
        100,
        N - timedelta(hours=1),
        price_type="PROMOTION",
        promotion_id=promo,
    )
    regular(
        conn, w, w.store_b, w.sp_b, 150, N - timedelta(hours=1), price_type="MEMBER",
        conditions=Jsonb({"description": "회원"}),
        valid_from=N - timedelta(days=1), valid_until=N + timedelta(days=2),
    )  # fmt: skip

    # product2: 비활성 매핑의 가격만 → 일반가 없음
    regular(conn, w, w.store_a, w.sp_a2, 600, N - timedelta(hours=1))
    conn.execute("update app.store_products set active = false where id = %s", (w.sp_a2,))

    # 카드가·행사가만 있는 상품 → 일반가 없음, 행사 중
    deal_only = insert(conn, "products", product_values(w.group, name="행사만"))
    sp_deal = mapping(conn, w.store_a, deal_only)
    regular(
        conn, w, w.store_a, sp_deal, 800, N - timedelta(hours=1), price_type="CARD",
        conditions=Jsonb({"description": "카드 결제", "card_issuer": "가카드"}),
        valid_from=N - timedelta(days=1), valid_until=N + timedelta(days=3),
    )  # fmt: skip

    # 단·망·팩: 그 단위 1개당 금액(PER_UNIT)
    def fresh(name: str, quantity: Decimal | None, unit: str | None) -> uuid.UUID:
        made = insert(
            conn,
            "products",
            product_values(
                w.group, product_type="FRESH", name=name, quantity=quantity, quantity_unit=unit
            ),
        )
        return made

    net = fresh("양파 1망", Decimal(1), "net")
    pack = fresh("딸기 2팩", Decimal(2), "pack")
    # 규격 없는 신선식품: 기록 규격이 기준 단위(g)로 환산되면 단위가격, 망이면 낼 수 없다
    loose = fresh("대파(규격 없음)", None, None)
    loose_net = fresh("마늘(규격 없음)", None, None)
    for product, quantity, unit, sale in (
        (net, Decimal(1), "net", 3000),
        (pack, Decimal(2), "pack", 9000),
        (loose, Decimal(500), "g", 2500),
        (loose_net, Decimal(1), "net", 2500),
    ):
        sp = mapping(conn, w.store_a, product)
        regular(
            conn,
            w,
            w.store_a,
            sp,
            sale,
            N - timedelta(hours=1),
            quantity=quantity,
            quantity_unit=unit,
        )
        sp_b = mapping(conn, w.store_b, product)
        regular(
            conn,
            w,
            w.store_b,
            sp_b,
            sale + 500,
            N - timedelta(hours=2),
            quantity=quantity,
            quantity_unit=unit,
        )

    yield {
        "w": w,
        "reps": {w.store_a: a_rep, w.store_b: b_rep, store_c: c_rep},
        "deal_only": deal_only,
        "net": net,
        "pack": pack,
        "loose": loose,
        "loose_net": loose_net,
    }


def test_regular_matches_single_product_comparison(adb: Conn, mixed: dict[str, Any]) -> None:
    w: World = mixed["w"]
    for now in (N, N + TICK, N + timedelta(hours=100)):
        items = by_id(search(adb, w, now))
        assert len(items) == 7
        for product_id, item in items.items():
            assert summary(item) == oracle(adb, w, product_id, now), (product_id, now)


def test_regular_values(adb: Conn, mixed: dict[str, Any]) -> None:
    w: World = mixed["w"]
    items = by_id(search(adb, w))
    main = items[w.product]["regular"]
    # A 900 · B 700(정정본) · C 1200(168시간 정각) — 3곳, 최저는 B
    assert main["store_count"] == 3
    assert (main["sale_price"], main["unit_price"]["value"]) == (Decimal(700), Decimal("583.33"))
    assert (main["unit_price"]["base_quantity"], main["unit_price"]["base_unit"]) == (
        Decimal(100),
        "g",
    )
    assert main["observed_at"] == N - timedelta(hours=1) and main["source_type"] == "MANUAL"
    assert items[w.product]["on_deal"] is True
    assert items[w.product2]["regular"] is None and items[w.product2]["on_deal"] is False
    assert items[mixed["deal_only"]]["regular"] is None
    assert items[mixed["deal_only"]]["on_deal"] is True
    net, pack = items[mixed["net"]]["regular"], items[mixed["pack"]]["regular"]
    assert net["unit_price"] == {
        "value": Decimal("3000.00"),
        "base_quantity": Decimal(1),
        "base_unit": "net",
    }
    assert net["store_count"] == 2 and net["sale_price"] == Decimal(3000)
    assert pack["unit_price"] == {
        "value": Decimal("4500.00"),
        "base_quantity": Decimal(1),
        "base_unit": "pack",
    }
    loose = items[mixed["loose"]]["regular"]
    assert loose["unit_price"] == {
        "value": Decimal("500.00"),
        "base_quantity": Decimal(100),
        "base_unit": "g",
    }
    # 망 기록은 기준 단위(g)로 환산할 수 없어 일반가 통계가 없다(5.4 그대로)
    assert items[mixed["loose_net"]]["regular"] is None


def test_168h_boundary_and_refresh_at(adb: Conn, mixed: dict[str, Any]) -> None:
    w: World = mixed["w"]
    at_edge = search(adb, w, N)
    assert by_id(at_edge)[w.product]["regular"]["store_count"] == 3
    # C의 168시간 정각 기록이 가장 먼저 빠진다: 그 1µs 뒤가 경계
    assert at_edge["refresh_at"] == N + TICK
    after = search(adb, w, N + TICK)
    assert by_id(after)[w.product]["regular"]["store_count"] == 2
    assert after["refresh_at"] == N + timedelta(days=1)  # 다음은 A 행사가의 종료


def test_on_deal_matches_public_promotions(adb: Conn, mixed: dict[str, Any]) -> None:
    w: World = mixed["w"]
    code = code_of(adb, w.region)
    for now in (N, N + timedelta(days=1) - TICK, N + timedelta(days=1), N + timedelta(days=4)):
        adb.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
        try:
            offers, _ = promotion_service.list_public(adb, code, now, None, 100)  # pyright: ignore[reportArgumentType]
        finally:
            adb.row_factory = tuple_row  # pyright: ignore[reportAttributeAccessIssue]
        dealing = {o["product_id"] for o in offers}
        flagged = {pid for pid, item in by_id(search(adb, w, now)).items() if item["on_deal"]}
        assert flagged == dealing, now


def test_refresh_at_follows_deal_end(adb: Conn, aworld: World) -> None:
    w = aworld
    end = N + timedelta(hours=5)
    promo = promotion(adb, w, w.store_a, N - timedelta(days=1), end)
    regular(
        adb,
        w,
        w.store_a,
        w.sp_a,
        900,
        N - timedelta(hours=1),
        price_type="PROMOTION",
        promotion_id=promo,
    )
    body = search(adb, w)
    assert by_id(body)[w.product]["on_deal"] is True
    assert body["refresh_at"] == end
    assert by_id(search(adb, w, end))[w.product]["on_deal"] is False
    # 가격이 없으면 null
    assert search(adb, w, end)["refresh_at"] is None


def test_refresh_at_uses_regular_period_end(adb: Conn, aworld: World) -> None:
    w = aworld
    end = N + timedelta(hours=2)
    regular(adb, w, w.store_a, w.sp_a, 900, N - timedelta(hours=1), valid_until=end)
    body = search(adb, w)
    assert by_id(body)[w.product]["regular"]["store_count"] == 1
    assert body["refresh_at"] == end
    assert by_id(search(adb, w, end))[w.product]["regular"] is None


def test_refresh_at_covers_only_returned_page(adb: Conn, aworld: World) -> None:
    w = aworld
    early = N - WEEK + timedelta(hours=1)  # product2: 1시간 뒤 빠짐
    regular(adb, w, w.store_a, w.sp_a, 900, N - timedelta(hours=1))
    regular(adb, w, w.store_a, w.sp_a2, 900, early)
    first = search(adb, w, limit=1)
    (item,) = first["items"]
    expected = (
        early + WEEK + TICK if item["id"] == w.product2 else N - timedelta(hours=1) + WEEK + TICK
    )
    assert first["refresh_at"] == expected


class CountingConn:
    """execute 호출 수를 센다(상품 수와 무관한지)."""

    def __init__(self, conn: Conn) -> None:
        self.conn = conn
        self.calls = 0

    def execute(self, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        return self.conn.execute(*args, **kwargs)  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]


def count_queries(conn: Conn, w: World, q: str | None = None) -> int:
    region = code_of(conn, w.region)
    counting = CountingConn(conn)
    conn.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
    try:
        filters = {"q": q, "category": None, "group": w.group}
        service.search_public(counting, region, filters, N, None, 100)  # pyright: ignore[reportArgumentType]
    finally:
        conn.row_factory = tuple_row  # pyright: ignore[reportAttributeAccessIssue]
    return counting.calls


def test_query_count_does_not_grow_with_products(adb: Conn, aworld: World) -> None:
    w = aworld
    small = count_queries(adb, w)
    for i in range(30):
        product = insert(adb, "products", product_values(w.group, name=f"많은 상품 {i}"))
        for s in (w.store_a, w.store_b):
            sp = mapping(adb, s, product)
            regular(adb, w, s, sp, 1000 + i, N - timedelta(hours=1))
        insert(adb, "product_aliases", {"product_id": product, "alias": f"별칭 {i}"})
    assert count_queries(adb, w) == small == 4
    assert count_queries(adb, w, q="많은 상품") == 4
    assert len(search(adb, w)["items"]) == 32


def test_regular_reads_utc_now_regardless_of_offset(adb: Conn, aworld: World) -> None:
    w = aworld
    regular(adb, w, w.store_a, w.sp_a, 900, N - WEEK)
    kst = search(adb, w, N)
    utc = search(adb, w, N.astimezone(UTC))
    assert by_id(kst)[w.product]["regular"] == by_id(utc)[w.product]["regular"]
    assert by_id(kst)[w.product]["regular"]["store_count"] == 1


# ── 리뷰 1차 보완 ──


def test_loose_product_shows_record_spec(adb: Conn, aworld: World) -> None:
    """S2-1: 규격 없는 상품은 기록마다 양이 다르다. 판매가와 함께 그 기록의 규격을 싣는다."""
    w = aworld
    potato = insert(
        adb,
        "products",
        product_values(
            w.group, product_type="FRESH", name="감자(규격 없음)", quantity=None, quantity_unit=None
        ),
    )
    sp_a, sp_b = mapping(adb, w.store_a, potato), mapping(adb, w.store_b, potato)
    observed = N - timedelta(hours=1)
    regular(adb, w, w.store_a, sp_a, 9502, observed, quantity=Decimal(500))  # 100g당 1,900.40
    regular(adb, w, w.store_b, sp_b, 6000, observed, quantity=Decimal(300))  # 100g당 2,000
    item = by_id(search(adb, w))[potato]
    assert summary(item) == oracle(adb, w, potato, N)
    got = item["regular"]
    # 판매가가 더 싼 6,000원이 아니라 단위가격이 낮은 9,502원(500g)이다. 양을 함께 보여야 한다
    assert (got["sale_price"], got["unit_price"]["value"]) == (Decimal(9502), Decimal("1900.40"))
    assert (got["quantity"], got["quantity_unit"], got["pack_count"]) == (Decimal(500), "g", 1)
    assert got["store_count"] == 2
    assert item["quantity"] is None  # 상품 규격은 비어 있다


def test_record_spec_follows_chosen_record(adb: Conn, mixed: dict[str, Any]) -> None:
    w: World = mixed["w"]
    items = by_id(search(adb, w))
    pack = items[mixed["pack"]]["regular"]
    assert (pack["quantity"], pack["quantity_unit"], pack["pack_count"]) == (Decimal(2), "pack", 1)
    main = items[w.product]["regular"]
    assert (main["quantity"], main["quantity_unit"], main["pack_count"]) == (Decimal(120), "g", 1)


def test_correction_that_raises_price_uses_new_value(adb: Conn, aworld: World) -> None:
    """S3-3(M02): 정정본만 본다. 정정으로 값이 오르면 원본(더 쌈)이 남아 있으면 안 된다."""
    w = aworld
    observed = N - timedelta(hours=1)
    first = regular(adb, w, w.store_a, w.sp_a, 700, observed)
    fixed = regular(adb, w, w.store_a, w.sp_a, 1100, observed, supersedes_id=first)
    item = by_id(search(adb, w))[w.product]
    assert summary(item) == oracle(adb, w, w.product, N)
    assert item["regular"]["sale_price"] == Decimal(1100)
    assert item["regular"]["store_count"] == 1
    revoke(adb, w, fixed)  # 정정본을 철회해도 원본은 되살아나지 않는다
    assert by_id(search(adb, w))[w.product]["regular"] is None


def test_tied_lowest_uses_store_id_order(adb: Conn, aworld: World) -> None:
    """S3-3(M16): 최저 비교 값이 같으면 마트 id(문자열) 순 첫째의 기록을 싣는다."""
    w = aworld
    first, second = sorted((w.store_a, w.store_b), key=str)
    sp = {w.store_a: w.sp_a, w.store_b: w.sp_b}
    receipt = add_source(adb, w, "RECEIPT", second)
    regular(adb, w, first, sp[first], 1000, N - timedelta(hours=3))
    regular(adb, w, second, sp[second], 1000, N - timedelta(hours=1), source_id=receipt)
    got = by_id(search(adb, w))[w.product]["regular"]
    assert got["store_count"] == 2
    assert (got["observed_at"], got["source_type"]) == (N - timedelta(hours=3), "MANUAL")
    assert summary(by_id(search(adb, w))[w.product]) == oracle(adb, w, w.product, N)


def test_record_spec_is_record_unit_not_product_unit(adb: Conn, aworld: World) -> None:
    """1kg 상품의 1000g 기록은 EXACT(환산 규격 같음)다. 싣는 규격은 기록 값 그대로다."""
    w = aworld
    kilo = insert(
        adb,
        "products",
        product_values(w.group, name="1kg 상품", quantity=Decimal(1), quantity_unit="kg"),
    )
    sp = mapping(adb, w.store_a, kilo)
    regular(
        adb,
        w,
        w.store_a,
        sp,
        5000,
        N - timedelta(hours=1),
        quantity=Decimal(1000),
        quantity_unit="g",
    )
    got = by_id(search(adb, w))[kilo]["regular"]
    assert (got["quantity"], got["quantity_unit"], got["pack_count"]) == (Decimal(1000), "g", 1)
    assert got["unit_price"]["value"] == Decimal("500.00")


def test_loose_regular_pack_count(adb: Conn, aworld: World) -> None:
    w = aworld
    p = insert(
        adb,
        "products",
        product_values(w.group, product_type="FRESH", quantity=None, quantity_unit=None),
    )
    regular(adb, w, w.store_a, mapping(adb, w.store_a, p), 5000, N, quantity=500, pack_count=2)
    item = by_id(search(adb, w))[p]["regular"]
    assert (item["quantity"], item["quantity_unit"], item["pack_count"]) == (500, "g", 2)
    assert item["unit_price"]["value"] == 500
