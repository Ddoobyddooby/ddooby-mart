"""T34 관심 상품 조회(계약 5.24). 값은 같은 기준 시각의 공개 검색(5.16)과 대조한다."""

import logging
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row, tuple_row
from psycopg.types.json import Jsonb

from app.core.errors import AppError
from app.modules.product import service
from app.modules.product.schemas import ProductLookup, ProductSearchItem
from tests.comparison.factories import N
from tests.db.helpers import Conn, World, insert, product_values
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
from tests.db.test_public_product_search_api import region_code

__all__ = ["api", "mixed", "price_admin"]

PATH = "/api/v1/products/lookup"
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


def lookup(conn: Conn, w: World, ids: list[UUID], now: datetime = N) -> dict[str, Any]:
    code = code_of(conn, w.region)
    counting = CountingConn(conn)
    conn.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
    try:
        body = service.lookup_public(counting, code, ids, now)  # pyright: ignore[reportArgumentType]
    finally:
        conn.row_factory = tuple_row  # pyright: ignore[reportAttributeAccessIssue]
    # 지역 1 + 상품 1 + 일반가 기록 1 + 행사 가격 1. 상품·기록 수와 무관하다
    assert counting.calls == 4
    assert [i["product_id"] for i in body["items"]] == ids
    ProductLookup.model_validate(body)
    return body


def one(conn: Conn, w: World, now: datetime = N) -> dict[str, Any]:
    """기준 상품 하나의 `product`."""
    [item] = lookup(conn, w, [w.product], now)["items"]
    assert item["status"] == "OK"
    product: dict[str, Any] = item["product"]
    return product


# ── 5.16과 같은 값 ──


def test_matches_search_at_the_same_time(adb: Conn, mixed: dict[str, Any]) -> None:
    w: World = mixed["w"]
    seen_deal = seen_regular = 0
    for now in (N, N + TICK, N + DAY - TICK, N + DAY, N + HOUR * 100, N + WEEK * 2):
        found = search(adb, w, now)
        ids = list(reversed([i["id"] for i in found["items"]]))
        assert len(ids) == 7
        body = lookup(adb, w, ids, now)
        items = by_id(found)
        for item in body["items"]:
            # 응답 모델로 견준다: 화면이 받는 모든 필드가 같다
            expected = ProductSearchItem.model_validate(items[item["product_id"]])
            assert ProductSearchItem.model_validate(item["product"]) == expected, now
            seen_deal += expected.on_deal
            seen_regular += expected.regular is not None
        assert (body["as_of"], body["refresh_at"]) == (now, found["refresh_at"])
    assert seen_deal and seen_regular


def test_conditional_prices_are_not_mixed(adb: Conn, aworld: World) -> None:
    """회원가·카드가·행사가는 더 싸도 일반가에 섞이지 않는다(BR-007). 행사 표시만 켠다."""
    w = aworld
    regular(adb, w, w.store_a, w.sp_a, 1000, N - HOUR)
    assert one(adb, w)["on_deal"] is False
    during = {"valid_from": N - DAY, "valid_until": N + DAY}
    regular(
        adb, w, w.store_a, w.sp_a, 300, N - HOUR,
        price_type="MEMBER", conditions=Jsonb({"description": "회원"}), **during,
    )  # fmt: skip
    regular(
        adb, w, w.store_a, w.sp_a, 200, N - HOUR,
        price_type="CARD", conditions=Jsonb({"description": "결제", "card_issuer": "가카드"}),
        **during,
    )  # fmt: skip
    deal = promotion(adb, w, w.store_a, N - DAY, N + DAY)
    regular(
        adb, w, w.store_a, w.sp_a, 100, N - HOUR, price_type="PROMOTION", promotion_id=deal
    )  # fmt: skip
    got = one(adb, w)
    assert (got["regular"]["sale_price"], got["regular"]["store_count"]) == (1000, 1)
    assert got["on_deal"] is True


def test_other_region_prices_are_not_used(adb: Conn, aworld: World) -> None:
    w = aworld
    other = insert(adb, "regions", {"code": f"t34-{uuid4().hex[:10]}", "name": "다른 지역"})
    far = store(adb, other, "먼 마트")
    regular(adb, w, far, mapping(adb, far, w.product), 100, N - HOUR)
    assert one(adb, w)["regular"] is None


# ── 7일 경계와 refresh_at ──


def test_regular_168h_boundary(adb: Conn, aworld: World) -> None:
    w = aworld
    regular(adb, w, w.store_a, w.sp_a, 900, N - WEEK)
    body = lookup(adb, w, [w.product])
    assert body["items"][0]["product"]["regular"]["sale_price"] == 900
    assert body["refresh_at"] == N + TICK
    after = lookup(adb, w, [w.product], N + TICK)
    # 가격이 없어도 상품은 있다
    assert after["items"][0]["status"] == "OK"
    assert after["items"][0]["product"]["regular"] is None
    assert after["refresh_at"] is None


def test_deal_period_and_refresh_at(adb: Conn, aworld: World) -> None:
    w = aworld
    end = N + HOUR * 5
    deal = promotion(adb, w, w.store_a, N, end)
    regular(adb, w, w.store_a, w.sp_a, 900, N - HOUR, price_type="PROMOTION", promotion_id=deal)
    # 시작 전 행사의 시각은 알리지 않는다(5.16)
    before = lookup(adb, w, [w.product], N - TICK)
    assert before["items"][0]["product"]["on_deal"] is False and before["refresh_at"] is None
    during = lookup(adb, w, [w.product], N)
    assert during["items"][0]["product"]["on_deal"] is True and during["refresh_at"] == end
    assert one(adb, w, end)["on_deal"] is False


def test_refresh_at_covers_only_requested_products(adb: Conn, aworld: World) -> None:
    w = aworld
    regular(adb, w, w.store_a, w.sp_a, 900, N - HOUR)
    regular(adb, w, w.store_a, w.sp_a2, 900, N - WEEK + HOUR)  # 1시간 뒤 빠진다
    late, early = N - HOUR + WEEK + TICK, N + HOUR + TICK
    assert lookup(adb, w, [w.product])["refresh_at"] == late
    assert lookup(adb, w, [w.product2])["refresh_at"] == early
    assert lookup(adb, w, [w.product, w.product2])["refresh_at"] == early
    # 행사도 요청한 상품의 것만 본다
    deal = promotion(adb, w, w.store_a, N - DAY, N + HOUR / 2)
    regular(adb, w, w.store_a, w.sp_a2, 800, N - HOUR, price_type="PROMOTION", promotion_id=deal)
    assert lookup(adb, w, [w.product])["refresh_at"] == late
    assert lookup(adb, w, [w.product2])["refresh_at"] == N + HOUR / 2


# ── 상태·순서·쿼리 수 ──


def test_order_and_unavailable(adb: Conn, aworld: World) -> None:
    w = aworld
    regular(adb, w, w.store_a, w.sp_a, 900, N - HOUR)
    missing = uuid4()
    for ids in ([w.product2, missing, w.product], [w.product, w.product2, missing]):
        items = {i["product_id"]: i for i in lookup(adb, w, ids)["items"]}
        assert (items[missing]["status"], items[missing]["product"]) == ("UNAVAILABLE", None)
        assert items[w.product]["product"]["regular"]["sale_price"] == 900
        assert (items[w.product2]["status"], items[w.product2]["product"]["regular"]) == (
            "OK",
            None,
        )
    assert lookup(adb, w, [missing])["refresh_at"] is None


@pytest.mark.parametrize("table", ["products", "product_groups", "categories"])
def test_inactive_looks_like_missing(adb: Conn, aworld: World, table: str) -> None:
    w = aworld
    regular(adb, w, w.store_a, w.sp_a, 900, N - HOUR)
    assert one(adb, w)["regular"] is not None
    target = {"products": w.product, "product_groups": w.group, "categories": w.category}[table]
    adb.execute(f"update app.{table} set active = false where id = %s", (target,))  # pyright: ignore[reportArgumentType, reportCallIssue]
    body = lookup(adb, w, [w.product])
    assert body["items"] == [
        {"product_id": w.product, "status": "UNAVAILABLE", "product": None}
    ]  # fmt: skip
    # 보이지 않는 상품의 가격 시각으로 비활성임이 드러나지 않는다
    assert body["refresh_at"] is None


def test_query_count_with_many_products(adb: Conn, aworld: World) -> None:
    w = aworld
    ids: list[UUID] = []
    for i in range(50):
        product = insert(adb, "products", product_values(w.group, name=f"많은 상품 {i}"))
        for s in (w.store_a, w.store_b):
            sp = mapping(adb, s, product)
            for day in range(2):
                regular(adb, w, s, sp, 1000 + i, N - HOUR - DAY * day)
        ids.append(product)
    items = lookup(adb, w, ids)["items"]  # lookup이 쿼리 4번을 확인한다
    assert [i["product"]["regular"]["sale_price"] for i in items] == list(range(1000, 1050))


def test_region_must_be_active(adb: Conn, aworld: World) -> None:
    w = aworld
    adb.execute("update app.regions set active = false where id = %s", (w.region,))
    with pytest.raises(AppError) as error:
        lookup(adb, w, [w.product])
    assert error.value.status_code == 404


# ── HTTP ──


def test_http(api: Api) -> None:
    w = api.world()
    region = region_code(api, w)
    api.ok_price(w, sale_price="1200")
    missing = str(uuid4())
    base = {"region": region, "product_ids": [missing, w.product]}
    response = api.client.post(PATH, json=base)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    body = response.json()
    assert set(body) == {"as_of", "refresh_at", "items"} and body["refresh_at"] is not None
    assert body["items"][0] == {"product_id": missing, "status": "UNAVAILABLE", "product": None}
    found = api.client.get("/api/v1/products", params={"region": region, "group": w.group}).json()
    assert body["items"][1] == {
        "product_id": w.product,
        "status": "OK",
        "product": next(i for i in found["items"] if i["id"] == w.product),
    }
    assert body["items"][1]["product"]["regular"]["sale_price"] == "1200"
    for hidden in ("전단지", "label", "created_by", "가격 담당", w.sp, w.source):
        assert hidden not in response.text
    for change, status in [({"region": "unknown"}, 404), ({"region": "a b"}, 422)]:
        got = api.client.post(PATH, json={**base, **change})
        assert got.status_code == status and got.headers["cache-control"] == "no-store"
    assert api.patch("regions", w.region, {"active": False}).status_code == 200
    gone = api.client.post(PATH, json=base)
    assert gone.status_code == 404 and gone.json()["error"]["code"] == "NOT_FOUND"


def test_path_does_not_clash_with_product_detail(api: Api) -> None:
    w = api.world()
    # 상세 경로는 그대로다. 캐시 헤더도 바뀌지 않는다
    detail = api.client.get(f"/api/v1/products/{w.product}")
    assert detail.status_code == 200 and "cache-control" not in detail.headers
    assert api.client.post(f"/api/v1/products/{w.product}").status_code == 405
    # GET은 상품 id 자리로 읽혀 형식 오류다. 이 경로의 오류도 저장하지 않는다
    for method, status in [("get", 422), ("put", 405), ("delete", 405)]:
        got = getattr(api.client, method)(PATH)
        assert got.status_code == status and got.headers["cache-control"] == "no-store"


PID = "11111111-1111-4111-8111-11111111111a"


def many(count: int) -> list[str]:
    return [str(uuid4()) for _ in range(count)]


@pytest.mark.parametrize(
    ("change", "loc", "kind"),
    [
        ({"product_ids": []}, ["product_ids"], "too_short"),
        ({"product_ids": many(51)}, ["product_ids"], "too_long"),
        ({"product_ids": [PID, PID]}, ["product_ids"], "duplicate_product"),
        ({"product_ids": [PID, PID.upper()]}, ["product_ids"], "duplicate_product"),
        ({"product_ids": [PID + "x"]}, ["product_ids", 0], "uuid_parsing"),
        ({"product_ids": None}, ["product_ids"], "list_type"),
        ({"limit": 1}, ["limit"], "extra_forbidden"),
        ({"region": None}, ["region"], "string_type"),
    ],
)
def test_format_errors(
    api: Api, change: dict[str, object], loc: list[str | int], kind: str
) -> None:
    response = api.client.post(PATH, json={"region": "test", "product_ids": [PID], **change})
    assert response.status_code == 422 and response.headers["cache-control"] == "no-store"
    [detail] = response.json()["error"]["details"]
    assert (detail["loc"], detail["type"]) == (["body", *loc], kind)
    assert PID not in response.text


def test_fifty_products_are_accepted(api: Api) -> None:
    w = api.world()
    ids = [*many(49), w.product]
    response = api.client.post(PATH, json={"region": region_code(api, w), "product_ids": ids})
    assert response.status_code == 200
    assert [i["product_id"] for i in response.json()["items"]] == ids


def test_products_are_not_logged(
    api: Api, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = api.world()
    region = region_code(api, w)
    caplog.set_level(logging.DEBUG)
    for ids in ([w.product], [w.product] * 2, [w.product + "x"]):
        api.client.post(PATH, json={"region": region, "product_ids": ids})
    assert w.product not in caplog.text
    # 예상하지 못한 오류에도 남지 않는다

    def broken(*_: object) -> None:
        raise RuntimeError("계산 실패")

    monkeypatch.setattr(service, "lookup_public", broken)
    failed = api.client.post(PATH, json={"region": region, "product_ids": [w.product]})
    assert failed.status_code == 500 and failed.headers["cache-control"] == "no-store"
    assert w.product not in caplog.text and w.product not in failed.text


def test_db_unavailable(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    response = client.post(PATH, json={"region": "test", "product_ids": [PID]})
    assert response.status_code == 503 and response.headers["cache-control"] == "no-store"
    assert PID not in response.text and PID not in caplog.text
