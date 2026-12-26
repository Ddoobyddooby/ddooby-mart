"""T27 상품 가격 이력 GET /api/v1/products/{id}/history (contract 5.20)."""

import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.core.errors import AppError
from app.db.connection import Conn as AppConn
from app.modules.comparison.engine import KST
from app.modules.product.history import HistoryRecord, Period, ProductHistory
from app.modules.product.history_service import get_history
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
from tests.db.test_product_prices import loose_product, prices
from tests.db.test_product_search_prices import (
    TICK,
    CountingConn,
    code_of,
    mapping,
    mixed,
    promotion,
    regular,
    store,
)
from tests.db.test_public_product_search_api import PUBLIC, region_code

__all__ = ["api", "mixed", "price_admin"]

DAY = timedelta(days=1)
TODAY = N.astimezone(KST).date()


def history(
    conn: Conn,
    w: World,
    pid: UUID | None = None,
    now: datetime = N,
    period: Period = "3m",
    region: UUID | None = None,
) -> ProductHistory:
    code = code_of(conn, region or w.region)
    old = conn.row_factory
    conn.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
    try:
        counted = CountingConn(conn)
        body = get_history(cast(AppConn, counted), pid or w.product, code, period, now)
        assert counted.calls == 2  # 지역 1 + 상품·기록 1(기록·마트 수와 무관)
        return body
    finally:
        conn.row_factory = old


def ids(body: ProductHistory) -> list[UUID]:
    return [r.price_id for r in body.records]


def charted(body: ProductHistory) -> set[UUID]:
    return {r.price_id for r in body.records if r.on_chart}


def kst(day: date, hour: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=KST)


# ── 기간 ──


@pytest.mark.parametrize("zone", ["UTC", "Asia/Seoul", "America/New_York", "Pacific/Kiritimati"])
@pytest.mark.parametrize("period", ["3m", "1y"])
def test_period_edges_do_not_depend_on_session_zone(
    adb: Conn, aworld: World, zone: str, period: Period
) -> None:
    w = aworld
    adb.execute("select set_config('TimeZone', %s, true)", (zone,))
    now = kst(date(2026, 5, 31), 23)
    first = {"3m": date(2026, 3, 1), "1y": date(2025, 6, 1)}[period]
    start, end = kst(first), kst(date(2026, 6, 1))
    inside = [
        regular(adb, w, w.store_a, w.sp_a, 1000, start),
        regular(adb, w, w.store_a, w.sp_a, 1001, start + TICK),
        regular(adb, w, w.store_a, w.sp_a, 1002, now),
    ]
    regular(adb, w, w.store_a, w.sp_a, 1003, end)
    assert history(adb, w, now=now, period=period).latest_before is None
    regular(adb, w, w.store_a, w.sp_a, 1004, start - TICK)
    body = history(adb, w, now=now, period=period)
    assert (body.from_, body.to) == (first, date(2026, 5, 31))
    assert ids(body) == inside[::-1]
    assert [r.observed_on for r in body.records] == [body.to, first, first]
    assert body.latest_before == first - DAY


def test_kst_midnight_moves_the_window(adb: Conn, aworld: World) -> None:
    w = aworld
    midnight = kst(TODAY)
    late = regular(adb, w, w.store_a, w.sp_a, 1000, midnight - TICK)
    soon = regular(adb, w, w.store_a, w.sp_a, 1100, midnight)
    before = history(adb, w, now=midnight - TICK)
    # 5분 안의 미래 관측이라도 to(KST 오늘)를 넘으면 싣지 않는다
    assert ids(before) == [late] and before.to == TODAY - DAY
    after = history(adb, w, now=midnight)
    assert ids(after) == [soon, late] and after.to == TODAY
    assert [r.observed_on for r in after.records] == [TODAY, TODAY - DAY]
    assert charted(after) == {soon, late}


def test_future_observation(adb: Conn, aworld: World) -> None:
    w = aworld
    edge = N + timedelta(minutes=5)
    allowed = regular(adb, w, w.store_a, w.sp_a, 1000, edge)
    regular(adb, w, w.store_a, w.sp_a, 900, edge + TICK)
    body = history(adb, w)
    assert ids(body) == [allowed] and charted(body) == {allowed}


def test_naive_now_is_rejected(adb: Conn, aworld: World) -> None:
    with pytest.raises(ValueError, match="시간대"):
        history(adb, aworld, now=datetime(2026, 12, 25))


# ── on_chart와 값 ──


def test_on_chart_picks_one_per_store_and_day(adb: Conn, aworld: World) -> None:
    w = aworld
    hour = timedelta(hours=1)
    regular(adb, w, w.store_a, w.sp_a, 1200, N)
    low = regular(adb, w, w.store_a, w.sp_a, 1000, N - hour)
    regular(adb, w, w.store_a, w.sp_a, 1100, N - 2 * hour)
    other = regular(adb, w, w.store_b, w.sp_b, 1500, N)
    past = regular(adb, w, w.store_a, w.sp_a, 1300, N - DAY)
    # 규격이 다른 옛 기록: 더 싸도 값이 없어 그래프에서 빠진다
    odd = regular(adb, w, w.store_a, w.sp_a, 100, N, quantity=Decimal(100))
    body = history(adb, w)
    assert charted(body) == {low, other, past}
    values = {r.price_id: r.value for r in body.records}
    assert values[odd] is None and values[low] == 1000
    assert (body.mode, body.base_quantity, body.base_unit) == ("AMOUNT", None, None)


def test_on_chart_ties_go_to_id_not_latest(adb: Conn, aworld: World) -> None:
    """같은 값이면 관측 시각이 아니라 가격 id 순(5.4 D1). id 순서와 시각 순서를 양쪽 다 본다."""
    w = aworld
    low, high = sorted((uuid4() for _ in range(2)), key=str)
    for store_id, sp, order in ((w.store_a, w.sp_a, (low, high)), (w.store_b, w.sp_b, None)):
        first, second = order or sorted((uuid4() for _ in range(2)), key=str, reverse=True)
        # 같은 날 같은 내용은 DB가 막으므로 기간만 다르게 둔다
        regular(adb, w, store_id, sp, 1000, N - TICK, id=first, valid_until=N + DAY)
        regular(adb, w, store_id, sp, 1000, N, id=second, valid_until=N + DAY * 2)
        mine = [r for r in history(adb, w).records if r.store_id == store_id]
        assert [r.price_id for r in mine] == [second, first]
        assert [r.price_id for r in mine if r.on_chart] == [min(first, second, key=str)]


def test_tied_point_is_the_current_representative(adb: Conn, aworld: World) -> None:
    """규격 없는 상품에서 규격이 달라도 값이 같으면 5.17 대표가와 같은 기록이 점이 된다."""
    w = aworld
    pid = loose_product(adb, w)
    sp = mapping(adb, w.store_a, pid)
    low, high = sorted((uuid4() for _ in range(2)), key=str)
    regular(adb, w, w.store_a, sp, 1000, N - timedelta(hours=2), id=low, quantity=500)
    regular(adb, w, w.store_a, sp, 2000, N - timedelta(hours=1), id=high, quantity=1000)
    (rep,) = prices(adb, w, pid).groups[0].prices
    assert rep.price_id == low and charted(history(adb, w, pid)) == {low}


def test_expired_regular_price_can_be_the_point(adb: Conn, aworld: World) -> None:
    """기간이 끝난 일반가도 그날 확인한 사실이라 후보다. 오늘 점은 5.17 대표가와 다를 수 있다."""
    w = aworld
    hour = timedelta(hours=1)
    ended = regular(adb, w, w.store_a, w.sp_a, 900, N - 3 * hour, valid_until=N - hour)
    current = regular(adb, w, w.store_a, w.sp_a, 1000, N - 2 * hour)
    (rep,) = prices(adb, w).groups[0].prices
    body = history(adb, w)
    assert rep.price_id == current and ids(body) == [current, ended]
    assert charted(body) == {ended}


def test_unit_price_product(adb: Conn, aworld: World) -> None:
    w = aworld
    pid = loose_product(adb, w)
    sp = mapping(adb, w.store_a, pid)
    # 100g당 33.333…과 33.334: 둘 다 33.33이지만 반올림 전에는 앞이 싸다. 싼 쪽의 id를 더 크게 둬서
    # 반올림한 값으로 고르면(동률 → id) 늘 틀리게 한다
    low, high = sorted((uuid4() for _ in range(2)), key=str)
    cheap = regular(adb, w, w.store_a, sp, 1000, N - TICK, id=high, quantity=3000)
    dear = regular(adb, w, w.store_a, sp, 16667, N, id=low, quantity=50000)
    net = regular(adb, w, w.store_a, sp, 10, N, quantity=1, quantity_unit="net")
    kg = regular(adb, w, w.store_b, mapping(adb, w.store_b, pid), 5000, N, quantity_unit="kg",
                 quantity=1)  # fmt: skip
    body = history(adb, w, pid)
    assert (body.mode, body.base_quantity, body.base_unit) == ("UNIT_PRICE", 100, "g")
    values = {r.price_id: r.value for r in body.records}
    assert values == {
        cheap: Decimal("33.33"),
        dear: Decimal("33.33"),
        net: None,
        kg: Decimal("500.00"),
    }
    assert charted(body) == {cheap, kg}


def test_bunch_product_uses_amount(adb: Conn, aworld: World) -> None:
    w = aworld
    pid = insert(
        adb,
        "products",
        product_values(w.group, product_type="FRESH", quantity=2, quantity_unit="bunch"),
    )
    sp = mapping(adb, w.store_a, pid)
    regular(adb, w, w.store_a, sp, 3000, N, quantity=2, quantity_unit="bunch")
    body = history(adb, w, pid)
    assert body.mode == "AMOUNT" and body.records[0].value == 3000


# ── 가격 유형과 기간 ──


def test_other_types_are_listed_without_value(adb: Conn, aworld: World) -> None:
    w = aworld
    base = regular(adb, w, w.store_a, w.sp_a, 1200, N)
    promo = promotion(adb, w, w.store_a, N - DAY * 20, N - DAY * 10)
    ended = regular(
        adb, w, w.store_a, w.sp_a, 500, N - DAY * 15, price_type="PROMOTION", promotion_id=promo,
        valid_from=N - DAY * 18,
    )  # fmt: skip
    terms: dict[str, dict[str, object]] = {
        "MEMBER": {"conditions": Jsonb({"description": "회원"})},
        "CARD": {"conditions": Jsonb({"description": "카드", "card_issuer": "가카드"})},
        "BULK": {"conditions": Jsonb({"bundle_quantity": 3, "purchase_limit": 2})},
        "MULTIBUY": {"buy_count": 2, "free_count": 1},
        "CLEARANCE": {},
    }
    for kind, kw in terms.items():
        regular(adb, w, w.store_a, w.sp_a, 600, N, price_type=kind, **kw)
    body = history(adb, w)
    by_type: dict[str, HistoryRecord] = {r.price_type: r for r in body.records}
    assert set(by_type) == {"REGULAR", "PROMOTION", *terms}
    assert all(r.value is None and not r.on_chart for t, r in by_type.items() if t != "REGULAR")
    assert charted(body) == {base}
    done = by_type["PROMOTION"]
    assert done.price_id == ended
    assert (done.valid_from, done.valid_until) == (N - DAY * 18, N - DAY * 10)
    assert (by_type["MULTIBUY"].buy_count, by_type["MULTIBUY"].free_count) == (2, 1)
    assert by_type["CARD"].conditions.card_issuer == "가카드"
    bulk = by_type["BULK"].conditions
    assert (bulk.bundle_quantity, bulk.purchase_limit) == (3, 2)


def test_not_started_is_hidden_until_it_starts(adb: Conn, aworld: World) -> None:
    w = aworld
    promo = promotion(adb, w, w.store_a, N, N + DAY)
    deal = regular(
        adb, w, w.store_a, w.sp_a, 900, N - DAY, price_type="PROMOTION", promotion_id=promo
    )
    own = regular(adb, w, w.store_a, w.sp_a, 950, N - DAY * 2, valid_from=N)
    # 기간보다 앞선 같은 기록에도 같은 조건을 쓴다
    old = N - DAY * 200
    regular(adb, w, w.store_a, w.sp_a, 960, old, valid_from=N)
    regular(adb, w, w.store_a, w.sp_a, 970, old, price_type="PROMOTION", promotion_id=promo)
    before = history(adb, w, now=N - TICK)
    assert ids(before) == [] and before.latest_before is None
    after = history(adb, w)
    assert ids(after) == [deal, own]
    assert after.latest_before == old.astimezone(KST).date()


def test_promotion_without_period_and_inactive_promotion(adb: Conn, aworld: World) -> None:
    w = aworld
    old = N - DAY * 200
    unknown = regular(
        adb, w, w.store_a, w.sp_a, 900, N, price_type="PROMOTION", promotion_id=w.promo_a
    )
    regular(adb, w, w.store_a, w.sp_a, 900, old, price_type="PROMOTION", promotion_id=w.promo_a)
    body = history(adb, w)
    assert ids(body) == [unknown] and body.latest_before is not None
    assert (body.records[0].valid_from, body.records[0].valid_until) == (None, None)
    adb.execute("update app.promotions set active = false where id = %s", (w.promo_a,))
    gone = history(adb, w)
    assert ids(gone) == [] and gone.latest_before is None


# ── 정정·철회와 범위 ──


def test_corrections_and_revocations(adb: Conn, aworld: World) -> None:
    w = aworld
    wrong_day = regular(adb, w, w.store_a, w.sp_a, 500, N - DAY)
    moved = regular(adb, w, w.store_a, w.sp_a, 800, N - DAY * 3, supersedes_id=wrong_day)
    wrong_type = regular(adb, w, w.store_b, w.sp_b, 700, N)
    member = regular(
        adb, w, w.store_b, w.sp_b, 700, N, price_type="MEMBER",
        conditions=Jsonb({"description": "회원"}), supersedes_id=wrong_type,
    )  # fmt: skip
    revoke(adb, w, regular(adb, w, w.store_a, w.sp_a, 100, N))
    chain = regular(adb, w, w.store_a, w.sp_a, 200, N - DAY * 2)
    revoke(adb, w, regular(adb, w, w.store_a, w.sp_a, 300, N - DAY * 2, supersedes_id=chain))
    # 기간 밖으로 정정된 기록은 latest_before에서만 보인다
    far = regular(adb, w, w.store_a, w.sp_a, 400, N - DAY * 5)
    # KST 새벽 3시(UTC로는 전날): latest_before도 KST 날짜여야 한다
    before = TODAY - DAY * 150
    regular(adb, w, w.store_a, w.sp_a, 410, kst(before, 3), supersedes_id=far)
    revoke(adb, w, regular(adb, w, w.store_a, w.sp_a, 420, N - DAY * 140))
    body = history(adb, w)
    assert ids(body) == [member, moved] and charted(body) == {moved}
    assert body.latest_before == before


def test_scope_is_this_product_in_this_region(adb: Conn, aworld: World) -> None:
    w = aworld
    mine = regular(adb, w, w.store_a, w.sp_a, 1200, N)
    regular(adb, w, w.store_a, w.sp_a2, 900, N)  # 다른 상품
    unit = insert(adb, "products", product_values(w.group, quantity=240))  # 다른 용량
    regular(adb, w, w.store_a, mapping(adb, w.store_a, unit), 1900, N, quantity=240)
    other = insert(adb, "regions", {"code": f"t27-{uuid4().hex[:10]}", "name": "다른 지역"})
    there = store(adb, other, "다른 지역 마트")
    far = regular(adb, w, there, mapping(adb, there, w.product), 300, N)
    assert ids(history(adb, w)) == [mine]
    assert ids(history(adb, w, region=other)) == [far]


@pytest.mark.parametrize("part", ["mapping", "store"])
def test_inactive_mapping_or_store(adb: Conn, aworld: World, part: str) -> None:
    w = aworld
    kept = regular(adb, w, w.store_b, w.sp_b, 1000, N)
    for at in (N, N - DAY * 200):
        regular(adb, w, w.store_a, w.sp_a, 900, at)
    assert len(history(adb, w).records) == 2
    if part == "mapping":
        adb.execute("update app.store_products set active = false where id = %s", (w.sp_a,))
    else:
        adb.execute("update app.stores set active = false where id = %s", (w.store_a,))
    body = history(adb, w)
    assert ids(body) == [kept] and body.latest_before is None


@pytest.mark.parametrize("part", ["regions", "products", "product_groups", "categories"])
def test_inactive_product_or_region_is_404(adb: Conn, aworld: World, part: str) -> None:
    w = aworld
    queries = {
        "regions": "update app.regions set active = false where id = %s",
        "products": "update app.products set active = false where id = %s",
        "product_groups": "update app.product_groups set active = false where id = %s",
        "categories": "update app.categories set active = false where id = %s",
    }
    row = {
        "regions": w.region,
        "products": w.product,
        "product_groups": w.group,
        "categories": w.category,
    }[part]
    adb.execute(queries[part], (row,))  # pyright: ignore[reportArgumentType]
    with pytest.raises(AppError) as caught:
        history(adb, w)
    assert caught.value.status_code == 404


def test_current_representatives_are_in_history(adb: Conn, mixed: dict[str, Any]) -> None:
    """5.17 REGULAR 대표가는 이력에 같은 값으로 있다.

    그날의 점이기도 한 것은 기간이 끝난 더 싼 일반가가 없을 때만이다(이 자료에는 없다.
    있는 경우는 test_expired_regular_price_can_be_the_point).
    """
    w: World = mixed["w"]
    for pid in (w.product, mixed["net"], mixed["pack"], mixed["loose"], mixed["loose_net"]):
        reps = [p for g in prices(adb, w, pid).groups if g.bucket == "REGULAR" for p in g.prices]
        body = history(adb, w, pid)
        shown = {r.price_id: r for r in body.records}
        for rep in reps:
            mine = shown[rep.price_id]
            assert mine.on_chart and mine.sale_price == rep.sale_price
            assert mine.value == (rep.sale_price if body.mode == "AMOUNT" else rep.value)


# ── 500건 ──


def bulk(conn: Conn, w: World, rows: list[tuple[UUID, UUID, int, datetime]]) -> None:
    insert_many(
        conn,
        "price_records",
        [
            price_values(
                w, store_id=s, store_product_id=sp, sale_price=sale, observed_at=at,
                quantity=Decimal(120), quantity_unit="g",
            )
            for s, sp, sale, at in rows
        ],
    )  # fmt: skip


def test_truncation_boundary(adb: Conn, aworld: World) -> None:
    w = aworld
    # 최근 499건은 한 시간 전부터 1초 간격, 500번째와 501번째는 어제 같은 날
    bulk(
        adb,
        w,
        [
            (w.store_a, w.sp_a, 2000 + i, N - timedelta(hours=1, seconds=i))
            for i in range(499)
        ],
    )  # fmt: skip
    yesterday = kst(TODAY - DAY)
    last = regular(adb, w, w.store_a, w.sp_a, 1500, kst(TODAY) - TICK)
    exact = history(adb, w)
    assert len(exact.records) == 500 and not exact.truncated
    assert ids(exact)[-1] == last and last in charted(exact)
    # 같은 KST 날 맨 앞(0시)의 더 싼 기록은 잘리지만, on_chart는 자르기 전에 정한다
    regular(adb, w, w.store_a, w.sp_a, 1400, yesterday)
    cut = history(adb, w)
    assert ids(cut) == ids(exact) and cut.truncated
    assert last not in charted(cut) and len(charted(cut)) == 1
    # 그 전날 기록은 어제의 선택에 영향을 주지 않는다. 잘린 기록은 기간 앞의 기록이 아니다
    regular(adb, w, w.store_a, w.sp_a, 10, yesterday - TICK)
    assert charted(history(adb, w)) == charted(cut) and cut.latest_before is None


def test_year_of_twenty_stores_speed(mdb: Conn, mworld: World) -> None:
    """마트 20곳 x 365일. 쿼리 2번(history가 확인).

    통계를 만들고 잰다. 소유자 연결인 이유와 한계는 `test_thousand_products_speed`와 같다.
    """
    w = mworld
    stores = [store(mdb, w.region, f"이력{i:02d}") for i in range(20)]
    maps = [(s, mapping(mdb, s, w.product)) for s in stores]
    rows = [(s, sp, 1000 + (i * 7 + d) % 90, N - DAY * d) for i, (s, sp) in enumerate(maps)
            for d in range(365)]  # fmt: skip
    for i in range(0, len(rows), 3650):
        bulk(mdb, w, rows[i : i + 3650])
    mdb.execute("analyze app.products, app.store_products, app.price_records, app.promotions")
    took: dict[str, float] = {}
    for period in ("3m", "1y"):
        started = time.perf_counter()
        body = history(mdb, w, period=period)
        took[period] = (time.perf_counter() - started) * 1000
        assert len(body.records) == 500 and body.truncated
        assert all(r.on_chart for r in body.records)
        assert (body.latest_before is None) == (period == "1y")
    check_speed(2000, history_3m=took["3m"], history_1y=took["1y"])


# ── HTTP ──


def test_http(api: Api) -> None:
    w = api.world()
    region = region_code(api, w)
    path = f"{PUBLIC}/{w.product}/history"
    for url, params, status in [
        (path, {}, 422),
        (path, {"region": "a b"}, 422),
        (path, {"region": region, "period": "6m"}, 422),
        (path, {"region": region, "period": ""}, 422),
        (f"{PUBLIC}/bad/history", {"region": region}, 422),
        (path, {"region": "unknown"}, 404),
        (f"{PUBLIC}/{uuid4()}/history", {"region": region}, 404),
        (path, {"region": region, "period": "1y"}, 200),
        (path, {"region": region}, 200),
    ]:
        r = api.client.get(url, params=params)
        assert r.status_code == status and r.headers["cache-control"] == "no-store", (url, params)
    empty = r.json()
    assert set(empty) == {
        "as_of", "period", "from", "to", "mode", "base_quantity", "base_unit", "records",
        "truncated", "latest_before",
    }  # fmt: skip
    assert (empty["period"], empty["records"], empty["truncated"]) == ("3m", [], False)
    assert empty["latest_before"] is None
    today = datetime.fromisoformat(empty["as_of"]).astimezone(KST).date()
    assert empty["to"] == today.isoformat()
    made = api.ok_price(w, sale_price="1200")
    r = api.client.get(path, params={"region": region})
    (item,) = r.json()["records"]
    assert set(item) == {
        "price_id", "store_id", "store_name", "price_type", "sale_price", "value", "on_chart",
        "observed_at", "observed_on", "source_type", "quantity", "quantity_unit", "pack_count",
        "buy_count", "free_count", "conditions", "valid_from", "valid_until",
    }  # fmt: skip
    assert (item["price_id"], item["sale_price"], item["value"]) == (made["id"], "1200", "1200")
    assert item["on_chart"] is True and item["store_id"] == w.store
    observed = datetime.fromisoformat(item["observed_at"])
    assert observed.utcoffset() == UTC.utcoffset(None)
    assert item["observed_on"] == observed.astimezone(KST).date().isoformat()
    for hidden in ("전단지", "label", "created_by", "가격 담당", w.sp, w.source, "supersede",
                   "mapping", "excluded"):  # fmt: skip
        assert hidden not in r.text


def test_db_unavailable(client: TestClient) -> None:
    r = client.get(f"{PUBLIC}/{uuid4()}/history", params={"region": "test"})
    assert r.status_code == 503 and r.headers["cache-control"] == "no-store"
