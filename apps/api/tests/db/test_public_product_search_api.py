"""T22 공개 상품 검색 GET /api/v1/products (contract 5.16절). 실제 API 실행 역할로 요청한다.

카탈로그는 지역과 무관하게 공유되므로 테스트마다 자기 상품군(group)이나 카테고리로 범위를 좁힌다.
"""

import secrets
import unicodedata
import uuid
from typing import Any

import pytest

from app.core.barcode import check_digit_valid
from tests.db.test_price_api import Api, World, api, price_admin

__all__ = ["api", "price_admin"]

PUBLIC = "/api/v1/products"


def full(text: str) -> str:
    """전각 문자열(ASCII → U+FF01~FF5E). 소스에 전각 글자를 직접 쓰지 않는다(ruff RUF001)."""
    return "".join(chr(ord(c) + 0xFEE0) for c in text)


def region_code(api: Api, w: World) -> str:
    items = api.client.get("/api/v1/admin/regions?limit=100").json()["items"]
    return next(str(r["code"]) for r in items if r["id"] == w.region)


def category_code(api: Api, w: World) -> str:
    items = api.client.get("/api/v1/admin/categories?limit=100").json()["items"]
    return next(str(c["code"]) for c in items if c["id"] == w.category)


def get(api: Api, w: World, **params: object) -> Any:
    query: dict[str, object] = {"region": region_code(api, w), "group": w.group, **params}
    return api.client.get(PUBLIC, params={k: v for k, v in query.items() if v is not None})  # pyright: ignore[reportArgumentType]


def listing(api: Api, w: World, **params: object) -> dict[str, Any]:
    r = get(api, w, **params)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def names(api: Api, w: World, **params: object) -> list[str]:
    return [i["name"] for i in listing(api, w, **params)["items"]]


def world(api: Api) -> World:
    """기준 상품·상품군 이름을 고정한다(무작위 태그 글자가 검색어와 우연히 겹치지 않게).

    상품군 이름도 글자 검색 대상이라 태그(16진수)가 `abc`·`3` 같은 낱말에 걸릴 수 있다.
    """
    w = api.world()
    assert api.patch("products", w.product, {"name": "기준 품목"}).status_code == 200
    assert api.patch("product-groups", w.group, {"name": "기준 묶음"}).status_code == 200
    return w


def product(api: Api, w: World, name: str, **extra: object) -> str:
    return api.product(w.group, name=name, **extra)


def gtin(body: str) -> str:
    """체크 숫자를 붙인 바코드(길이 = len(body) + 1)."""
    padded = body.zfill(13)
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(padded))
    code = body + str((10 - total % 10) % 10)
    assert check_digit_valid(code.zfill(14))
    return code


def digits(n: int) -> str:
    return "".join(str(secrets.randbelow(10)) for _ in range(n))


# ── 모양·오류 ──


def test_shape_hides_admin_fields(api: Api) -> None:
    w = world(api)
    api.ok_price(w, sale_price="1200")
    api.post(f"products/{w.product}/aliases", {"alias": "관리자 메모 같은 별칭"})
    r = get(api, w)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert set(body) == {
        "items", "next_cursor", "as_of", "refresh_at", "query_kind", "barcode_issue",
    }  # fmt: skip
    assert (body["query_kind"], body["barcode_issue"], body["next_cursor"]) == ("text", None, None)
    (item,) = body["items"]
    assert set(item) == {
        "id", "name", "brand", "origin", "group_id", "group_name", "category_code", "quantity",
        "quantity_unit", "pack_count", "regular", "on_deal",
    }  # fmt: skip
    assert item["id"] == w.product and item["group_id"] == w.group
    assert (item["quantity"], item["quantity_unit"], item["pack_count"]) == ("120", "g", 1)
    assert item["regular"] == {
        "sale_price": "1200",
        "unit_price": {"value": "1000.00", "base_quantity": "100", "base_unit": "g"},
        "quantity": "120",
        "quantity_unit": "g",
        "pack_count": 1,
        "store_count": 1,
        "observed_at": item["regular"]["observed_at"],
        "source_type": "FLYER",
    }
    assert item["on_deal"] is False and body["refresh_at"] is not None
    text = r.text
    for hidden in ("전단지", "label", "created_by", "가격 담당", w.sp, w.source, "관리자 메모"):
        assert hidden not in text


def test_product_detail_cache_header_unchanged(api: Api) -> None:
    w = world(api)
    detail = api.client.get(f"{PUBLIC}/{w.product}")
    assert detail.status_code == 200 and "cache-control" not in detail.headers


def test_region_errors(api: Api) -> None:
    w = world(api)
    code = region_code(api, w)
    assert listing(api, w)["items"] != []
    assert api.client.get(PUBLIC, params={"region": "t22-none"}).status_code == 404
    assert api.client.get(PUBLIC).status_code == 422
    assert api.client.get(PUBLIC, params={"region": "A B"}).status_code == 422
    assert api.client.get(PUBLIC, params={"region": code, "group": "x"}).status_code == 422
    assert api.client.get(PUBLIC, params={"region": code, "category": "A B"}).status_code == 422
    assert api.patch("regions", w.region, {"active": False}).status_code == 200
    gone = api.client.get(PUBLIC, params={"region": code})
    assert gone.status_code == 404 and gone.headers["cache-control"] == "no-store"
    assert gone.json()["error"]["code"] == "NOT_FOUND"


def test_products_without_price_are_listed(api: Api) -> None:
    w = world(api)
    item = listing(api, w)["items"][0]
    assert item["regular"] is None and item["on_deal"] is False
    assert listing(api, w)["refresh_at"] is None


def test_unknown_category_or_group_is_empty(api: Api) -> None:
    w = world(api)
    assert listing(api, w, group=str(uuid.uuid4()))["items"] == []
    assert listing(api, w, group=None, category="t22-none-category")["items"] == []
    found = listing(api, w, group=None, category=category_code(api, w))["items"]
    assert [i["id"] for i in found] == [w.product]
    other = api.group()
    assert listing(api, w, group=other, category=category_code(api, w))["items"] == []


@pytest.mark.parametrize("kind", ["products", "product-groups", "categories"])
def test_inactive_catalog_is_hidden(api: Api, kind: str) -> None:
    w = world(api)
    assert len(listing(api, w)["items"]) == 1
    target = {"products": w.product, "product-groups": w.group, "categories": w.category}[kind]
    assert api.patch(kind, target, {"active": False}).status_code == 200
    assert listing(api, w)["items"] == []
    assert listing(api, w, group=None, category=category_code(api, w))["items"] == []


# ── 글자 검색 ──


def test_text_normalization(api: Api) -> None:
    w = world(api)
    product(api, w, "서울 우유 ABC", brand="밀크랩")
    for q in (
        "서울우유",
        "  서울   우유 ",
        "abc",
        full("ABC"),
        "서울우유abc",
        unicodedata.normalize("NFD", "서울 우유"),
        "밀크",
    ):
        assert names(api, w, q=q) == ["서울 우유 ABC"], q
    assert names(api, w, q="우유 abc") == ["서울 우유 ABC"]  # 낱말 모두
    assert names(api, w, q="우유 두부") == []  # 한 낱말이라도 없으면 제외
    # 상품군 이름도 찾는다
    group_name = api.client.get(f"{PUBLIC}/{w.product}").json()["group_name"]
    assert w.product in [i["id"] for i in listing(api, w, q=group_name)["items"]]


def test_alias_match_is_one_item(api: Api) -> None:
    w = world(api)
    pid = product(api, w, "콜라 제로")
    for alias in ("제로 콜라", "코카 제로", "콜라제로캔"):
        assert api.post(f"products/{pid}/aliases", {"alias": alias}).status_code == 201
    assert [i["id"] for i in listing(api, w, q="제로")["items"]] == [pid]
    assert [i["id"] for i in listing(api, w, q="코카")["items"]] == [pid]
    assert [i["id"] for i in listing(api, w, q="콜라 제로")["items"]] == [pid]


def test_spec_terms_are_converted(api: Api) -> None:
    w = world(api)
    liter = product(api, w, "생수 큰 병", quantity="1", quantity_unit="kg")
    small = product(api, w, "생수 작은 병", quantity="500", quantity_unit="g", pack_count=6)
    big = product(api, w, "생수 대용량", quantity="1.5", quantity_unit="kg")
    cases: list[tuple[str, set[str]]] = [
        ("1kg", {liter}),
        ("1000g", {liter}),
        (full("1KG"), {liter}),
        ("1.5kg", {big}),
        ("1500G", {big}),
        ("500g", {small}),
        ("6개", {small}),  # 입수
        ("생수 1000g", {liter}),
        ("3kg", set()),  # 총량(500 g x 6)은 규격이 아니다
        ("2000g", set()),
    ]
    for q, expected in cases:
        assert {i["id"] for i in listing(api, w, q=q)["items"]} == expected, q


def test_spec_terms_for_volume_and_count(api: Api) -> None:
    w = world(api)
    category = api.category("mL")
    group = api.group(category)
    milk = api.product(group, name="우유 큰 팩", quantity="1", quantity_unit="L")
    egg_category = api.category("ea")
    egg_group = api.group(egg_category)
    eggs = api.product(egg_group, name="계란 한 판", quantity="30", quantity_unit="ea")
    for q, g, expected in (
        ("1L", group, milk),
        ("1000ml", group, milk),
        ("1000mL", group, milk),
        ("㎖1000", group, None),  # 순서가 다르면 규격이 아니다
        ("1000㎖", group, milk),
        ("30개", egg_group, eggs),
        ("30ea", egg_group, eggs),
    ):
        found = [i["id"] for i in listing(api, w, group=g, q=q)["items"]]
        assert found == ([expected] if expected else []), q


@pytest.mark.parametrize("special", ["%", "_", "\\"])
def test_wildcards_are_literal(api: Api, special: str) -> None:
    w = world(api)
    hit = product(api, w, f"특수{special}문자")
    product(api, w, "특수X문자")
    assert [i["id"] for i in listing(api, w, q=special)["items"]] == [hit]
    assert [i["id"] for i in listing(api, w, q=f"수{special}문")["items"]] == [hit]


def test_query_length(api: Api) -> None:
    w = world(api)
    long = "가" * 100
    assert listing(api, w, q="가")["query_kind"] == "text"
    assert get(api, w, q=long).status_code == 200
    assert get(api, w, q=f"  {long}  ").status_code == 200  # 앞뒤 공백은 빼고 센다
    too_long = get(api, w, q=long + "가")
    assert too_long.status_code == 422 and too_long.headers["cache-control"] == "no-store"
    assert too_long.json()["error"]["details"][0]["loc"] == ["query", "q"]


@pytest.mark.parametrize("q", ["", "   ", "\u3000"])
def test_empty_query_is_no_condition(api: Api, q: str) -> None:
    w = world(api)
    product(api, w, "다른 상품")
    assert len(listing(api, w, q=q)["items"]) == 2
    assert listing(api, w, q=q)["query_kind"] == "text"


# ── 바코드 ──


def test_barcode_lengths_and_hyphen(api: Api) -> None:
    w = world(api)
    codes = {
        "ean13": gtin("880" + digits(9)),
        "upc12": gtin("0360" + digits(7)),
        "gtin14": gtin("1880" + digits(9)),
        "ean8": gtin("9" + digits(6)),
    }
    made: dict[str, str] = {}
    for kind, code in codes.items():
        pid = product(api, w, f"바코드 {kind}")
        assert api.post(f"products/{pid}/barcodes", {"code": code}).status_code == 201, code
        made[kind] = pid
    for kind, code in codes.items():
        body = listing(api, w, q=code)
        assert (body["query_kind"], body["barcode_issue"]) == ("barcode", None)
        assert [i["id"] for i in body["items"]] == [made[kind]], kind
    ean = codes["ean13"]
    hyphen = f"{ean[:3]}-{ean[3:7]}-{ean[7:]}"
    assert [i["id"] for i in listing(api, w, q=hyphen)["items"]] == [made["ean13"]]
    spaced = f" {ean[:6]} {ean[6:]} "
    assert [i["id"] for i in listing(api, w, q=spaced)["items"]] == [made["ean13"]]
    # 12자리 UPC를 13자리(앞 0)로 입력해도 같은 GTIN이다
    assert [i["id"] for i in listing(api, w, q="0" + codes["upc12"])["items"]] == [made["upc12"]]


def test_barcode_issues(api: Api) -> None:
    w = world(api)
    good = gtin("880" + digits(9))
    wrong = good[:-1] + str((int(good[-1]) + 1) % 10)
    body = listing(api, w, q=wrong)
    assert (body["query_kind"], body["barcode_issue"], body["items"]) == ("barcode", "invalid", [])
    assert body["refresh_at"] is None and body["next_cursor"] is None
    in_store = gtin("2" + digits(11))
    assert listing(api, w, q=in_store)["barcode_issue"] == "restricted"
    coupon = gtin("99" + digits(10))
    assert listing(api, w, q=coupon)["barcode_issue"] == "restricted"
    unknown = listing(api, w, q=good)
    assert (unknown["query_kind"], unknown["barcode_issue"], unknown["items"]) == (
        "barcode",
        None,
        [],
    )
    # 8·12·13·14자리가 아닌 숫자는 글자 검색이다
    assert listing(api, w, q="1234567")["query_kind"] == "text"
    assert listing(api, w, q="123456789")["query_kind"] == "text"


def test_barcode_of_inactive_or_other_group(api: Api) -> None:
    w = world(api)
    code = gtin("880" + digits(9))
    assert api.post(f"products/{w.product}/barcodes", {"code": code}).status_code == 201
    assert len(listing(api, w, q=code)["items"]) == 1
    assert listing(api, w, q=code, group=api.group())["items"] == []
    assert api.patch("products", w.product, {"active": False}).status_code == 200
    assert listing(api, w, q=code)["items"] == []


# ── 정렬·쪽 ──


def test_order_priced_then_match_then_name(api: Api) -> None:
    w = world(api)  # w.product: "상품 t08-…"(가격 없음)
    api.patch("products", w.product, {"name": "우유 없음 상품"})
    exact = product(api, w, "우유", quantity="200", quantity_unit="g")
    prefix_priced = product(api, w, "우유 큰 것", quantity="300", quantity_unit="g")
    other = product(api, w, "딸기 우유", quantity="400", quantity_unit="g")
    deal = product(api, w, "초코 우유", quantity="500", quantity_unit="g")
    for pid in (prefix_priced, deal):
        sp = api.sp(w.store, pid)
        target = World(w.region, w.store, w.category, w.group, pid, sp, w.source)
        if pid == deal:
            promo = api.promotion(
                target,
                valid_from="2026-01-01T00:00:00+09:00",
                valid_until="2099-01-01T00:00:00+09:00",
            )
            api.ok_price(target, price_type="PROMOTION", promotion_id=promo["id"])
        else:
            api.ok_price(target)
    found = listing(api, w, q="우유")["items"]
    # 가격 있음(일반가 또는 행사 중): 앞부분 일치 → 그 밖. 가격 없음: 전체 일치 → 앞부분 → 그 밖
    assert [i["id"] for i in found] == [prefix_priced, deal, exact, w.product, other]
    assert [i["on_deal"] for i in found][:2] == [False, True]


def test_same_name_orders_by_id_and_pages_have_no_gaps(api: Api) -> None:
    w = world(api)
    made = [w.product]
    for i in range(5):
        made.append(product(api, w, "같은 이름", quantity=str(200 + i), quantity_unit="g"))
    full = listing(api, w)["items"]
    same = [i["id"] for i in full if i["name"] == "같은 이름"]
    assert same == sorted(same, key=uuid.UUID)
    seen: list[str] = []
    cursor = None
    for _ in range(10):
        body = listing(api, w, limit=2, cursor=cursor)
        seen += [i["id"] for i in body["items"]]
        cursor = body["next_cursor"]
        if cursor is None:
            break
    assert seen == [i["id"] for i in full] and sorted(seen) == sorted(made)


def test_cursor_from_other_conditions_is_rejected(api: Api) -> None:
    w = world(api)
    product(api, w, "상품 둘")
    first = listing(api, w, limit=1)
    cursor = first["next_cursor"]
    assert cursor is not None
    assert get(api, w, limit=1, cursor=cursor).status_code == 200
    other = world(api)
    for params in (
        {"q": "상품"},
        {"group": api.group()},
        {"group": None},
        {"region": region_code(api, other)},
    ):
        r = get(api, w, limit=1, cursor=cursor, **params)
        assert r.status_code == 400, params
        assert (
            r.json()["error"]["code"] == "BAD_REQUEST" and r.headers["cache-control"] == "no-store"
        )
    assert get(api, w, cursor="x").status_code == 400


def test_spaced_and_grouped_spec_terms(api: Api) -> None:
    """리뷰 S3-2: `2.3 L`·`1,000ml`·`우유 1 L`도 규격으로 찾는다. 글자 검색 결과는 줄지 않는다."""
    w = world(api)
    category = api.category("mL")
    group = api.group(category)
    # 상품군 이름의 무작위 태그 숫자가 "3" 같은 낱말에 걸리지 않게 고정한다
    assert api.patch("product-groups", group, {"name": "음료 묶음"}).status_code == 200
    big = api.product(group, name="우유 대용량", quantity="2.3", quantity_unit="L")
    liter = api.product(group, name="우유 보통", quantity="1", quantity_unit="L")
    # 규격은 다르지만 이름에 "2.3"과 "L"이 따로 있는 상품: 띄어 쓴 검색은 전처럼 글자로 찾는다
    named = api.product(group, name="L사이즈 2.3 세트", quantity="500", quantity_unit="mL")

    def found(q: str) -> set[str]:
        return {i["id"] for i in listing(api, w, group=group, q=q)["items"]}

    assert found("우유 2.3 L") == {big}
    assert found("2.3 L") == {big, named}
    assert found("2.3L") == {big}
    assert found("1,000ml") == {liter}
    assert found("1,000 ml") == {liter}
    assert found("우유 1 L") == {liter}
    assert found("3 우유") == set()  # 단위가 아닌 낱말 앞 숫자는 그대로(글자 "3" 없음)
    assert found("우유 3") == set()
