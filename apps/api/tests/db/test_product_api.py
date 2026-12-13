"""상품군·상품·바코드·별칭·마트별 상품 API를 실제 DB(API 실행 역할 로그인)로 확인 (T07).

- 오매칭 방지(중복·불변·단위·바코드 범위)를 중심으로 본다
- 관리자 인증은 의존성 재정의로 통과시킨다
  (인증 자체는 tests/test_admin_me.py가 모든 관리자 경로를 검사)
- API가 커밋하므로 각 테스트는 고유 코드(`t07-<hex>`)의 카테고리·지역 아래에 만들고
  끝에 자기 행을 지운다
- 보이지 않는 문자는 소스에 직접 쓰지 않고 chr()로 만든다
"""

import secrets
import threading
import uuid
from collections.abc import Iterator, Mapping
from contextlib import ExitStack
from dataclasses import dataclass, field
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from app.core.barcode import is_restricted
from app.core.cursor import CURSOR_MAX, encode_cursor
from tests.db.conftest import ApiLogin, Connect
from tests.db.helpers import INTEGRITY, Conn, violates
from tests.db.test_catalog_api import make_client

ADMIN = "/api/v1/admin"
PUBLIC = "/api/v1"
TAB, NEWLINE, NBSP, IDEO_SPACE = chr(9), chr(10), chr(0xA0), chr(0x3000)
FOUR_BYTE = chr(0x1D4D0)  # UTF-8 4바이트


def jamo(text: str, sep: str = "") -> str:
    """완성형 한글을 분해형(NFD) 자모로 바꾸고 자모 사이에 sep를 넣는다."""
    import unicodedata

    return sep.join(unicodedata.normalize("NFD", text))


# 리뷰 2차 codex S1-2 재현값: "신라면"의 첫 음절만 분해하고 초성·중성 사이에 공백 1자
SPACED_JAMO_SHIN = jamo("신")[0] + " " + jamo("신")[1:] + "라면"


def fullwidth(text: str) -> str:
    return "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c for c in text)


def with_check_digit(body: str) -> str:
    """13자리 이하 숫자에 GTIN 체크 숫자를 붙인다(왼쪽 0 채움 기준)."""
    padded = body.zfill(13)
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(padded))
    return body + str((10 - total % 10) % 10)


@dataclass
class Api:
    client: TestClient
    tag: str = field(default_factory=lambda: secrets.token_hex(4))
    categories: list[str] = field(default_factory=list[str])
    regions: list[str] = field(default_factory=list[str])
    seq: int = 0

    def code(self, suffix: str = "") -> str:
        self.seq += 1
        return f"t07-{self.tag}-{self.seq}{suffix}"

    def category(self, base_unit: str = "g", base_quantity: str = "100") -> dict[str, Any]:
        r = self.client.post(
            f"{ADMIN}/categories",
            json={
                "code": self.code(),
                "name": "카테고리",
                "base_quantity": base_quantity,
                "base_unit": base_unit,
            },
        )
        assert r.status_code == 201, r.text
        body: dict[str, Any] = r.json()
        self.categories.append(body["id"])
        return body

    def group(self, category_id: str | None = None, name: str = "라면") -> dict[str, Any]:
        r = self.client.post(
            f"{ADMIN}/product-groups",
            json={"category_id": category_id or self.category()["id"], "name": name},
        )
        assert r.status_code == 201, r.text
        return r.json()

    def product(self, group_id: str, **overrides: object) -> Response:
        payload: dict[str, object] = {
            "group_id": group_id,
            "product_type": "STANDARD",
            "name": "신라면",
            "quantity": "120",
            "quantity_unit": "g",
        }
        payload.update(overrides)
        return self.client.post(f"{ADMIN}/products", json=payload)

    def ok_product(self, group_id: str | None = None, **overrides: object) -> dict[str, Any]:
        r = self.product(group_id or self.group()["id"], **overrides)
        assert r.status_code == 201, r.text
        return r.json()

    def region(self) -> dict[str, Any]:
        r = self.client.post(f"{ADMIN}/regions", json={"code": self.code(), "name": "지역"})
        assert r.status_code == 201, r.text
        body: dict[str, Any] = r.json()
        self.regions.append(body["id"])
        return body

    def store(self, region_id: str | None = None, name: str = "마트") -> dict[str, Any]:
        r = self.client.post(
            f"{ADMIN}/stores", json={"region_id": region_id or self.region()["id"], "name": name}
        )
        assert r.status_code == 201, r.text
        return r.json()

    def patch(self, kind: str, item_id: str, body: Mapping[str, object]) -> Response:
        return self.client.patch(f"{ADMIN}/{kind}/{item_id}", json=body)

    def barcode(self, product_id: str, code: str) -> Response:
        return self.client.post(f"{ADMIN}/products/{product_id}/barcodes", json={"code": code})

    def store_product(self, store_id: str, product_id: str, **extra: object) -> Response:
        return self.client.post(
            f"{ADMIN}/store-products",
            json={"store_id": store_id, "product_id": product_id, **extra},
        )


def cleanup(
    conn: psycopg.Connection[tuple[object, ...]], categories: list[str], regions: list[str]
) -> None:
    products = (
        "select p.id from app.products p join app.product_groups g on g.id = p.group_id"
        " where g.category_id = any(%(c)s)"
    )
    stores = "select id from app.stores where region_id = any(%(r)s)"
    params = {"c": categories, "r": regions}
    conn.execute(
        f"delete from app.store_products where product_id in ({products})"
        f" or store_id in ({stores})",
        params,
    )
    conn.execute(f"delete from app.product_barcodes where product_id in ({products})", params)
    conn.execute(f"delete from app.product_aliases where product_id in ({products})", params)
    conn.execute(f"delete from app.products where id in ({products})", params)
    conn.execute("delete from app.product_groups where category_id = any(%(c)s)", params)
    conn.execute("delete from app.categories where id = any(%(c)s)", params)
    conn.execute("delete from app.stores where region_id = any(%(r)s)", params)
    conn.execute("delete from app.regions where id = any(%(r)s)", params)


@pytest.fixture
def api(api_login: ApiLogin, migration_connect: Connect) -> Iterator[Api]:
    with make_client(api_login) as client:
        created = Api(client)
        try:
            yield created
        finally:
            with migration_connect() as conn:
                cleanup(conn, created.categories, created.regions)


def error_of(r: Response) -> tuple[int, str, list[Any]]:
    body = r.json()["error"]
    return r.status_code, body["code"], [d["loc"] for d in body["details"]]


def detail_types(r: Response) -> list[str]:
    return [d["type"] for d in r.json()["error"]["details"]]


def walk(
    client: TestClient, url: str, params: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    for _ in range(500):
        query: dict[str, str | int] = {**(params or {}), "limit": 1}
        if cursor:
            assert len(cursor) <= CURSOR_MAX
            query["cursor"] = cursor
        r = client.get(url, params=query)
        assert r.status_code == 200, r.text
        items += r.json()["items"]
        cursor = r.json()["next_cursor"]
        if cursor is None:
            return items
    raise AssertionError("끝나지 않음")


# ══ 상품군 ══


def test_group_create_list_and_fields(api: Api) -> None:
    category = api.category()
    group = api.group(category["id"], name=f"  봉지{TAB}라면 ")
    assert group["name"] == "봉지 라면"
    assert set(group) == {
        "id",
        "category_id",
        "category_code",
        "category_name",
        "name",
        "active",
        "created_at",
        "updated_at",
    }
    assert (group["category_id"], group["category_code"], group["category_name"]) == (
        category["id"],
        category["code"],
        "카테고리",
    )
    listed = api.client.get(
        f"{ADMIN}/product-groups", params={"category_id": category["id"]}
    ).json()
    assert [g["id"] for g in listed["items"]] == [group["id"]]


@pytest.mark.parametrize(
    "variant", ["봉지라면 Hot", "  봉지라면   HOT ", f"봉지라면{TAB}hot", fullwidth("봉지라면 Hot")]
)
def test_group_duplicate_variants_conflict_including_inactive(api: Api, variant: str) -> None:
    category = api.category()
    first = api.group(category["id"], name="봉지라면 hot")
    api.patch("product-groups", first["id"], {"active": False})
    r = api.client.post(
        f"{ADMIN}/product-groups", json={"category_id": category["id"], "name": variant}
    )
    assert error_of(r) == (409, "CONFLICT", [["body", "name"]])
    # 다른 카테고리면 같은 이름 허용
    api.group(api.category()["id"], name="봉지라면 hot")


def test_group_requires_active_category_and_category_is_immutable(api: Api, mdb: Conn) -> None:
    category = api.category()
    api.patch("categories", category["id"], {"active": False})
    for category_id in (category["id"], str(uuid.uuid4())):
        r = api.client.post(
            f"{ADMIN}/product-groups", json={"category_id": category_id, "name": "x"}
        )
        assert error_of(r) == (422, "VALIDATION_ERROR", [["body", "category_id"]])
    group = api.group()
    r = api.patch("product-groups", group["id"], {"category_id": category["id"]})
    assert error_of(r) == (422, "VALIDATION_ERROR", [["body", "category_id"]])
    with violates(mdb, INTEGRITY, "product_groups_immutable_columns"):
        mdb.execute(
            "update app.product_groups set category_id = %s where id = %s",
            (category["id"], group["id"]),
        )


def test_public_groups_show_only_effectively_active(api: Api) -> None:
    category = api.category()
    shown = api.group(category["id"], name="보임")
    hidden = api.group(category["id"], name="숨김")
    api.patch("product-groups", hidden["id"], {"active": False})
    other_category = api.category()
    in_hidden_category = api.group(other_category["id"])
    api.patch("categories", other_category["id"], {"active": False})

    r = api.client.get(f"{PUBLIC}/product-groups", params={"category": category["code"]})
    assert r.json() == {
        "items": [{"id": shown["id"], "category_code": category["code"], "name": "보임"}],
        "next_cursor": None,
    }
    everything = {g["id"] for g in api.client.get(f"{PUBLIC}/product-groups").json()["items"]}
    assert shown["id"] in everything
    assert hidden["id"] not in everything and in_hidden_category["id"] not in everything


def test_group_cursor_walk(api: Api) -> None:
    category = api.category()
    names = [(FOUR_BYTE * 100)[:99] + str(i) for i in range(3)]
    for name in names:
        api.group(category["id"], name=name)
    items = walk(api.client, f"{ADMIN}/product-groups", {"category_id": category["id"]})
    assert [g["name"] for g in items] == names


# ══ 상품: 중복(오매칭) ══


@pytest.mark.parametrize(
    "variant",
    [
        "Shin Ramyun Black",
        "  shin   RAMYUN black ",
        f"Shin{TAB}Ramyun{NEWLINE}Black",
        f"Shin{NBSP}Ramyun{IDEO_SPACE}Black",
        fullwidth("Shin Ramyun Black"),
    ],
)
def test_duplicate_name_variants_conflict(api: Api, variant: str) -> None:
    group = api.group()
    api.ok_product(group["id"], name="Shin Ramyun Black", brand="Nongshim")
    r = api.product(group["id"], name=variant, brand="  NONGSHIM ")
    assert error_of(r) == (409, "CONFLICT", [["body", "name"]])


@pytest.mark.parametrize(
    ("base_unit", "first", "second"),
    [
        ("g", ("1.5", "kg"), ("1500", "g")),
        ("g", ("1500", "g"), ("1.500", "kg")),
        ("mL", ("1", "L"), ("1000.000", "mL")),
        ("mL", ("500", "mL"), ("0.5", "L")),
    ],
)
def test_converted_spec_is_the_same_product(
    api: Api, base_unit: str, first: tuple[str, str], second: tuple[str, str]
) -> None:
    group = api.group(api.category(base_unit)["id"])
    api.ok_product(group["id"], quantity=first[0], quantity_unit=first[1])
    r = api.product(group["id"], quantity=second[0], quantity_unit=second[1])
    assert error_of(r) == (409, "CONFLICT", [["body", "name"]])


def test_null_brand_equals_null_brand_but_not_a_brand(api: Api) -> None:
    group = api.group()
    api.ok_product(group["id"])
    assert error_of(api.product(group["id"], brand=None))[0] == 409
    assert api.product(group["id"], brand="농심").status_code == 201
    assert error_of(api.product(group["id"], brand="농심"))[0] == 409


@pytest.mark.parametrize(
    "difference",
    [
        {"origin": "미국산"},
        {"attributes": {"grade": "1+", "storage": "REFRIGERATED"}},
        {"attributes": {"grade": "1++", "variety": "부사", "storage": "FROZEN"}},
        {"attributes": {"grade": "1++", "storage": "REFRIGERATED", "variety": "홍로"}},
        {"attributes": {"grade": "1++"}},
        {"pack_count": 5},
        {"quantity": "121"},
        {"brand": "한우"},
    ],
)
def test_any_identity_difference_is_a_different_product(
    api: Api, difference: dict[str, object]
) -> None:
    group = api.group()
    base: dict[str, object] = {
        "product_type": "FRESH",
        "name": "한우 등심",
        "origin": "국내산",
        "attributes": {"grade": "1++", "storage": "REFRIGERATED"},
    }
    api.ok_product(group["id"], **base)
    r = api.product(group["id"], **{**base, **difference})
    assert r.status_code == 201, r.text
    # 같은 값을 다시 넣으면 409
    assert error_of(api.product(group["id"], **{**base, **difference}))[0] == 409


def test_manufacturer_and_base_override_are_not_part_of_identity(api: Api) -> None:
    group = api.group()
    api.ok_product(group["id"], manufacturer="농심")
    assert error_of(api.product(group["id"], manufacturer="다른 회사"))[0] == 409
    assert error_of(api.product(group["id"], base_quantity="1", base_unit="g"))[0] == 409


def test_same_name_in_other_group_allowed(api: Api) -> None:
    category = api.category()
    api.ok_product(api.group(category["id"], "a")["id"])
    api.ok_product(api.group(category["id"], "b")["id"])


def test_inactive_product_still_reserves_identity(api: Api) -> None:
    group = api.group()
    first = api.ok_product(group["id"])
    assert api.patch("products", first["id"], {"active": False}).status_code == 200
    assert error_of(api.product(group["id"]))[0] == 409
    assert api.patch("products", first["id"], {"active": True}).json()["active"] is True


def test_rename_or_move_into_existing_identity_conflicts(api: Api) -> None:
    category = api.category()
    group_a, group_b = api.group(category["id"], "a"), api.group(category["id"], "b")
    api.ok_product(group_a["id"], name="진라면")
    other = api.ok_product(group_a["id"], name="안성탕면")
    r = api.patch("products", other["id"], {"name": " 진라면 "})
    assert error_of(r) == (409, "CONFLICT", [["body", "name"]])
    in_b = api.ok_product(group_b["id"], name="진라면")
    r = api.patch("products", in_b["id"], {"group_id": group_a["id"]})
    assert error_of(r) == (409, "CONFLICT", [["body", "name"]])


def test_concurrent_duplicate_product_creation_one_wins(api: Api, api_login: ApiLogin) -> None:
    """앱·클라이언트는 스레드 시작 전에 본 스레드에서 만들고 준비 요청까지 보낸다(Q01-F S3).

    FastAPI(0.166)는 첫 요청의 라우트 매칭 때 라우트 상태를 만들며 그 안에서
    warnings.catch_warnings()를 쓴다. Python 3.13에서 이 전역 필터 교체는 스레드 안전하지 않아,
    두 앱의 첫 요청이 동시에 오면 숨긴 pydantic 경고가 새거나 오류로 승격된 경고가 500이 된다.
    스레드 안 예외는 모아서 본 테스트에서 다시 던진다."""
    group = api.group()
    barrier = threading.Barrier(2, timeout=20)
    results: list[int] = []
    errors: list[BaseException] = []
    payload = {
        "group_id": group["id"],
        "product_type": "STANDARD",
        "name": "경합 상품",
        "quantity": "1",
        "quantity_unit": "kg",
    }

    def create(client: TestClient, quantity: str, unit: str) -> None:
        try:
            barrier.wait()
            r = client.post(
                f"{ADMIN}/products", json={**payload, "quantity": quantity, "quantity_unit": unit}
            )
            results.append(r.status_code)
        except BaseException as exc:  # 본 테스트로 전달한다
            errors.append(exc)
            barrier.abort()

    with ExitStack() as stack:
        clients = [stack.enter_context(make_client(api_login)) for _ in range(2)]
        for client in clients:  # 같은 경로의 첫 요청(본문 없음 → 422, DB 쓰기 없음)
            assert client.post(f"{ADMIN}/products", json={}).status_code == 422
        threads = [
            threading.Thread(target=create, args=(c, *a))
            for c, a in zip(clients, (("1", "kg"), ("1000", "g")), strict=True)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        assert not any(t.is_alive() for t in threads), "스레드가 끝나지 않음"
    if errors:
        raise errors[0]
    assert sorted(results) == [201, 409]


# ══ 상품: 불변·이동 ══


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("product_type", "FRESH"),
        ("quantity", "200"),
        ("quantity_unit", "kg"),
        ("pack_count", 2),
        ("base_quantity", "1"),
        ("base_unit", "g"),
        ("origin", "국내산"),
        ("attributes", {"grade": "1"}),
    ],
)
def test_patch_rejects_immutable_fields(api: Api, field_name: str, value: object) -> None:
    product = api.ok_product()
    r = api.patch("products", product["id"], {field_name: value})
    assert error_of(r) == (422, "VALIDATION_ERROR", [["body", field_name]])
    assert detail_types(r) == ["extra_forbidden"]


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("product_type", "FRESH"),
        ("quantity", 200),
        ("quantity_unit", "kg"),
        ("pack_count", 2),
        ("base_quantity", 1),
        ("base_unit", "g"),
        ("origin", "국내산"),
        ("attributes", '{"grade": "1"}'),
    ],
)
def test_owner_cannot_change_immutable_columns(
    api: Api, mdb: Conn, column: str, value: object
) -> None:
    product = (
        api.ok_product(base_quantity="100", base_unit="g")
        if column != "base_unit"
        else api.ok_product()
    )
    query = f"update app.products set {column} = %s where id = %s"
    with violates(mdb, INTEGRITY, "products_immutable_columns"):
        mdb.execute(query, (value, product["id"]))  # pyright: ignore[reportArgumentType, reportCallIssue]


def test_group_move_rules(api: Api, mdb: Conn) -> None:
    category = api.category()
    home, sibling = api.group(category["id"], "a"), api.group(category["id"], "b")
    elsewhere = api.group(api.category()["id"])
    product = api.ok_product(home["id"])

    r = api.patch("products", product["id"], {"group_id": elsewhere["id"]})
    assert error_of(r) == (422, "VALIDATION_ERROR", [["body", "group_id"]])
    assert detail_types(r) == ["other_category"]
    with violates(mdb, INTEGRITY, "products_group_same_category"):
        mdb.execute(
            "update app.products set group_id = %s where id = %s", (elsewhere["id"], product["id"])
        )

    api.patch("product-groups", sibling["id"], {"active": False})
    r = api.patch("products", product["id"], {"group_id": sibling["id"]})
    assert error_of(r) == (422, "VALIDATION_ERROR", [["body", "group_id"]])
    assert error_of(api.patch("products", product["id"], {"group_id": str(uuid.uuid4())}))[0] == 422

    api.patch("product-groups", sibling["id"], {"active": True})
    moved = api.patch(
        "products", product["id"], {"group_id": sibling["id"], "name": "새 이름", "brand": "브랜드"}
    )
    assert moved.status_code == 200, moved.text
    assert (moved.json()["group_id"], moved.json()["group_name"], moved.json()["name"]) == (
        sibling["id"],
        "b",
        "새 이름",
    )
    cleared = api.patch("products", product["id"], {"brand": None, "manufacturer": None})
    assert (cleared.json()["brand"], cleared.json()["manufacturer"]) == (None, None)


def test_patch_null_on_required_and_unknown_product(api: Api) -> None:
    product = api.ok_product()
    for body in ({"name": None}, {"group_id": None}, {"active": None}):
        assert error_of(api.patch("products", product["id"], body))[0] == 422
    assert error_of(api.patch("products", str(uuid.uuid4()), {"name": "x"}))[:2] == (
        404,
        "NOT_FOUND",
    )
    assert api.client.get(f"{ADMIN}/products/{uuid.uuid4()}").status_code == 404


# ══ 상품: 단위·규격 ══


def test_product_fields_and_effective_base(api: Api) -> None:
    category = api.category("g", "100")
    group = api.group(category["id"], "라면")
    created = api.ok_product(
        group["id"],
        name=" 신라면  멀티팩 ",
        brand=" 농심 ",
        quantity="120.500",
        pack_count=5,
        attributes={"grade": None, "storage": "ROOM_TEMPERATURE"},
    )
    expected: dict[str, object] = {
        "group_id": group["id"],
        "group_name": "라면",
        "category_id": category["id"],
        "category_code": category["code"],
        "product_type": "STANDARD",
        "name": "신라면 멀티팩",
        "brand": "농심",
        "manufacturer": None,
        "origin": None,
        "quantity": "120.5",
        "quantity_unit": "g",
        "pack_count": 5,
        "base_quantity": None,
        "base_unit": None,
        "effective_base_quantity": "100",
        "effective_base_unit": "g",
        "attributes": {"storage": "ROOM_TEMPERATURE"},
        "active": True,
    }
    assert {k: created[k] for k in expected} == expected
    assert set(created) == {*expected, "id", "created_at", "updated_at"}

    overridden = api.ok_product(
        group["id"],
        name="생수",
        quantity="2",
        quantity_unit="L",
        base_quantity="100",
        base_unit="mL",
    )
    assert (overridden["effective_base_quantity"], overridden["effective_base_unit"]) == (
        "100",
        "mL",
    )


@pytest.mark.parametrize(
    ("category_unit", "overrides", "field_name", "kind"),
    [
        ("g", {"quantity": "500", "quantity_unit": "mL"}, "quantity_unit", "incompatible_unit"),
        ("g", {"quantity": "1", "quantity_unit": "L"}, "quantity_unit", "incompatible_unit"),
        ("g", {"quantity": "10", "quantity_unit": "ea"}, "quantity_unit", "incompatible_unit"),
        ("ea", {"quantity": "120", "quantity_unit": "g"}, "quantity_unit", "incompatible_unit"),
        (
            "g",
            {"quantity": "120", "quantity_unit": "g", "base_quantity": "1", "base_unit": "ea"},
            "quantity_unit",
            "incompatible_unit",
        ),
        ("ea", {"quantity": "30", "quantity_unit": "ea", "pack_count": 2}, "pack_count", "ea_pack"),
        ("g", {"quantity": "1", "quantity_unit": "bunch"}, "quantity_unit", "fresh_only"),
        ("g", {"quantity": None, "quantity_unit": None}, "quantity", "missing"),
        ("g", {"quantity_unit": None}, "quantity_unit", "pair"),
        ("g", {"base_quantity": "100"}, "base_unit", "pair"),
    ],
)
def test_spec_rules_point_at_field(
    api: Api, category_unit: str, overrides: dict[str, object], field_name: str, kind: str
) -> None:
    group = api.group(api.category(category_unit)["id"])
    r = api.product(group["id"], **overrides)
    assert error_of(r) == (422, "VALIDATION_ERROR", [["body", field_name]]), r.text
    assert detail_types(r) == [kind]


@pytest.mark.parametrize(
    ("category_unit", "overrides"),
    [
        ("g", {"product_type": "FRESH", "quantity": None, "quantity_unit": None}),
        ("g", {"product_type": "FRESH", "quantity": "1", "quantity_unit": "bunch"}),
        ("ea", {"product_type": "FRESH", "quantity": "1", "quantity_unit": "net"}),
        ("mL", {"product_type": "FRESH", "quantity": "1", "quantity_unit": "pack"}),
        (
            "g",
            {"quantity": "500", "quantity_unit": "mL", "base_quantity": "100", "base_unit": "mL"},
        ),
        ("ea", {"quantity": "30", "quantity_unit": "ea"}),
        ("mL", {"quantity": "1.5", "quantity_unit": "L", "pack_count": 6}),
    ],
)
def test_spec_rules_accept_valid(
    api: Api, category_unit: str, overrides: dict[str, object]
) -> None:
    group = api.group(api.category(category_unit)["id"])
    r = api.product(group["id"], **overrides)
    assert r.status_code == 201, r.text


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("pack_count", 0),
        ("pack_count", 1000),
        ("pack_count", "2"),
        ("pack_count", True),
        ("quantity", "0"),
        ("quantity", "1.2345"),
        ("quantity", 120),
        ("quantity_unit", "근"),
        ("product_type", "OTHER"),
        ("name", "가" * 201),
        ("name", "   "),
        ("brand", ""),
        ("brand", "a" * 101),
        ("manufacturer", f"농{chr(0x200B)}심"),
        ("origin", f"국내{chr(0)}산"),
        ("attributes", None),
        ("attributes", []),
    ],
)
def test_invalid_product_fields(api: Api, field_name: str, value: object) -> None:
    r = api.product(api.group()["id"], **{field_name: value})
    status, code, locs = error_of(r)
    assert (status, code) == (422, "VALIDATION_ERROR")
    assert locs[0][:2] == ["body", field_name], locs


@pytest.mark.parametrize(
    ("attributes", "loc"),
    [
        ({"color": "red"}, ["body", "attributes", "color"]),
        ({"grade": ""}, ["body", "attributes", "grade"]),
        ({"grade": "  "}, ["body", "attributes", "grade"]),
        ({"grade": "가" * 51}, ["body", "attributes", "grade"]),
        ({"grade": 1}, ["body", "attributes", "grade"]),
        ({"variety": f"부{chr(0x202E)}사"}, ["body", "attributes", "variety"]),
        ({"storage": "COLD"}, ["body", "attributes", "storage"]),
    ],
)
def test_invalid_attributes(api: Api, attributes: dict[str, object], loc: list[str]) -> None:
    r = api.product(api.group()["id"], attributes=attributes)
    assert error_of(r)[:2] == (422, "VALIDATION_ERROR")
    assert error_of(r)[2][0] == loc


def test_attribute_values_are_cleaned(api: Api) -> None:
    product = api.ok_product(
        product_type="FRESH", attributes={"grade": f" 1{TAB}++ ", "variety": None}
    )
    assert product["attributes"] == {"grade": "1 ++"}


def test_create_requires_effectively_active_group(api: Api) -> None:
    category = api.category()
    off_group = api.group(category["id"], "꺼진 군")
    api.patch("product-groups", off_group["id"], {"active": False})
    other_category = api.category()
    group_in_off_category = api.group(other_category["id"])
    api.patch("categories", other_category["id"], {"active": False})
    for group_id in (off_group["id"], group_in_off_category["id"], str(uuid.uuid4())):
        assert error_of(api.product(group_id)) == (422, "VALIDATION_ERROR", [["body", "group_id"]])


# ══ DB 직접 입력도 같은 규칙 ══


def _group_row(mdb: Conn, base_unit: str) -> object:
    category = mdb.execute(
        "insert into app.categories (code, name, base_quantity, base_unit)"
        " values (%s, 'x', 1, %s) returning id",
        (f"t07-db-{secrets.token_hex(4)}", base_unit),
    ).fetchone()
    assert category
    group = mdb.execute(
        "insert into app.product_groups (category_id, name) values (%s, 'g') returning id",
        (category[0],),
    ).fetchone()
    assert group
    return group[0]


def _insert_product(mdb: Conn, group: object, **values: object) -> None:
    row: dict[str, object] = {
        "group_id": group,
        "product_type": "STANDARD",
        "name": "p",
        "quantity": 1,
        "quantity_unit": "g",
        **values,
    }
    cols = ", ".join(row)
    marks = ", ".join(["%s"] * len(row))
    mdb.execute(f"insert into app.products ({cols}) values ({marks})", list(row.values()))  # pyright: ignore[reportArgumentType, reportCallIssue]


@pytest.mark.parametrize(
    ("base_unit", "values", "sqlstate", "constraint"),
    [
        ("g", {"quantity_unit": "mL"}, INTEGRITY, "products_unit_compatible"),
        ("ea", {"quantity_unit": "kg"}, INTEGRITY, "products_unit_compatible"),
        ("ea", {"quantity_unit": "ea", "pack_count": 2}, "23514", "products_ea_single_pack"),
        ("g", {"pack_count": 1000}, "23514", "products_pack_count_range"),
        ("g", {"quantity_unit": "bunch"}, "23514", "products_fresh_only_units"),
        ("g", {"name": " p"}, "23514", "products_name_canonical"),
        ("g", {"name": "p" * 201}, "23514", "products_name_canonical"),
        ("g", {"brand": f"a{TAB}b"}, "23514", "products_brand_canonical"),
        # 공백 문자뿐(정리하면 빈 값): T04 btrim은 탭·개행을 지우지 않아 통과하던 값
        ("g", {"name": TAB + NEWLINE}, "23514", "products_name_canonical"),
        ("g", {"brand": TAB}, "23514", "products_brand_canonical"),
        ("g", {"attributes": '{"grade": "\\t"}'}, "23514", "products_attributes_allowed"),
        ("g", {"manufacturer": ""}, "23514", "products_manufacturer_canonical"),
        ("g", {"origin": "a" * 101}, "23514", "products_origin_canonical"),
        ("g", {"attributes": '{"color": "red"}'}, "23514", "products_attributes_allowed"),
        ("g", {"attributes": '{"grade": ""}'}, "23514", "products_attributes_allowed"),
        ("g", {"attributes": '{"grade": 1}'}, "23514", "products_attributes_allowed"),
        ("g", {"attributes": '{"storage": "COLD"}'}, "23514", "products_attributes_allowed"),
        ("g", {"attributes": '{"variety": "a  b"}'}, "23514", "products_attributes_allowed"),
    ],
)
def test_db_enforces_product_rules(
    mdb: Conn, base_unit: str, values: dict[str, object], sqlstate: str, constraint: str
) -> None:
    group = _group_row(mdb, base_unit)
    with violates(mdb, sqlstate, constraint):
        _insert_product(mdb, group, **values)


def test_db_identity_key_and_fresh_units(mdb: Conn) -> None:
    group = _group_row(mdb, "g")
    _insert_product(
        mdb, group, name="A b", quantity=1.5, quantity_unit="kg", attributes='{"grade": "1+"}'
    )
    with violates(mdb, "23505", "products_identity_key"):
        _insert_product(
            mdb, group, name="a B", quantity=1500, quantity_unit="g", attributes='{"grade": "1+"}'
        )
    _insert_product(mdb, group, product_type="FRESH", quantity_unit="bunch")
    _insert_product(mdb, group, product_type="FRESH", quantity=None, quantity_unit=None)


def test_db_text_canonical_for_other_tables(api: Api, mdb: Conn) -> None:
    product = api.ok_product()
    store = api.store()
    with violates(mdb, "23514", "product_groups_name_canonical"):
        mdb.execute(
            "update app.product_groups set name = 'a  b'"
            " where id = (select group_id from app.products where id = %s)",
            (product["id"],),
        )
    with violates(mdb, "23514", "product_aliases_alias_canonical"):
        mdb.execute(
            "insert into app.product_aliases (product_id, alias) values (%s, ' a')",
            (product["id"],),
        )
    with violates(mdb, "23514", "store_products_store_label_canonical"):
        mdb.execute(
            "insert into app.store_products (store_id, product_id, store_label)"
            " values (%s, %s, %s)",
            (store["id"], product["id"], "a" + IDEO_SPACE + "b"),
        )


# ══ 바코드 ══


def test_barcode_is_cleaned_and_listed(api: Api) -> None:
    product = api.ok_product()
    r = api.barcode(product["id"], " 880-1043 014809 ")
    assert r.status_code == 201, r.text
    assert {k: r.json()[k] for k in ("raw_code", "gtin")} == {
        "raw_code": "8801043014809",
        "gtin": "08801043014809",
    }
    detail = api.client.get(f"{ADMIN}/products/{product['id']}").json()
    assert [b["gtin"] for b in detail["barcodes"]] == ["08801043014809"]
    assert set(detail["barcodes"][0]) == {"id", "raw_code", "gtin", "created_at"}


@pytest.mark.parametrize(
    "code",
    [
        "1234567",
        "123456789",
        "1234567890",
        "12345678901",
        "123456789012345",
        "88010430148a9",
        "",
        "   ",
        fullwidth("8801043014809"),
        f"8801043{TAB}014809",
        "880_1043014809",
    ],
)
def test_barcode_format_errors(api: Api, code: str) -> None:
    r = api.barcode(api.ok_product()["id"], code)
    assert error_of(r) == (422, "VALIDATION_ERROR", [["body", "code"]])
    assert detail_types(r) not in (["invalid_check_digit"], ["restricted_barcode"])


def test_barcode_check_digit_error(api: Api) -> None:
    r = api.barcode(api.ok_product()["id"], "8801043014808")
    assert error_of(r) == (422, "VALIDATION_ERROR", [["body", "code"]])
    assert detail_types(r) == ["invalid_check_digit"]


def test_upc_and_ean_of_same_gtin_conflict_with_owner(api: Api) -> None:
    owner = api.ok_product(name="원래 상품")
    other = api.ok_product(name="다른 상품")
    assert api.barcode(owner["id"], "012345678905").status_code == 201
    for code in ("0012345678905", "00012345678905", "012345678905"):
        r = api.barcode(other["id"], code)
        assert error_of(r) == (409, "CONFLICT", [["body", "code"]])
        assert r.json()["error"]["details"][0]["product_id"] == owner["id"]
        assert detail_types(r) == ["duplicate"]


def test_product_id_appears_only_in_barcode_conflict(api: Api) -> None:
    r = api.barcode(api.ok_product()["id"], "8801043014808")
    assert "product_id" not in r.json()["error"]["details"][0]


# 매장 내·쿠폰 범위 경계(GTIN-13 접두 세 자리). 체크 숫자는 맞게 붙인다
RESTRICTED_PREFIXES = [
    "020",
    "029",
    "040",
    "049",
    "050",
    "059",
    "200",
    "250",
    "299",
    "980",
    "981",
    "984",
    "990",
    "999",
]
ALLOWED_PREFIXES = ["019", "030", "039", "060", "199", "300", "880", "979", "985", "989"]


def ean13(prefix: str) -> str:
    return with_check_digit(prefix + "123456789")


@pytest.mark.parametrize(
    "code",
    [
        *(ean13(p) for p in RESTRICTED_PREFIXES),
        with_check_digit("21234567890"),  # UPC-A number system 2(저울 라벨)
        with_check_digit("41234567890"),  # UPC-A number system 4
        with_check_digit("51234567890"),  # UPC-A number system 5(쿠폰)
        with_check_digit("0123456"),  # GTIN-8 첫 자리 0
        with_check_digit("2123456"),  # GTIN-8 첫 자리 2
        with_check_digit("1020123456789"),  # 지시 숫자 1 + 020
    ],
)
def test_restricted_barcodes_rejected(api: Api, code: str) -> None:
    r = api.barcode(api.ok_product()["id"], code)
    assert error_of(r) == (422, "VALIDATION_ERROR", [["body", "code"]]), code
    assert detail_types(r) == ["restricted_barcode"]
    lookup = api.client.get(f"{PUBLIC}/products/barcode/{code}")
    assert error_of(lookup) == (422, "VALIDATION_ERROR", [["path", "code"]])
    assert detail_types(lookup) == ["restricted_barcode"]


@pytest.mark.parametrize(
    "code",
    [
        *(ean13(p) for p in ALLOWED_PREFIXES),
        with_check_digit("01234567890"),  # UPC-A number system 0
        with_check_digit("1123456"),  # GTIN-8 첫 자리 1
        with_check_digit("9123456"),
        with_check_digit("1880123456789"),  # 지시 숫자 1 + 880
    ],
)
def test_allowed_barcodes_accepted(api: Api, code: str) -> None:
    assert api.barcode(api.ok_product()["id"], code).status_code == 201, code


def test_python_and_db_restricted_ranges_agree(mdb: Conn) -> None:
    samples = [ean13(f"{p:03d}") for p in range(1000)]
    samples += [with_check_digit(f"{d}123456") for d in range(10)]
    samples += [
        with_check_digit(f"{i}{p:03d}123456789")
        for i in (1, 9)
        for p in (20, 99, 200, 880, 980, 990)
    ]
    rows = mdb.execute(
        "select x, app.gtin_is_restricted(app.normalize_gtin(x)) from unnest(%s::text[]) x",
        (samples,),
    ).fetchall()
    assert len(rows) == len(samples)
    mismatched = [x for x, db_says in rows if is_restricted(str(x).zfill(14)) is not db_says]
    assert mismatched == []


def test_db_rejects_restricted_barcode(api: Api, mdb: Conn) -> None:
    product = api.ok_product()
    with violates(mdb, "23514", "product_barcodes_not_restricted"):
        mdb.execute(
            "insert into app.product_barcodes (product_id, raw_code) values (%s, %s)",
            (product["id"], ean13("200")),
        )


def test_barcode_delete_and_reattach(api: Api) -> None:
    first, second = api.ok_product(name="첫째"), api.ok_product(name="둘째")
    barcode = api.barcode(first["id"], "8801043014809").json()
    wrong = api.client.delete(f"{ADMIN}/products/{second['id']}/barcodes/{barcode['id']}")
    assert error_of(wrong)[:2] == (404, "NOT_FOUND")
    r = api.client.delete(f"{ADMIN}/products/{first['id']}/barcodes/{barcode['id']}")
    assert r.status_code == 204 and r.content == b""
    assert (
        api.client.delete(f"{ADMIN}/products/{first['id']}/barcodes/{barcode['id']}").status_code
        == 404
    )
    assert api.barcode(second["id"], "8801043014809").status_code == 201


def test_barcode_on_inactive_or_missing_product(api: Api) -> None:
    product = api.ok_product()
    api.patch("products", product["id"], {"active": False})
    assert api.barcode(product["id"], "8801043014809").status_code == 201
    assert error_of(api.barcode(str(uuid.uuid4()), "8801043014816"))[:2] == (404, "NOT_FOUND")


# ══ 별칭 ══


def test_alias_rules(api: Api) -> None:
    product = api.ok_product(name="신라면 블랙")
    other = api.ok_product(name="다른 상품")
    r = api.client.post(
        f"{ADMIN}/products/{product['id']}/aliases", json={"alias": "  블랙  신라면 "}
    )
    assert r.status_code == 201, r.text
    alias = r.json()
    assert alias["alias"] == "블랙 신라면" and set(alias) == {"id", "alias", "created_at"}
    for variant in ("블랙 신라면", f"블랙{TAB}신라면", fullwidth("블랙 신라면")):
        dup = api.client.post(f"{ADMIN}/products/{product['id']}/aliases", json={"alias": variant})
        assert error_of(dup) == (409, "CONFLICT", [["body", "alias"]])
    same_as_name = api.client.post(
        f"{ADMIN}/products/{product['id']}/aliases", json={"alias": " 신라면  블랙"}
    )
    assert error_of(same_as_name) == (422, "VALIDATION_ERROR", [["body", "alias"]])
    assert (
        api.client.post(
            f"{ADMIN}/products/{other['id']}/aliases", json={"alias": "블랙 신라면"}
        ).status_code
        == 201
    )
    for bad in ("", "  ", "가" * 201, f"블{chr(0x200B)}랙"):
        assert (
            error_of(
                api.client.post(f"{ADMIN}/products/{product['id']}/aliases", json={"alias": bad})
            )[0]
            == 422
        )
    assert (
        api.client.post(f"{ADMIN}/products/{uuid.uuid4()}/aliases", json={"alias": "x"}).status_code
        == 404
    )

    detail = api.client.get(f"{ADMIN}/products/{product['id']}").json()
    assert [a["alias"] for a in detail["aliases"]] == ["블랙 신라면"]
    assert (
        api.client.delete(f"{ADMIN}/products/{other['id']}/aliases/{alias['id']}").status_code
        == 404
    )
    assert (
        api.client.delete(f"{ADMIN}/products/{product['id']}/aliases/{alias['id']}").status_code
        == 204
    )
    assert (
        api.client.delete(f"{ADMIN}/products/{product['id']}/aliases/{alias['id']}").status_code
        == 404
    )


# ══ 공개 상품 ══


def test_public_product_detail_and_barcode_lookup(api: Api) -> None:
    category = api.category("g", "100")
    group = api.group(category["id"], "라면")
    product = api.ok_product(
        group["id"], name="신라면", brand="농심", pack_count=5, base_quantity="10", base_unit="g"
    )
    api.barcode(product["id"], "8801043014809")
    api.barcode(product["id"], "012345678905")
    expected: dict[str, object] = {
        "id": product["id"],
        "group_id": group["id"],
        "group_name": "라면",
        "category_code": category["code"],
        "product_type": "STANDARD",
        "name": "신라면",
        "brand": "농심",
        "manufacturer": None,
        "origin": None,
        "quantity": "120",
        "quantity_unit": "g",
        "pack_count": 5,
        "base_quantity": "10",
        "base_unit": "g",
        "attributes": {},
        "barcodes": ["00012345678905", "08801043014809"],
    }
    assert api.client.get(f"{PUBLIC}/products/{product['id']}").json() == expected
    for code in ("8801043014809", "880-1043-014809", "0012345678905"):
        assert api.client.get(f"{PUBLIC}/products/barcode/{code}").json() == expected
    no_override = api.ok_product(group["id"], name="진라면")
    body = api.client.get(f"{PUBLIC}/products/{no_override['id']}").json()
    assert (body["base_quantity"], body["base_unit"]) == ("100", "g")


@pytest.mark.parametrize("hide", ["product", "group", "category"])
def test_public_hides_effectively_inactive_product(api: Api, hide: str) -> None:
    category = api.category()
    group = api.group(category["id"])
    product = api.ok_product(group["id"])
    api.barcode(product["id"], "8801043014809")
    kind, target = {
        "product": ("products", product),
        "group": ("product-groups", group),
        "category": ("categories", category),
    }[hide]
    api.patch(kind, target["id"], {"active": False})
    assert error_of(api.client.get(f"{PUBLIC}/products/{product['id']}"))[:2] == (404, "NOT_FOUND")
    assert error_of(api.client.get(f"{PUBLIC}/products/barcode/8801043014809"))[:2] == (
        404,
        "NOT_FOUND",
    )
    api.patch(kind, target["id"], {"active": True})
    assert api.client.get(f"{PUBLIC}/products/{product['id']}").status_code == 200
    assert api.client.get(f"{PUBLIC}/products/barcode/8801043014809").status_code == 200


def test_public_barcode_lookup_errors(api: Api) -> None:
    assert error_of(api.client.get(f"{PUBLIC}/products/barcode/8801043014816"))[:2] == (
        404,
        "NOT_FOUND",
    )
    for code, kind in (
        ("12345", "value_error"),
        ("8801043014808", "invalid_check_digit"),
        (ean13("200"), "restricted_barcode"),
    ):
        r = api.client.get(f"{PUBLIC}/products/barcode/{code}")
        assert error_of(r) == (422, "VALIDATION_ERROR", [["path", "code"]])
        assert detail_types(r) == [kind]
    assert api.client.get(f"{PUBLIC}/products/{uuid.uuid4()}").status_code == 404
    assert api.client.get(f"{PUBLIC}/products/barcode/{'1' * 65}").status_code == 422


# ══ 관리자 상품 목록 ══


def test_admin_product_list_filters(api: Api) -> None:
    category = api.category()
    group_a, group_b = api.group(category["id"], "a"), api.group(category["id"], "b")
    shin = api.ok_product(group_a["id"], name="Shin Ramyun", brand="Nongshim")
    jin = api.ok_product(group_b["id"], name="진라면", brand="오뚜기")
    off = api.ok_product(group_b["id"], name="꺼진 라면")
    api.patch("products", off["id"], {"active": False})

    def ids(**params: str) -> list[str]:
        return [
            p["id"]
            for p in walk(
                api.client, f"{ADMIN}/products", {"category_id": category["id"], **params}
            )
        ]

    assert ids() == sorted(
        [shin["id"], jin["id"], off["id"]],
        key=lambda i: {shin["id"]: "Shin Ramyun", jin["id"]: "진라면", off["id"]: "꺼진 라면"}[i],
    )
    assert ids(group_id=group_a["id"]) == [shin["id"]]
    assert set(ids(active="false")) == {off["id"]}
    assert ids(q="  SHIN ") == [shin["id"]]
    assert ids(q=fullwidth("ramyun")) == [shin["id"]]
    assert ids(q="오뚜기") == [jin["id"]]
    assert ids(q="nongshim") == [shin["id"]]
    for bad in ("", "   ", f"a{chr(0)}b", "x" * 101):
        r = api.client.get(f"{ADMIN}/products", params={"q": bad})
        assert error_of(r)[:2] == (422, "VALIDATION_ERROR")
        assert error_of(r)[2] == [["query", "q"]]


def test_longest_product_names_walk_within_cursor_limit(
    api: Api, migration_connect: Connect
) -> None:
    group = api.group()
    names = [(FOUR_BYTE * 200)[:199] + str(i) for i in range(3)]
    for name in names:
        api.ok_product(group["id"], name=name)
    # DB 직접 입력이 받는 가장 넓은 문자(제어 문자, JSON 6바이트)로 200자
    worst = ["".join(chr(1) for _ in range(199)) + str(i) for i in range(3)]
    with migration_connect() as conn:
        for name in worst:
            conn.execute(
                "insert into app.products (group_id, product_type, name, quantity, quantity_unit)"
                " values (%s, 'STANDARD', %s, 1, 'g')",
                (group["id"], name),
            )
    items = walk(api.client, f"{ADMIN}/products", {"group_id": group["id"]})
    assert [p["name"] for p in items] == sorted(worst) + names
    longest = encode_cursor("admin-products", [worst[0], uuid.uuid4()])
    assert len(longest) <= CURSOR_MAX


def test_cursor_of_other_list_is_400(api: Api) -> None:
    other = encode_cursor("admin-stores", ["x", str(uuid.uuid4())])
    for url in (f"{ADMIN}/products", f"{ADMIN}/product-groups"):
        assert error_of(api.client.get(url, params={"cursor": other}))[:2] == (400, "BAD_REQUEST")
    by_product = encode_cursor("admin-store-products-by-product", ["x", str(uuid.uuid4())])
    r = api.client.get(
        f"{ADMIN}/store-products", params={"store_id": str(uuid.uuid4()), "cursor": by_product}
    )
    assert error_of(r)[:2] == (400, "BAD_REQUEST")


# ══ 마트별 상품 ══


def test_store_product_create_fields_and_effective_active(api: Api) -> None:
    region = api.region()
    store = api.store(region["id"], "다산마트")
    product = api.ok_product(name="신라면")
    r = api.store_product(store["id"], product["id"], store_label=f" 신라면{TAB}(봉) ")
    assert r.status_code == 201, r.text
    item = r.json()
    expected: dict[str, object] = {
        "store_id": store["id"],
        "store_name": "다산마트",
        "region_code": region["code"],
        "store_effective_active": True,
        "product_id": product["id"],
        "product_name": "신라면",
        "store_label": "신라면 (봉)",
        "active": True,
        "effective_active": True,
    }
    assert {k: item[k] for k in expected} == expected
    assert set(item) == {*expected, "id", "created_at", "updated_at"}

    api.patch("regions", region["id"], {"active": False})
    listed = api.client.get(f"{ADMIN}/store-products", params={"store_id": store["id"]}).json()[
        "items"
    ]
    assert (
        listed[0]["store_effective_active"],
        listed[0]["effective_active"],
        listed[0]["active"],
    ) == (False, False, True)
    api.patch("regions", region["id"], {"active": True})
    api.patch("products", product["id"], {"active": False})
    listed = api.client.get(f"{ADMIN}/store-products", params={"product_id": product["id"]}).json()[
        "items"
    ]
    assert (listed[0]["store_effective_active"], listed[0]["effective_active"]) == (True, False)

    cleared = api.patch("store-products", item["id"], {"store_label": None, "active": False}).json()
    assert (cleared["store_label"], cleared["active"], cleared["effective_active"]) == (
        None,
        False,
        False,
    )


@pytest.mark.parametrize("off", ["store", "region", "product", "group", "category"])
def test_store_product_requires_effectively_active_parents(api: Api, off: str) -> None:
    category = api.category()
    group = api.group(category["id"])
    product = api.ok_product(group["id"])
    region = api.region()
    store = api.store(region["id"])
    kind, target, field_name = {
        "store": ("stores", store, "store_id"),
        "region": ("regions", region, "store_id"),
        "product": ("products", product, "product_id"),
        "group": ("product-groups", group, "product_id"),
        "category": ("categories", category, "product_id"),
    }[off]
    api.patch(kind, target["id"], {"active": False})
    r = api.store_product(store["id"], product["id"])
    assert error_of(r) == (422, "VALIDATION_ERROR", [["body", field_name]])
    api.patch(kind, target["id"], {"active": True})
    assert api.store_product(store["id"], product["id"]).status_code == 201


def test_store_product_missing_parents_duplicate_and_immutable(api: Api) -> None:
    store, product = api.store(), api.ok_product()
    assert error_of(api.store_product(str(uuid.uuid4()), product["id"]))[2] == [
        ["body", "store_id"]
    ]
    assert error_of(api.store_product(store["id"], str(uuid.uuid4())))[2] == [
        ["body", "product_id"]
    ]
    created = api.store_product(store["id"], product["id"]).json()
    api.patch("store-products", created["id"], {"active": False})
    assert error_of(api.store_product(store["id"], product["id"])) == (
        409,
        "CONFLICT",
        [["body", "product_id"]],
    )
    for body in (
        {"store_id": api.store()["id"]},
        {"product_id": api.ok_product(name="다른")["id"]},
        {"active": None},
    ):
        assert error_of(api.patch("store-products", created["id"], body))[0] == 422
    assert api.patch("store-products", str(uuid.uuid4()), {"active": True}).status_code == 404
    for bad in ("", "  ", "가" * 201, f"a{chr(0x200B)}"):
        assert error_of(api.patch("store-products", created["id"], {"store_label": bad}))[0] == 422


def test_store_product_list_needs_filter_and_orders(api: Api) -> None:
    r = api.client.get(f"{ADMIN}/store-products")
    assert error_of(r) == (422, "VALIDATION_ERROR", [["query", "store_id"]])
    region = api.region()
    stores = [api.store(region["id"], name) for name in ("나 마트", "가 마트", "다 마트")]
    group = api.group()
    products = [
        api.ok_product(group["id"], name=name) for name in ("하 상품", "가 상품", "마 상품")
    ]
    for s in stores:
        for p in products:
            assert api.store_product(s["id"], p["id"]).status_code == 201
    by_store = walk(api.client, f"{ADMIN}/store-products", {"store_id": stores[0]["id"]})
    assert [i["product_name"] for i in by_store] == ["가 상품", "마 상품", "하 상품"]
    by_product = walk(api.client, f"{ADMIN}/store-products", {"product_id": products[0]["id"]})
    assert [i["store_name"] for i in by_product] == ["가 마트", "나 마트", "다 마트"]
    both = api.client.get(
        f"{ADMIN}/store-products",
        params={"store_id": stores[0]["id"], "product_id": products[0]["id"]},
    )
    assert [i["product_id"] for i in both.json()["items"]] == [products[0]["id"]]
    api.patch("store-products", by_store[0]["id"], {"active": False})
    off = api.client.get(
        f"{ADMIN}/store-products", params={"store_id": stores[0]["id"], "active": "false"}
    ).json()
    assert [i["id"] for i in off["items"]] == [by_store[0]["id"]]


def test_success_response_means_committed(api: Api, migration_connect: Connect) -> None:
    product = api.ok_product()
    with migration_connect() as conn:
        row = conn.execute(
            "select name from app.products where id = %s", (product["id"],)
        ).fetchone()
    assert row == ("신라면",)


def test_cursor_bound_holds_for_longest_product_names() -> None:
    # 한 글자 최대 6바이트(제어 문자 이스케이프, test_catalog_api.py가 전 문자로 확인)
    # x 정렬 키 최대 길이.
    # 상품 이름은 DB 정규형 제약으로 원문 200자, 마트·상품군 이름은 100자
    worst200 = "".join(chr(1) for _ in range(200))
    worst100 = worst200[:100]
    lengths = {
        kind: len(encode_cursor(kind, [name, uuid.uuid4()]))
        for kind, name in (
            ("admin-products", worst200),
            ("admin-store-products-by-store", worst200),
            ("admin-store-products-by-product", worst100),
            ("admin-product-groups", worst100),
        )
    }
    assert max(lengths.values()) <= CURSOR_MAX, lengths
    assert lengths["admin-store-products-by-store"] == 1714  # contract.md 4절의 최악값


# GTIN-8은 GTIN-14에서 000000 + 8자리이고, 첫 자리는 14자리 중 7번째다(0-index 6).
# 계약 보완 2 확인 요청
@pytest.mark.parametrize(
    ("ean8", "restricted"),
    [
        (with_check_digit("0234567"), True),
        (with_check_digit("2234567"), True),
        (with_check_digit("1234567"), False),
        (with_check_digit("3234567"), False),
        (with_check_digit("9234567"), False),
    ],
)
def test_gtin8_first_digit_and_same_gtin_in_longer_forms(
    api: Api, ean8: str, restricted: bool
) -> None:
    # 같은 GTIN을 12·13·14자리(앞 0 채움)로 써도 판정이 같다. 앞 6자리가 0인 GTIN-12/13/14는
    # GS1 정의상 GTIN-8과 같은 번호다
    # (GTIN-13의 GS1 Prefix 00000은 GTIN-8과 겹치지 않게 비워 둔 범위)
    assert is_restricted(ean8.zfill(14)) is restricted
    product = api.ok_product()
    for code in (ean8, ean8.zfill(12), ean8.zfill(13), ean8.zfill(14)):
        r = api.barcode(product["id"], code)
        if restricted:
            assert detail_types(r) == ["restricted_barcode"], code
        elif code == ean8:
            assert r.status_code == 201, r.text
        else:
            assert error_of(r)[:2] == (409, "CONFLICT"), code  # 같은 GTIN


def test_gtin8_rule_does_not_hit_other_leading_zero_numbers(api: Api) -> None:
    # 앞자리 0이 6개 미만이면 GTIN-8 규칙이 아니라 GTIN-13 접두 규칙으로 본다(000 접두는 허용)
    # 14자리로 채웠을 때 앞 0이 4개(13자리 원문)·5개(12자리 원문). 6개부터가 GTIN-8.
    # 회사 내부용 RCN-12 띠(U.P.C. Company Prefix 001000~007999) 밖의 값을 쓴다
    for code in (with_check_digit("000912345678"), with_check_digit("00012345678")):
        assert not is_restricted(code.zfill(14)), code
        assert api.barcode(api.ok_product()["id"], code).status_code == 201, code


# ══ 리뷰 수정 1차: 공백 유무·개수 무시 ══
# 사용자 결정 "띄어쓰기 차이는 같은 것"(codex S1-2·claude S1-1)

SPACING_PAIRS = [
    ({"name": "신라면 멀티팩"}, {"name": "신라면멀티팩"}),
    ({"name": "QA 신라면"}, {"name": "QA 신 라면"}),
    ({"brand": "농 심"}, {"brand": "농심"}),
    ({"origin": "국내 산"}, {"origin": "국내산"}),
    ({"attributes": {"grade": "1++"}}, {"attributes": {"grade": "1 + +"}}),
    ({"attributes": {"variety": "부 사"}}, {"attributes": {"variety": "부사"}}),
    # 분해형 자모 + 공백(리뷰 2차): 공백을 지운 뒤 다시 합성해야 같은 키가 된다
    ({"name": "신라면"}, {"name": SPACED_JAMO_SHIN}),
    ({"name": "신라면"}, {"name": jamo("신라면", " ")}),
    ({"brand": "농심"}, {"brand": jamo("농심", chr(0x3000))}),
    ({"origin": jamo("국내산")}, {"origin": "국내산"}),
    ({"attributes": {"variety": "부사"}}, {"attributes": {"variety": jamo("부사", " ")}}),
]


@pytest.mark.parametrize(("first", "second"), SPACING_PAIRS)
def test_spacing_difference_is_the_same_product_on_create(
    api: Api, first: dict[str, object], second: dict[str, object]
) -> None:
    group = api.group()
    base: dict[str, object] = {"product_type": "FRESH", "name": "상품"}
    api.ok_product(group["id"], **{**base, **first})
    r = api.product(group["id"], **{**base, **second})
    assert error_of(r) == (409, "CONFLICT", [["body", "name"]]), r.text


@pytest.mark.parametrize(
    ("existing", "renamed"),
    [
        ("신라면멀티팩", "신라면 멀티팩"),
        ("QA 신 라면", "QA신라면"),
        ("신라면", SPACED_JAMO_SHIN),
        (jamo("신라면", " "), "신라면"),
    ],
)
def test_spacing_difference_conflicts_on_rename_and_move(
    api: Api, existing: str, renamed: str
) -> None:
    category = api.category()
    group_a, group_b = api.group(category["id"], "a"), api.group(category["id"], "b")
    api.ok_product(group_a["id"], name=existing)
    other = api.ok_product(group_a["id"], name="다른 이름")
    assert error_of(api.patch("products", other["id"], {"name": renamed}))[0] == 409
    in_b = api.ok_product(group_b["id"], name=renamed)
    r = api.patch("products", in_b["id"], {"group_id": group_a["id"]})
    assert error_of(r) == (409, "CONFLICT", [["body", "name"]])


def test_spacing_difference_in_group_and_alias(api: Api) -> None:
    category = api.category()
    api.group(category["id"], name="돼지 고기")
    r = api.client.post(
        f"{ADMIN}/product-groups", json={"category_id": category["id"], "name": "돼지고기"}
    )
    assert error_of(r) == (409, "CONFLICT", [["body", "name"]])
    product = api.ok_product(name="신라면 블랙")
    url = f"{ADMIN}/products/{product['id']}/aliases"
    assert api.client.post(url, json={"alias": "블랙 신라면"}).status_code == 201
    assert error_of(api.client.post(url, json={"alias": "블랙신라면"}))[0] == 409
    assert error_of(api.client.post(url, json={"alias": "신라면블랙"}))[:2] == (
        422,
        "VALIDATION_ERROR",
    )


def test_search_ignores_spacing(api: Api) -> None:
    group = api.group()
    spaced = api.ok_product(group["id"], name="신라면 멀티팩", brand="농 심")
    joined = api.ok_product(group["id"], name="진라면멀티팩")
    for q, expected in (
        ("신라면멀티", [spaced["id"]]),
        ("신 라 면", [spaced["id"]]),
        ("라면 멀티", [spaced["id"], joined["id"]]),
        ("농심", [spaced["id"]]),
    ):
        items = walk(api.client, f"{ADMIN}/products", {"group_id": group["id"], "q": q})
        assert sorted(i["id"] for i in items) == sorted(expected), q


def test_db_keys_ignore_spacing(mdb: Conn) -> None:
    group = _group_row(mdb, "g")
    _insert_product(mdb, group, name="신라면 멀티팩", brand="농 심")
    with violates(mdb, "23505", "products_identity_key"):
        _insert_product(mdb, group, name="신라면멀티팩", brand="농심")
    row = mdb.execute(
        "select category_id from app.product_groups where id = %s", (group,)
    ).fetchone()
    assert row
    insert_group = "insert into app.product_groups (category_id, name) values (%s, %s)"
    mdb.execute(insert_group, (row[0], "돼지 고기"))
    with violates(mdb, "23505", "product_groups_category_id_name_key"):
        mdb.execute(insert_group, (row[0], "돼지고기"))


# ══ 리뷰 수정 1차: 회사 내부용 RCN-12 ══
# LAC·RZSC, GS1 General Specifications 26.0 §2.1.11.3 Figure 2-1(codex S1-1)

RCN12_REJECTED = [
    "001000000052",  # Figure 2-1 LAC 첫 값
    "007999000097",  # Figure 2-1 LAC 끝 값
    "001000001004",  # Figure 2-1 RZSC 첫 값
    "005000009992",  # Figure 2-1 RZSC 끝 값
    with_check_digit("00100012345"),  # U.P.C. Company Prefix 001000(경계)
    with_check_digit("00799912345"),  # 007999(경계)
    with_check_digit("00450067890"),
]
RCN12_ALLOWED = [
    "036000291452",  # 일반 회사 접두
    with_check_digit("00099912345"),  # 000999(경계 아래)
    with_check_digit("00800012345"),  # 008000(경계 위)
    with_check_digit("01234567890"),
]


@pytest.mark.parametrize("code", RCN12_REJECTED)
def test_company_internal_rcn12_rejected_in_every_length(api: Api, code: str) -> None:
    assert with_check_digit(code[:11]) == code  # 체크 숫자가 맞는 값
    product = api.ok_product()
    for form in (code, code.zfill(13), code.zfill(14)):
        r = api.barcode(product["id"], form)
        assert error_of(r) == (422, "VALIDATION_ERROR", [["body", "code"]]), form
        assert detail_types(r) == ["restricted_barcode"]
        lookup = api.client.get(f"{PUBLIC}/products/barcode/{form}")
        assert error_of(lookup) == (422, "VALIDATION_ERROR", [["path", "code"]]), form
        assert detail_types(lookup) == ["restricted_barcode"]


@pytest.mark.parametrize("code", RCN12_REJECTED[:2])
def test_db_rejects_company_internal_rcn12(api: Api, mdb: Conn, code: str) -> None:
    product = api.ok_product()
    with violates(mdb, "23514", "product_barcodes_not_restricted"):
        mdb.execute(
            "insert into app.product_barcodes (product_id, raw_code) values (%s, %s)",
            (product["id"], code),
        )


@pytest.mark.parametrize("code", RCN12_ALLOWED)
def test_regular_upc_still_accepted(api: Api, code: str) -> None:
    assert api.barcode(api.ok_product()["id"], code).status_code == 201, code


def test_python_and_db_agree_on_rcn12_band(mdb: Conn) -> None:
    samples = [with_check_digit(f"00{p:04d}" + "12345") for p in range(0, 10000, 7)]
    samples += [with_check_digit(f"00{p}" + "12345") for p in ("0999", "1000", "7999", "8000")]
    samples += [with_check_digit(f"10{p}" + "123456") for p in ("0999", "1000", "7999", "8000")]
    samples += RCN12_REJECTED + RCN12_ALLOWED
    rows = mdb.execute(
        "select x, app.gtin_is_restricted(app.normalize_gtin(x)) from unnest(%s::text[]) x",
        (samples,),
    ).fetchall()
    mismatched = [x for x, db_says in rows if is_restricted(str(x).zfill(14)) is not db_says]
    assert mismatched == []
    assert [is_restricted(c.zfill(14)) for c in RCN12_REJECTED] == [True] * len(RCN12_REJECTED)
    assert [is_restricted(c.zfill(14)) for c in RCN12_ALLOWED] == [False] * len(RCN12_ALLOWED)


# ══ 리뷰 수정 1차: 바코드 409 직후 충돌 행이 지워지는 경합(codex S2-2) ══


def test_barcode_conflict_row_deleted_before_lookup_retries_and_succeeds(
    api: Api, migration_connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.product import repository

    first, second = api.ok_product(name="A 상품"), api.ok_product(name="B 상품")
    barcode = api.barcode(first["id"], "8801043014809").json()
    original = repository.barcode_owner
    calls: list[str] = []

    def delete_then_lookup(conn: Any, gtin: str) -> Any:
        # UNIQUE 위반 직후 조회 지점에서 다른 요청의 DELETE가 커밋된 상황을 결정적으로 만든다
        calls.append(gtin)
        if len(calls) == 1:
            with migration_connect() as other:
                other.execute("delete from app.product_barcodes where id = %s", (barcode["id"],))
        return original(conn, gtin)

    monkeypatch.setattr(repository, "barcode_owner", delete_then_lookup)
    r = api.barcode(second["id"], "8801043014809")
    assert r.status_code == 201, r.text
    assert calls == ["08801043014809"]
    assert api.client.get(f"{PUBLIC}/products/barcode/8801043014809").json()["id"] == second["id"]


def test_barcode_conflict_that_keeps_vanishing_is_409_without_product_id(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.product import repository
    from app.modules.product.service import BARCODE_INSERT_ATTEMPTS

    first, second = api.ok_product(name="A 상품"), api.ok_product(name="B 상품")
    api.barcode(first["id"], "8801043014809")
    calls: list[str] = []

    def never_found(conn: Any, gtin: str) -> None:
        calls.append(gtin)

    monkeypatch.setattr(repository, "barcode_owner", never_found)
    r = api.barcode(second["id"], "8801043014809")
    assert error_of(r) == (409, "CONFLICT", [["body", "code"]])
    detail = r.json()["error"]["details"][0]
    assert detail["type"] == "conflict_retry" and "product_id" not in detail
    assert len(calls) == BARCODE_INSERT_ATTEMPTS == 3


# ══ 리뷰 수정 2차: 분해형 한글 + 공백(codex S1-2 재리뷰 1) ══


def test_spaced_jamo_group_and_alias_conflict(api: Api) -> None:
    category = api.category()
    api.group(category["id"], name="돼지고기")
    for name in (jamo("돼지고기", " "), jamo("돼") + " 지고기"):
        r = api.client.post(
            f"{ADMIN}/product-groups", json={"category_id": category["id"], "name": name}
        )
        assert error_of(r) == (409, "CONFLICT", [["body", "name"]]), name
    product = api.ok_product(name="신라면 블랙")
    url = f"{ADMIN}/products/{product['id']}/aliases"
    assert api.client.post(url, json={"alias": "블랙신라면"}).status_code == 201
    assert error_of(api.client.post(url, json={"alias": jamo("블랙", " ") + " 신라면"}))[0] == 409
    same_as_name = api.client.post(url, json={"alias": jamo("신라면", " ") + " 블랙"})
    assert error_of(same_as_name)[0] == 422
    assert detail_types(same_as_name) == ["same_as_name"]


def test_search_finds_composed_and_spaced_jamo_both_ways(api: Api) -> None:
    group = api.group()
    composed = api.ok_product(group["id"], name="신라면", brand="농심")
    decomposed = api.ok_product(group["id"], name=SPACED_JAMO_SHIN, brand="오뚜기")
    both = sorted([composed["id"], decomposed["id"]])
    for q in ("신라면", SPACED_JAMO_SHIN, jamo("신라", " "), "라면"):
        items = walk(api.client, f"{ADMIN}/products", {"group_id": group["id"], "q": q})
        assert sorted(i["id"] for i in items) == both, q


def test_db_unique_indexes_merge_spaced_jamo(mdb: Conn) -> None:
    group = _group_row(mdb, "g")
    _insert_product(mdb, group, name="신라면")
    with violates(mdb, "23505", "products_identity_key"):
        _insert_product(mdb, group, name=SPACED_JAMO_SHIN)
    found = mdb.execute("select id from app.products where group_id = %s", (group,)).fetchone()
    assert found
    product = found[0]
    row = mdb.execute(
        "select category_id from app.product_groups where id = %s", (group,)
    ).fetchone()
    assert row
    insert_group = "insert into app.product_groups (category_id, name) values (%s, %s)"
    mdb.execute(insert_group, (row[0], "돼지고기"))
    with violates(mdb, "23505", "product_groups_category_id_name_key"):
        mdb.execute(insert_group, (row[0], jamo("돼지고기", " ")))
    insert_alias = "insert into app.product_aliases (product_id, alias) values (%s, %s)"
    mdb.execute(insert_alias, (product, "블랙"))
    with violates(mdb, "23505", "product_aliases_product_id_alias_key"):
        mdb.execute(insert_alias, (product, jamo("블랙", " ")))


def _key_samples() -> list[tuple[str, str]]:
    """(원문, 같은 키여야 하는 변형) 쌍. 고정 시드로 매번 같은 값."""
    import random
    import unicodedata

    rng = random.Random(20261212)
    alphabet = (
        [chr(c) for c in range(0xAC00, 0xD7A4, 97)]  # 완성형 음절
        + [chr(c) for c in range(0x1100, 0x1113)]  # 초성
        + [chr(c) for c in range(0x1161, 0x1176)]  # 중성
        + [chr(c) for c in range(0x11A8, 0x11C3)]  # 종성
        + [chr(c) for c in range(0x3131, 0x318F)]  # 호환 자모(NFKC로 조합 자모가 된다)
        + [chr(c) for c in range(0xFF21, 0xFF3B)]  # 전각 대문자
        + [chr(c) for c in range(0xFF10, 0xFF1A)]  # 전각 숫자
        + list("AbcZ09+-é")
        + ["e" + chr(0x301), "A" + chr(0x30A), chr(0x2160), chr(0x2460), chr(0x212B)]
    )
    spaces = [" ", TAB, NBSP, IDEO_SPACE, chr(0x2003), chr(0x1C)]
    pairs: list[tuple[str, str]] = []
    for _ in range(400):
        s = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 8)))
        nfd = unicodedata.normalize("NFD", s)
        pairs.append((s, nfd))
        pairs.append((s, unicodedata.normalize("NFKC", s)))
        pairs.append((s, unicodedata.normalize("NFKD", s)))
        for base in (s, nfd):  # 임의 자리(자모 사이 포함)에 공백 삽입
            chars = list(base)
            for _ in range(rng.randint(1, 3)):
                chars.insert(rng.randint(0, len(chars)), rng.choice(spaces))
            pairs.append((s, "".join(chars)))
    return pairs


def test_product_text_key_is_stable_under_normalization_and_spacing(mdb: Conn) -> None:
    pairs = _key_samples()
    rows = mdb.execute(
        "select a, b from unnest(%s::text[], %s::text[]) as t(a, b)"
        " where app.product_text_key(a) is distinct from app.product_text_key(b)",
        ([a for a, _ in pairs], [b for _, b in pairs]),
    ).fetchall()
    assert [(ascii(a), ascii(b)) for a, b in rows] == []
    # 대표값: 완성형 = 분해형 = 공백 낀 분해형, 호환 자모는 조합 자모와 같다, 키는 NFKC 정규형
    checks = mdb.execute(
        "select app.product_text_key(%s) = app.product_text_key(%s),"
        " app.product_text_key(%s) = app.product_text_key(%s),"
        " app.product_text_key(%s) is nfkc normalized",
        ("신라면", SPACED_JAMO_SHIN, chr(0x3131), chr(0x1100), jamo("신라면", " ")),
    ).fetchone()
    assert checks == (True, True, True)
