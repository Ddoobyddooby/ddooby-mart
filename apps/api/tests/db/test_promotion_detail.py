"""T26 행사 상세 GET /api/v1/promotions/{id}와 목록 store 필터 (contract 5.19절 (1)·(2)).

서비스는 기준 시각을 직접 넘겨 경계를 본다. 상세 항목과 마트별 목록은 같은 기준 시각의 5.14 목록에서
잘라 낸 것과 같아야 한다.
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
from app.modules.promotion import service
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
    CountingConn,
    code_of,
    mapping,
    promotion,
    regular,
    store,
)
from tests.db.test_public_promotions_api import PUBLIC, member, period, region_code

__all__ = ["api", "price_admin"]

DAY = timedelta(days=1)


Page = tuple[list[dict[str, Any]], str | None]
Detail = tuple[dict[str, Any], list[dict[str, Any]], str | None]


def listing(
    conn: Conn,
    code: str,
    now: datetime = N,
    *,
    store_id: uuid.UUID | None = None,
    limit: int = 100,
    cursor: str | None = None,
) -> Page:
    old = conn.row_factory
    conn.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
    try:
        return service.list_public(cast(AppConn, conn), code, now, cursor, limit, store_id)
    finally:
        conn.row_factory = old


def full_list(conn: Conn, w: World, now: datetime = N) -> list[dict[str, Any]]:
    rows, cursor = listing(conn, code_of(conn, w.region), now)
    assert cursor is None
    return rows


def store_list(
    conn: Conn,
    w: World,
    store_id: uuid.UUID,
    now: datetime = N,
    *,
    limit: int = 100,
    cursor: str | None = None,
) -> Page:
    return listing(
        conn, code_of(conn, w.region), now, store_id=store_id, limit=limit, cursor=cursor
    )


def detail(
    conn: Conn,
    promotion_id: uuid.UUID,
    region: str,
    now: datetime = N,
    *,
    limit: int = 100,
    cursor: str | None = None,
) -> Detail:
    counted = CountingConn(conn)
    old = conn.row_factory
    conn.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
    try:
        result = service.get_public(
            cast(AppConn, counted), promotion_id, region, now, cursor, limit
        )
    finally:
        conn.row_factory = old
    assert counted.calls == 2  # 행사 1 + 5.14 후보 1(상품·기록 수와 무관)
    return result


def detail_status(conn: Conn, promotion_id: uuid.UUID, region: str, now: datetime = N) -> int:
    try:
        detail(conn, promotion_id, region, now)
    except AppError as exc:
        return exc.status_code
    return 200


def ids(rows: list[dict[str, Any]]) -> list[uuid.UUID]:
    return [r["id"] for r in rows]


def deal(
    conn: Conn,
    w: World,
    promo: uuid.UUID,
    sale: int = 900,
    *,
    store_id: uuid.UUID | None = None,
    sp: uuid.UUID | None = None,
    observed: datetime = N - timedelta(hours=1),
    **kw: object,
) -> uuid.UUID:
    return regular(
        conn,
        w,
        store_id or w.store_a,
        sp or w.sp_a,
        sale,
        observed,
        price_type="PROMOTION",
        promotion_id=promo,
        **kw,
    )


# ── 행사 상세: 기간 경계 ──


def test_period_start_inclusive_end_exclusive(adb: Conn, aworld: World) -> None:
    w = aworld
    start, end = N - DAY, N + DAY
    promo = promotion(adb, w, w.store_a, start, end)
    pid = deal(adb, w, promo, observed=start)
    code = code_of(adb, w.region)
    assert detail_status(adb, promo, code, start - TICK) == 404
    for now in (start, start + TICK, end - TICK):
        head, rows, _ = detail(adb, promo, code, now)
        assert ids(rows) == [pid]
        assert (head["valid_from"], head["valid_until"]) == (start, end)
        assert (head["store_id"], head["title"]) == (w.store_a, "기간 행사")
        assert rows[0]["display_until"] == end
    assert detail_status(adb, promo, code, end) == 404
    assert detail_status(adb, promo, code, end + TICK) == 404


@pytest.mark.parametrize(
    "period",
    [(None, None), (N - DAY, None), (None, N + DAY)],
    ids=["unknown", "start-only", "end-only"],
)
def test_unknown_or_half_period_is_404(
    adb: Conn, aworld: World, period: tuple[datetime | None, datetime | None]
) -> None:
    w = aworld
    promo = insert(
        adb,
        "promotions",
        {
            "store_id": w.store_a,
            "source_id": w.source,
            "title": "기간 모름",
            "valid_from": period[0],
            "valid_until": period[1],
        },
    )
    deal(adb, w, promo)
    assert detail_status(adb, promo, code_of(adb, w.region)) == 404
    assert full_list(adb, w) == []


def test_inactive_and_replaced_promotions_are_404(adb: Conn, aworld: World) -> None:
    w = aworld
    code = code_of(adb, w.region)
    inactive = promotion(adb, w, w.store_a, N - DAY, N + DAY)
    deal(adb, w, inactive)
    adb.execute("update app.promotions set active = false where id = %s", (inactive,))
    assert detail_status(adb, inactive, code) == 404
    # 기간 확정으로 대체된 행사(대체된 쪽은 DB가 비활성으로 묶는다)
    old = w.promo_a
    new = insert(
        adb,
        "promotions",
        {
            "store_id": w.store_a,
            "source_id": w.source,
            "title": "확정",
            "valid_from": N - DAY,
            "valid_until": N + DAY,
            "replaces_id": old,
            "confirm_key": f"t26-{uuid.uuid4().hex}",
        },
    )
    adb.execute("update app.promotions set active = false where id = %s", (old,))
    assert detail_status(adb, old, code) == 404
    assert detail_status(adb, new, code) == 200
    assert detail_status(adb, uuid.uuid4(), code) == 404


def test_replaced_promotion_is_404_even_if_still_active(adb: Conn, aworld: World) -> None:
    """DB 트리거가 대체된 행사를 비활성으로 묶지만, 조회도 대체 관계를 따로 본다."""
    w = aworld
    code = code_of(adb, w.region)
    old = promotion(adb, w, w.store_a, N - DAY, N + DAY)
    try:
        with adb.transaction():
            insert(
                adb,
                "promotions",
                {
                    "store_id": w.store_a,
                    "source_id": w.source,
                    "title": "대체",
                    "valid_from": N - DAY,
                    "valid_until": N + DAY,
                    "replaces_id": old,
                    "confirm_key": f"t26-{uuid.uuid4().hex}",
                },
            )
    except Exception:  # DB가 활성 행사의 대체 자체를 막으면 이 경로는 생길 수 없다
        pytest.skip("DB가 활성 행사의 대체를 막는다")
    assert detail_status(adb, old, code) == 404


@pytest.mark.parametrize("target", ["stores", "regions"])
def test_inactive_store_or_region_is_404(adb: Conn, aworld: World, target: str) -> None:
    w = aworld
    code = code_of(adb, w.region)
    promo = promotion(adb, w, w.store_a, N - DAY, N + DAY)
    deal(adb, w, promo)
    assert detail_status(adb, promo, code) == 200
    row = w.store_a if target == "stores" else w.region
    adb.execute(f"update app.{target} set active = false where id = %s", (row,))  # pyright: ignore[reportArgumentType]
    assert detail_status(adb, promo, code) == 404


def test_other_region_is_404(adb: Conn, aworld: World) -> None:
    w = aworld
    other = insert(adb, "regions", {"code": f"t26-{uuid.uuid4().hex[:10]}", "name": "다른"})
    other_code = code_of(adb, other)
    promo = promotion(adb, w, w.store_a, N - DAY, N + DAY)
    deal(adb, w, promo)
    assert detail_status(adb, promo, other_code) == 404
    assert detail_status(adb, promo, "t26-none") == 404


# ── 행사 상세: 항목 ──


def test_promotion_without_prices_is_empty(adb: Conn, aworld: World) -> None:
    w = aworld
    promo = promotion(adb, w, w.store_a, N - DAY, N + DAY)
    head, rows, cursor = detail(adb, promo, code_of(adb, w.region))
    assert head["id"] == promo and rows == [] and cursor is None


def test_items_follow_514_rules(adb: Conn, aworld: World) -> None:
    w = aworld
    code = code_of(adb, w.region)
    promo = promotion(adb, w, w.store_a, N - DAY, N + DAY)
    # 정정: 새 기록만
    old = deal(adb, w, promo, 1000)
    fixed = deal(adb, w, promo, 950, supersedes_id=old)
    # 철회
    revoke(adb, w, deal(adb, w, promo, 800, sp=w.sp_a2))
    _, rows, _ = detail(adb, promo, code)
    assert ids(rows) == [fixed]
    # 비활성 상품은 빠진다(행사는 그대로 200)
    adb.execute("update app.products set active = false where id = %s", (w.product,))
    _, rows, _ = detail(adb, promo, code)
    assert rows == []


def test_same_product_in_two_promotions_list_and_detail_agree(adb: Conn, aworld: World) -> None:
    """같은 마트의 같은 상품이 두 행사에 있으면 5.14는 같은 거래로 보고 1건만 남긴다(D1).
    상세는 그 목록을 행사로 나눈 것이라 두 상세를 합치면 목록과 같다(어긋나지 않음)."""
    w = aworld
    code = code_of(adb, w.region)
    first = promotion(adb, w, w.store_a, N - DAY, N + DAY)
    second = promotion(adb, w, w.store_a, N - DAY, N + 2 * DAY)
    deal(adb, w, first, 900)
    kept = deal(adb, w, second, 800)  # 같은 관측일, 더 낮은 금액
    other = deal(adb, w, first, 700, sp=w.sp_a2)
    listed = full_list(adb, w)
    assert set(ids(listed)) == {kept, other}
    _, in_first, _ = detail(adb, first, code)
    _, in_second, _ = detail(adb, second, code)
    assert ids(in_first) == [other] and ids(in_second) == [kept]
    assert sorted(ids(in_first) + ids(in_second), key=str) == sorted(ids(listed), key=str)
    by_id = {r["id"]: r for r in listed}
    for row in in_first + in_second:
        assert row == by_id[row["id"]]


def test_items_and_paging(adb: Conn, aworld: World) -> None:
    w = aworld
    code = code_of(adb, w.region)
    promo = promotion(adb, w, w.store_a, N - DAY, N + DAY)
    other_promo = promotion(adb, w, w.store_a, N - DAY, N + DAY)
    made: list[uuid.UUID] = []
    for i in range(7):
        pid = insert(adb, "products", product_values(w.group, name=f"행사 상품 {i}"))
        made.append(deal(adb, w, promo, 1000 + i, sp=mapping(adb, w.store_a, pid)))
    deal(adb, w, other_promo, 500)
    expected = [r["id"] for r in full_list(adb, w) if r["promotion_id"] == promo]
    assert sorted(expected, key=str) == sorted(made, key=str)
    for limit in (1, 2, 3, 7, 8):
        seen: list[uuid.UUID] = []
        cursor: str | None = None
        for _ in range(20):
            _, rows, cursor = detail(adb, promo, code, limit=limit, cursor=cursor)
            assert len(rows) <= limit
            seen.extend(ids(rows))
            if cursor is None:
                break
        assert seen == expected, limit
    _, _, cursor = detail(adb, promo, code, limit=1)
    assert cursor is not None
    with pytest.raises(AppError) as caught:  # 다른 행사의 커서
        detail(adb, other_promo, code, cursor=cursor)
    assert caught.value.status_code == 400
    with pytest.raises(AppError) as caught:  # 목록 커서
        detail(adb, promo, code, cursor=encode_cursor("promotions", [N.isoformat(), str(promo)]))
    assert caught.value.status_code == 400


def test_display_until_per_item(adb: Conn, aworld: World) -> None:
    w = aworld
    code = code_of(adb, w.region)
    end = N + DAY
    promo = promotion(adb, w, w.store_a, N - DAY, end)
    early = N + timedelta(hours=3)
    pid = deal(adb, w, promo, valid_from=N - DAY, valid_until=early)
    _, rows, _ = detail(adb, promo, code)
    assert rows[0]["id"] == pid and rows[0]["display_until"] == early
    assert detail(adb, promo, code, early)[1] == []  # 행사는 남고 항목만 끝난다


# ── 목록 store 필터 ──


def two_store_world(adb: Conn, w: World) -> list[uuid.UUID]:
    period_kw = {"valid_from": N - DAY, "valid_until": N + 3 * DAY}
    made: list[uuid.UUID] = []
    for i, (s, sp) in enumerate([(w.store_a, w.sp_a), (w.store_b, w.sp_b), (w.store_a, w.sp_a2)]):
        promo = promotion(adb, w, s, N - DAY, N + timedelta(days=1 + i))
        made.append(deal(adb, w, promo, 900 + i, store_id=s, sp=sp))
        made.append(
            regular(
                adb,
                w,
                s,
                sp,
                800 + i,
                N - timedelta(hours=1),
                price_type="MEMBER",
                conditions=Jsonb({"description": f"회원 {i}"}),
                **period_kw,
            )
        )
    return made


def test_store_filter_partitions_the_list(adb: Conn, aworld: World) -> None:
    w = aworld
    two_store_world(adb, w)
    listed = full_list(adb, w)
    parts = {s: store_list(adb, w, s)[0] for s in (w.store_a, w.store_b)}
    assert all(r["store_id"] == s for s, rows in parts.items() for r in rows)
    assert sorted(ids(parts[w.store_a]) + ids(parts[w.store_b]), key=str) == sorted(
        ids(listed), key=str
    )
    # 순서도 목록의 순서를 그대로 따른다
    for s, rows in parts.items():
        assert rows == [r for r in listed if r["store_id"] == s]


def test_store_filter_empty_cases(adb: Conn, aworld: World) -> None:
    w = aworld
    two_store_world(adb, w)
    other_region = insert(adb, "regions", {"code": f"t26-{uuid.uuid4().hex[:10]}", "name": "다른"})
    far = store(adb, other_region, "다른 지역 마트")
    assert store_list(adb, w, uuid.uuid4()) == ([], None)
    assert store_list(adb, w, far) == ([], None)
    adb.execute("update app.stores set active = false where id = %s", (w.store_b,))
    assert store_list(adb, w, w.store_b) == ([], None)


def test_store_filter_paging_and_cursor_binding(adb: Conn, aworld: World) -> None:
    w = aworld
    two_store_world(adb, w)
    expected = ids(store_list(adb, w, w.store_a)[0])
    assert len(expected) == 4
    for limit in (1, 3, 4, 5):
        seen: list[uuid.UUID] = []
        cursor: str | None = None
        for _ in range(10):
            rows, cursor = store_list(adb, w, w.store_a, limit=limit, cursor=cursor)
            seen.extend(ids(rows))
            if cursor is None:
                break
        assert seen == expected
    _, store_cursor = store_list(adb, w, w.store_a, limit=1)
    assert store_cursor is not None
    code = code_of(adb, w.region)
    _, plain_cursor = listing(adb, code, limit=1)
    assert plain_cursor is not None
    for bad in (
        lambda: store_list(adb, w, w.store_b, cursor=store_cursor),  # 다른 마트
        lambda: store_list(adb, w, w.store_a, cursor=plain_cursor),  # store 없는 커서
        lambda: listing(adb, code, cursor=store_cursor),  # 마트 커서를 store 없이
    ):
        with pytest.raises(AppError) as caught:
            bad()
        assert caught.value.status_code == 400


def test_plain_cursor_shape_is_unchanged(adb: Conn, aworld: World) -> None:
    """store 없이 쓰던 5.14 커서(종류 promotions, [종료, 가격 id])는 그대로 이어진다."""
    w = aworld
    two_store_world(adb, w)
    listed = full_list(adb, w)
    code = code_of(adb, w.region)
    first = listed[1]
    legacy = encode_cursor("promotions", [first["valid_until"], first["id"]])
    rows, _ = listing(adb, code, cursor=legacy)
    assert ids(rows) == ids(listed[2:])


# ── 규모 ──


def test_promotion_with_500_products_speed(mdb: Conn, mworld: World) -> None:
    """통계를 만들고 잰다. 소유자 연결인 이유와 한계는 `test_thousand_products_speed`와 같다."""
    w = mworld
    promo = promotion(mdb, w, w.store_a, N - DAY, N + DAY)
    products = [
        {**product_values(w.group, name=f"행사 속도 {i:03d}"), "id": uuid.uuid4()}
        for i in range(500)
    ]
    insert_many(mdb, "products", products)
    maps = [{"id": uuid.uuid4(), "store_id": w.store_a, "product_id": p["id"]} for p in products]
    insert_many(mdb, "store_products", maps)
    rows = [
        price_values(
            w,
            store_id=w.store_a,
            store_product_id=m["id"],
            price_type="PROMOTION",
            promotion_id=promo,
            sale_price=900 + i,
            quantity=Decimal(120),
            quantity_unit="g",
            observed_at=N - timedelta(hours=1),
        )
        for i, m in enumerate(maps)
    ]
    insert_many(mdb, "price_records", rows)
    code = code_of(mdb, w.region)
    mdb.execute("analyze app.products, app.store_products, app.price_records, app.promotions")
    started = time.perf_counter()
    _, first, cursor = detail(mdb, promo, code, limit=100)
    elapsed_ms = (time.perf_counter() - started) * 1000
    total = len(first)
    while cursor is not None:
        _, page, cursor = detail(mdb, promo, code, limit=100, cursor=cursor)
        total += len(page)
    assert total == 500
    started = time.perf_counter()
    store_rows, _ = store_list(mdb, w, w.store_a, limit=100)
    store_ms = (time.perf_counter() - started) * 1000
    assert len(store_rows) == 100
    check_speed(2000, promotion_detail=elapsed_ms, store_filter=store_ms)


# ── HTTP ──


def test_http_detail(api: Api) -> None:
    w = api.world()
    code = region_code(api, w)
    promo = api.promotion(w, description="관리자 메모 t26-secret", **period())
    p = api.ok_price(w, price_type="PROMOTION", promotion_id=promo["id"], sale_price="990")
    path = f"{PUBLIC}/{promo['id']}"
    r = api.client.get(path, params={"region": code})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert set(body) == {"as_of", "promotion", "items", "next_cursor"}
    assert set(body["promotion"]) == {"id", "title", "valid_from", "valid_until", "store"}
    assert body["promotion"]["store"]["id"] == w.store
    assert [i["price_id"] for i in body["items"]] == [p["id"]]
    listed = api.client.get(PUBLIC, params={"region": code}).json()["items"]
    assert body["items"] == listed
    for hidden in ("t26-secret", "전단지", "label", "created_by", "가격 담당", w.source):
        assert hidden not in r.text
    for url, params, status in [
        (path, {}, 422),
        (path, {"region": "a b"}, 422),
        (f"{PUBLIC}/bad", {"region": code}, 422),
        (f"{PUBLIC}/{uuid.uuid4()}", {"region": code}, 404),
        (path, {"region": "t26-none"}, 404),
        (path, {"region": code, "cursor": "x"}, 400),
    ]:
        got = api.client.get(url, params=params)
        assert got.status_code == status and got.headers["cache-control"] == "no-store", (
            url,
            params,
        )


def test_http_store_filter(api: Api) -> None:
    w = api.world()
    code = region_code(api, w)
    other = api.store(w.region)
    mine = member(api, w)
    plain = api.client.get(PUBLIC, params={"region": code}).json()
    filtered = api.client.get(PUBLIC, params={"region": code, "store": w.store})
    assert filtered.headers["cache-control"] == "no-store"
    assert filtered.json()["items"] == plain["items"]
    assert [i["price_id"] for i in plain["items"]] == [mine["id"]]
    assert api.client.get(PUBLIC, params={"region": code, "store": other}).json()["items"] == []
    bad = api.client.get(PUBLIC, params={"region": code, "store": "bad"})
    assert bad.status_code == 422 and bad.headers["cache-control"] == "no-store"
    assert (
        api.client.get(PUBLIC, params={"region": "t26-none", "store": w.store}).status_code == 404
    )


def test_http_detail_ends_with_period(api: Api) -> None:
    """종료된 행사 상세는 404(오류도 no-store). 시작 전도 같다."""
    w = api.world()
    code = region_code(api, w)
    past = api.promotion(w, **period(-3, -1))
    future = api.promotion(w, **period(1, 3))
    for promo in (past, future):
        r = api.client.get(f"{PUBLIC}/{promo['id']}", params={"region": code})
        assert r.status_code == 404 and r.headers["cache-control"] == "no-store"


def test_db_unavailable(client: TestClient) -> None:
    """DB에 닿지 못하면 503이고 이 오류도 캐시하지 않는다(행사 상세)."""
    r = client.get(f"{PUBLIC}/{uuid.uuid4()}", params={"region": "a"})
    assert r.status_code == 503 and r.headers["cache-control"] == "no-store"
    assert r.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
