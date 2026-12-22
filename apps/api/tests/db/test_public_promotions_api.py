"""T21 공개 행사 가격 GET /api/v1/promotions (contract 5.14절)."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.modules.promotion import service
from tests.db.conftest import Connect
from tests.db.test_price_api import (
    KST,
    Api,
    World,
    api,
    iso,
    now_kst,
    price_admin,
)

__all__ = ["api", "price_admin"]

PUBLIC = "/api/v1/promotions"
MULTI = {"buy_count": 1, "free_count": 1}


def period(start_days: float = -1, end_days: float = 1) -> dict[str, str]:
    now = now_kst()
    return {
        "valid_from": iso(now + timedelta(days=start_days)),
        "valid_until": iso(now + timedelta(days=end_days)),
    }


def region_code(api: Api, w: World) -> str:
    items = api.client.get("/api/v1/admin/regions?limit=100").json()["items"]
    return next(str(r["code"]) for r in items if r["id"] == w.region)


def listing(api: Api, w: World, **params: object) -> dict[str, Any]:
    r = api.client.get(PUBLIC, params={"region": region_code(api, w), **params})  # pyright: ignore[reportArgumentType]
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def ids(api: Api, w: World) -> list[str]:
    return [i["price_id"] for i in listing(api, w)["items"]]


def deal(api: Api, w: World, **extra: object) -> dict[str, Any]:
    promo = api.promotion(w, **period())
    return api.ok_price(w, price_type="PROMOTION", promotion_id=promo["id"], **extra)


def member(api: Api, w: World, **extra: object) -> dict[str, Any]:
    body: dict[str, object] = {
        "price_type": "MEMBER",
        "conditions": {"description": "회원"},
        **period(),
        **extra,
    }
    return api.ok_price(w, **body)


def test_shape_hides_private_fields(api: Api) -> None:
    w = api.world()
    p = deal(api, w, sale_price="990", conditions={"purchase_limit": 2})
    r = api.client.get(PUBLIC, params={"region": region_code(api, w)})
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    assert set(body) == {"items", "next_cursor", "as_of"}
    (item,) = body["items"]
    assert set(item) == {
        "price_id", "price_type", "sale_price", "unit_price", "buy_count", "free_count",
        "conditions", "valid_from", "valid_until", "display_until", "observed_at", "source_type",
        "promotion", "store", "product",
    }  # fmt: skip
    assert item["price_id"] == p["id"] and item["sale_price"] == "990"
    assert item["unit_price"] == {"value": "825.00", "base_quantity": "100", "base_unit": "g"}
    assert item["source_type"] == "FLYER" and item["store"]["id"] == w.store
    assert item["promotion"]["title"] == "주말 특가"
    assert item["conditions"] == {
        "description": None, "card_issuer": None, "bundle_quantity": None, "purchase_limit": 2,
    }  # fmt: skip
    assert set(item["product"]) == {
        "id", "name", "brand", "origin", "category_code", "quantity", "quantity_unit", "pack_count",
    }  # fmt: skip
    assert (item["product"]["quantity"], item["product"]["pack_count"]) == ("120", 1)


def test_conditional_terms_are_all_shown(api: Api) -> None:
    w = api.world()
    member(api, w)
    for issuer in ("가카드", "나카드"):
        api.ok_price(
            w, price_type="CARD", **period(),
            conditions={"description": "카드 결제", "card_issuer": issuer},
        )  # fmt: skip
    api.ok_price(
        w, price_type="BULK", sale_price="2000", **period(),
        conditions={"bundle_quantity": 2, "purchase_limit": 3},
    )  # fmt: skip
    api.ok_price(w, price_type="MULTIBUY", sale_price="1200", **MULTI, **period())
    api.ok_price(w, price_type="CLEARANCE", **period())
    items = listing(api, w)["items"]
    assert sorted(i["price_type"] for i in items) == [
        "BULK", "CARD", "CARD", "CLEARANCE", "MEMBER", "MULTIBUY",
    ]  # fmt: skip
    assert {i["conditions"]["card_issuer"] for i in items if i["price_type"] == "CARD"} == {
        "가카드",
        "나카드",
    }
    by = {i["price_type"]: i for i in items}
    assert by["BULK"]["conditions"]["bundle_quantity"] == 2
    assert by["BULK"]["conditions"]["purchase_limit"] == 3
    assert by["BULK"]["unit_price"]["value"] == "833.33"  # 2000 ÷ 240 g x 100 g
    assert (by["MULTIBUY"]["buy_count"], by["MULTIBUY"]["free_count"]) == (1, 1)
    assert by["MULTIBUY"]["unit_price"]["value"] == "500.00"  # 1200 ÷ 240 g x 100 g
    assert all(i["promotion"] is None for i in items)


def test_excludes_regular_unknown_period_and_out_of_period(api: Api) -> None:
    w = api.world()
    api.ok_price(w)  # 일반가
    api.ok_price(w, **period())  # 기간이 있는 일반가(듀얼 리뷰 S3-1)
    api.ok_price(w, price_type="PROMOTION", promotion_id=api.promotion(w)["id"])  # 기간 불명
    half = api.promotion(w, valid_until=period()["valid_until"])
    api.ok_price(w, price_type="PROMOTION", promotion_id=half["id"])  # 시작 불명
    member(api, w, valid_from=None, valid_until=None)
    member(api, w, valid_until=None, sale_price="1100")
    member(api, w, **period(-3, -1))  # 종료
    member(api, w, **period(1, 3))  # 시작 전
    assert ids(api, w) == []


def test_correction_and_revocation(api: Api) -> None:
    w = api.world()
    p = member(api, w, sale_price="1000")
    body = api.price_body(
        w, price_type="MEMBER", conditions={"description": "회원"}, sale_price="900", **period()
    )
    fixed = api.ok(api.correct(p["id"], body))
    assert ids(api, w) == [fixed["id"]]
    assert api.revoke(fixed["id"]).status_code == 200
    assert ids(api, w) == []


@pytest.mark.parametrize(
    "kind", ["stores", "store-products", "products", "product-groups", "categories"]
)
def test_inactive_parent_is_hidden(api: Api, kind: str) -> None:
    w = api.world()
    member(api, w)
    assert len(ids(api, w)) == 1
    target = {
        "stores": w.store,
        "store-products": w.sp,
        "products": w.product,
        "product-groups": w.group,
        "categories": w.category,
    }[kind]
    assert api.patch(kind, target, {"active": False}).status_code == 200
    assert ids(api, w) == []


def test_inactive_promotion_is_hidden(api: Api) -> None:
    w = api.world()
    p = deal(api, w)
    assert ids(api, w) == [p["id"]]
    assert api.patch("promotions", p["promotion_id"], {"active": False}).status_code == 200
    assert ids(api, w) == []


def test_region_errors_are_distinct_from_empty(api: Api) -> None:
    w = api.world()
    code = region_code(api, w)
    assert listing(api, w)["items"] == []
    assert api.client.get(PUBLIC, params={"region": "t21-none"}).status_code == 404
    assert api.client.get(PUBLIC).status_code == 422
    assert api.client.get(PUBLIC, params={"region": "A B"}).status_code == 422
    bad = api.client.get(PUBLIC, params={"region": code, "cursor": "x"})
    assert bad.status_code == 400
    assert api.patch("regions", w.region, {"active": False}).status_code == 200
    gone = api.client.get(PUBLIC, params={"region": code})
    assert gone.status_code == 404 and gone.headers["cache-control"] == "no-store"


def test_other_region_is_not_mixed(api: Api) -> None:
    a, b = api.world(), api.world()
    pa, pb = member(api, a), member(api, b)
    assert ids(api, a) == [pa["id"]] and ids(api, b) == [pb["id"]]


def test_repeated_observation_keeps_latest_day(api: Api) -> None:
    w = api.world()
    now = now_kst()
    promo = api.promotion(w, **period(-5, 1))

    def seen(days: int, price: str) -> str:
        observed = iso(now - timedelta(days=days))
        return str(
            api.ok_price(
                w, price_type="PROMOTION", promotion_id=promo["id"], sale_price=price,
                observed_at=observed,
            )["id"]
        )  # fmt: skip

    seen(3, "800")
    latest = seen(1, "900")
    assert ids(api, w) == [latest]


def test_ending_soon_order_and_paging(api: Api) -> None:
    w = api.world()
    made = [
        member(api, w, conditions={"description": f"회원 {d}"}, **period(-1, d))["id"]
        for d in (3, 1, 2)
    ]
    expected = [made[1], made[2], made[0]]
    assert ids(api, w) == expected
    first = listing(api, w, limit=2)
    second = listing(api, w, limit=2, cursor=first["next_cursor"])
    assert [i["price_id"] for i in first["items"] + second["items"]] == expected
    assert second["next_cursor"] is None


def test_unconvertible_spec_has_no_unit_price(api: Api) -> None:
    w = api.world()
    fresh = api.product(w.group, product_type="FRESH", quantity=None, quantity_unit=None)
    w2 = World(w.region, w.store, w.category, w.group, fresh, api.sp(w.store, fresh), w.source)
    member(api, w2, quantity="1", quantity_unit="net")
    member(api, w2, quantity="500", quantity_unit="g", sale_price="2000")
    items = {i["product"]["quantity_unit"]: i for i in listing(api, w)["items"]}
    assert items["net"]["unit_price"] is None
    assert items["g"]["unit_price"]["value"] == "400.00"


# ── 시각 경계: 기준 시각을 직접 넘긴다 ──


def rows_at(migration_connect: Connect, code: str, now: datetime) -> list[dict[str, Any]]:
    from psycopg.rows import dict_row

    with migration_connect() as conn:
        conn.row_factory = dict_row  # pyright: ignore[reportAttributeAccessIssue]
        rows, _ = service.list_public(conn, code, now, None, 100)  # pyright: ignore[reportArgumentType]
    return rows


def at(migration_connect: Connect, code: str, now: datetime) -> list[str]:
    return [str(r["id"]) for r in rows_at(migration_connect, code, now)]


def display_until(migration_connect: Connect, code: str, now: datetime) -> dict[str, datetime]:
    return {str(r["id"]): r["display_until"] for r in rows_at(migration_connect, code, now)}


def test_period_start_inclusive_end_exclusive(api: Api, migration_connect: Connect) -> None:
    w = api.world()
    start = datetime(2026, 12, 1, tzinfo=KST)
    end = datetime(2026, 12, 8, tzinfo=KST)
    promo = api.promotion(w, valid_from=iso(start), valid_until=iso(end))
    p = api.ok_price(
        w, price_type="PROMOTION", promotion_id=promo["id"], observed_at=iso(start)
    )["id"]  # fmt: skip
    code, tick = region_code(api, w), timedelta(microseconds=1)
    assert at(migration_connect, code, start - tick) == []
    assert at(migration_connect, code, start) == [p]
    assert at(migration_connect, code, end - tick) == [p]
    assert at(migration_connect, code, end) == []


def test_conditional_price_expires_168h_after_observation(
    api: Api, migration_connect: Connect
) -> None:
    w = api.world()
    seen = datetime(2026, 12, 1, 3, tzinfo=UTC)
    far = {"valid_from": iso(seen - timedelta(days=1)), "valid_until": iso(seen + timedelta(90))}
    m = member(api, w, observed_at=iso(seen), **far)["id"]
    promo = api.promotion(w, **far)
    p = api.ok_price(
        w, price_type="PROMOTION", promotion_id=promo["id"], observed_at=iso(seen)
    )["id"]  # fmt: skip
    code, edge = region_code(api, w), seen + timedelta(hours=168)
    assert set(at(migration_connect, code, edge)) == {m, p}
    # 화면이 숨길 시각도 같은 경계다(제외 경계라 168시간 정각은 아직 보인다)
    shown = display_until(migration_connect, code, edge)
    assert shown == {m: edge + timedelta(microseconds=1), p: seen + timedelta(90)}
    # 관측가는 168시간이 지나면 빠지고, 기간이 확정된 행사가는 남는다(D2)
    assert at(migration_connect, code, edge + timedelta(microseconds=1)) == [p]


def test_display_until_is_period_end_when_it_comes_first(
    api: Api, migration_connect: Connect
) -> None:
    w = api.world()
    seen = datetime(2026, 12, 1, 3, tzinfo=UTC)
    end = seen + timedelta(hours=167)
    start = seen - timedelta(days=1)
    m = member(
        api, w, observed_at=iso(seen), valid_from=iso(start), valid_until=iso(end)
    )["id"]  # fmt: skip
    assert display_until(migration_connect, region_code(api, w), seen) == {m: end}
