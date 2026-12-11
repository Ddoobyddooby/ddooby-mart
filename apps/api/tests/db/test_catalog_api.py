"""지역·마트·카테고리 API를 실제 DB(API 실행 역할 로그인)로 확인 (T06).

- 관리자 인증은 의존성 재정의로 통과시킨다(인증 자체는 tests/test_admin_me.py·test_admin_auth.py)
- API가 커밋하므로 각 테스트는 고유 코드(`t06-<hex>`)로 만들고 끝에 자기 행을 지운다
- 공개 목록은 다른 탭·seed 데이터와 섞여 있으므로 "내 행이 있다/없다"로만 확인한다
"""

import secrets
import threading
import unicodedata
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import SecretStr

from app.core.config import Settings
from app.core.cursor import encode_cursor
from app.main import create_app
from app.modules.admin.dependencies import require_admin
from app.modules.admin.repository import AdminUser
from tests.db.conftest import ApiLogin, Connect
from tests.db.helpers import INTEGRITY, Conn, violates

ADMIN = "/api/v1/admin"
PUBLIC = "/api/v1"


@dataclass
class Api:
    client: TestClient
    tag: str = field(default_factory=lambda: secrets.token_hex(4))
    regions: list[str] = field(default_factory=list[str])
    categories: list[str] = field(default_factory=list[str])

    def code(self, suffix: str = "") -> str:
        return f"t06-{self.tag}{suffix}"

    def region(self, suffix: str = "", name: str | None = None) -> dict[str, Any]:
        r = self.client.post(
            f"{ADMIN}/regions", json={"code": self.code(suffix), "name": name or f"지역{suffix}"}
        )
        assert r.status_code == 201, r.text
        body: dict[str, Any] = r.json()
        self.regions.append(body["id"])
        return body

    def store(self, region_id: str, name: str, **extra: object) -> Response:
        return self.client.post(
            f"{ADMIN}/stores", json={"region_id": region_id, "name": name, **extra}
        )

    def category(self, suffix: str = "", **overrides: object) -> Response:
        payload: dict[str, object] = {
            "code": self.code(suffix),
            "name": f"카테고리{suffix}",
            "base_quantity": "100",
            "base_unit": "g",
        }
        payload.update(overrides)
        r = self.client.post(f"{ADMIN}/categories", json=payload)
        if r.status_code == 201:
            self.categories.append(r.json()["id"])
        return r

    def patch(self, kind: str, item_id: str, body: dict[str, object]) -> Response:
        return self.client.patch(f"{ADMIN}/{kind}/{item_id}", json=body)


def make_client(api_login: ApiLogin) -> TestClient:
    settings = Settings.model_validate(
        {"database_url": SecretStr(api_login.url), "cors_allowed_origins": ""}
    )
    app = create_app(settings)
    app.dependency_overrides[require_admin] = lambda: AdminUser(uuid.uuid4(), "테스트")
    return TestClient(app)


@pytest.fixture
def api(api_login: ApiLogin, migration_connect: Connect) -> Iterator[Api]:
    with make_client(api_login) as client:
        created = Api(client)
        try:
            yield created
        finally:
            with migration_connect() as conn:
                conn.execute("delete from app.stores where region_id = any(%s)", (created.regions,))
                conn.execute("delete from app.regions where id = any(%s)", (created.regions,))
                conn.execute("delete from app.categories where id = any(%s)", (created.categories,))


def error_of(r: Response) -> tuple[int, str, list[Any]]:
    body = r.json()["error"]
    return r.status_code, body["code"], [d["loc"] for d in body["details"]]


def codes(r: Response) -> set[str]:
    assert r.status_code == 200, r.text
    return {item["code"] for item in r.json()["items"]}


def all_pages(client: TestClient, url: str, limit: int) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    for _ in range(50):
        params: dict[str, str | int] = {"limit": limit}
        if cursor:
            params["cursor"] = cursor
        r = client.get(url, params=params)
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["items"]) <= limit
        items += body["items"]
        cursor = body["next_cursor"]
        if cursor is None:
            return items
    raise AssertionError("커서가 끝나지 않는다")


# ── 공개 목록: 활성만 ──


def test_public_regions_hide_inactive(api: Api) -> None:
    active, inactive = api.region("a"), api.region("b")
    assert api.patch("regions", inactive["id"], {"active": False}).status_code == 200
    listed = codes(api.client.get(f"{PUBLIC}/regions"))
    assert active["code"] in listed and inactive["code"] not in listed
    assert api.client.get(f"{PUBLIC}/regions").json()["next_cursor"] is None
    assert api.patch("regions", inactive["id"], {"active": True}).status_code == 200
    assert inactive["code"] in codes(api.client.get(f"{PUBLIC}/regions"))


def test_public_stores_hide_inactive_store_and_inactive_region(api: Api) -> None:
    shown_region, hidden_region = api.region("a"), api.region("b")
    shown = api.store(shown_region["id"], "보이는 마트").json()
    off = api.store(shown_region["id"], "비활성 마트").json()
    in_hidden_region = api.store(hidden_region["id"], "숨은 지역 마트").json()
    api.patch("stores", off["id"], {"active": False})
    api.patch("regions", hidden_region["id"], {"active": False})

    listed = api.client.get(f"{PUBLIC}/stores", params={"region": shown_region["code"]}).json()
    assert [s["id"] for s in listed["items"]] == [shown["id"]]
    assert listed["items"][0] == {
        "id": shown["id"],
        "region_code": shown_region["code"],
        "name": "보이는 마트",
        "address": None,
    }
    assert (
        api.client.get(f"{PUBLIC}/stores", params={"region": hidden_region["code"]}).json()["items"]
        == []
    )
    everything = {s["id"] for s in all_pages(api.client, f"{PUBLIC}/stores", 100)}
    assert shown["id"] in everything
    assert off["id"] not in everything and in_hidden_region["id"] not in everything

    assert api.client.get(f"{PUBLIC}/stores/{shown['id']}").status_code == 200
    for hidden in (off, in_hidden_region):
        r = api.client.get(f"{PUBLIC}/stores/{hidden['id']}")
        assert error_of(r)[:2] == (404, "NOT_FOUND")
    assert api.client.get(f"{PUBLIC}/stores/{uuid.uuid4()}").status_code == 404

    # 재활성화하면 다시 보인다
    api.patch("stores", off["id"], {"active": True})
    api.patch("regions", hidden_region["id"], {"active": True})
    assert api.client.get(f"{PUBLIC}/stores/{off['id']}").status_code == 200
    assert api.client.get(f"{PUBLIC}/stores/{in_hidden_region['id']}").status_code == 200


def test_public_categories_hide_inactive_and_sort(api: Api) -> None:
    late = api.category("z", sort_order=9999, name="가 마지막").json()
    first = api.category("a", sort_order=0, name="하 처음").json()
    off = api.category("x", sort_order=5).json()
    api.patch("categories", off["id"], {"active": False})
    items = api.client.get(f"{PUBLIC}/categories").json()["items"]
    mine = [c["code"] for c in items if c["code"].startswith(api.code())]
    assert mine == [first["code"], late["code"]]  # sort_order 먼저, 이름은 그다음
    keys = [(c["sort_order"], c["name"]) for c in items]
    assert keys == sorted(keys)
    assert set(items[0]) == {"id", "code", "name", "base_quantity", "base_unit", "sort_order"}


# ── 마트 이름 중복 ──


@pytest.mark.parametrize(
    "variant",
    [
        "Fresh Mart 1호점",
        "  fresh   MART 1호점 ",
        "FRESH\tmart\n1호점",
        unicodedata.normalize("NFD", "Fresh Mart 1호점"),
    ],
)
def test_duplicate_store_name_in_same_region_conflicts(api: Api, variant: str) -> None:
    region = api.region()
    assert api.store(region["id"], "Fresh Mart 1호점").status_code == 201
    assert error_of(api.store(region["id"], variant)) == (409, "CONFLICT", [["body", "name"]])


def test_inactive_store_name_still_reserved_and_other_region_allowed(api: Api) -> None:
    a, b = api.region("a"), api.region("b")
    first = api.store(a["id"], "다산마트").json()
    api.patch("stores", first["id"], {"active": False})
    assert error_of(api.store(a["id"], "다산마트"))[:2] == (409, "CONFLICT")
    assert api.store(b["id"], "다산마트").status_code == 201
    # 이름을 바꿔 다른 마트와 겹치게 해도 409
    other = api.store(a["id"], "다른마트").json()
    assert error_of(api.patch("stores", other["id"], {"name": " 다산마트 "}))[:2] == (
        409,
        "CONFLICT",
    )


def test_store_name_is_cleaned_before_save(api: Api) -> None:
    region = api.region()
    r = api.store(region["id"], "  다산   OO마트\t2호점 ", address="  남양주시 다산동 1  ")
    assert r.status_code == 201
    assert (r.json()["name"], r.json()["address"]) == ("다산 OO마트 2호점", "남양주시 다산동 1")


def test_concurrent_duplicate_store_creation_one_wins(api: Api, api_login: ApiLogin) -> None:
    region = api.region()
    barrier = threading.Barrier(2)
    results: list[int] = []

    def create() -> None:
        with make_client(api_login) as client:
            barrier.wait()
            r = client.post(f"{ADMIN}/stores", json={"region_id": region["id"], "name": "경합마트"})
            results.append(r.status_code)

    threads = [threading.Thread(target=create) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    assert sorted(results) == [201, 409]


# ── 마트 생성·수정 규칙 ──


def test_store_requires_existing_active_region(api: Api) -> None:
    region = api.region()
    api.patch("regions", region["id"], {"active": False})
    for region_id in (region["id"], str(uuid.uuid4())):
        assert error_of(api.store(region_id, "마트")) == (
            422,
            "VALIDATION_ERROR",
            [["body", "region_id"]],
        )


def test_store_fields_and_address_rules(api: Api) -> None:
    region = api.region()
    r = api.store(region["id"], "주소 없는 마트")
    assert r.status_code == 201
    store = r.json()
    assert set(store) == {
        "id",
        "region_id",
        "region_code",
        "name",
        "address",
        "active",
        "created_at",
        "updated_at",
    }
    assert (store["address"], store["region_code"], store["active"]) == (
        None,
        region["code"],
        True,
    )
    updated = api.patch("stores", store["id"], {"address": "다산동 2"}).json()
    assert updated["address"] == "다산동 2"
    assert api.patch("stores", store["id"], {"address": None}).json()["address"] is None
    assert error_of(api.patch("stores", store["id"], {"address": "   "}))[2] == [
        ["body", "address"]
    ]
    assert error_of(api.store(region["id"], "빈 주소", address=""))[2] == [["body", "address"]]
    assert error_of(api.store(region["id"], "   "))[2] == [["body", "name"]]
    assert error_of(api.store(region["id"], "가" * 101))[2] == [["body", "name"]]


@pytest.mark.parametrize(
    ("kind", "body"),
    [
        ("regions", {"code": "t06-other"}),
        ("regions", {"name": None}),
        ("regions", {"active": "false"}),
        ("regions", {"active": None}),
        ("stores", {"region_id": "00000000-0000-0000-0000-000000000000"}),
        ("stores", {"name": None}),
        ("categories", {"code": "t06-other"}),
        ("categories", {"base_unit": "mL"}),
        ("categories", {"base_quantity": None}),
    ],
)
def test_patch_rejects_immutable_or_null_fields(
    api: Api, kind: str, body: dict[str, object]
) -> None:
    region = api.region()
    target = {
        "regions": region,
        "stores": api.store(region["id"], "마트").json(),
        "categories": api.category().json(),
    }[kind]
    r = api.patch(kind, target["id"], body)
    assert error_of(r)[:2] == (422, "VALIDATION_ERROR")


def test_owner_cannot_change_identifiers(mdb: Conn) -> None:
    # API 밖(소유자 연결)에서도 지역 코드·마트 지역·카테고리 코드/단위는 바뀌지 않는다
    region = mdb.execute(
        "insert into app.regions (code, name) values ('t06-owner', 'x') returning id"
    ).fetchone()
    other = mdb.execute(
        "insert into app.regions (code, name) values ('t06-owner2', 'x') returning id"
    ).fetchone()
    assert region and other
    store = mdb.execute(
        "insert into app.stores (region_id, name) values (%s, 'x') returning id", (region[0],)
    ).fetchone()
    category = mdb.execute(
        "insert into app.categories (code, name, base_quantity, base_unit)"
        " values ('t06-owner', 'x', 1, 'g') returning id"
    ).fetchone()
    assert store and category
    with violates(mdb, INTEGRITY, "regions_immutable_columns"):
        mdb.execute("update app.regions set code = 't06-renamed' where id = %s", (region[0],))
    with violates(mdb, INTEGRITY, "stores_immutable_columns"):
        mdb.execute("update app.stores set region_id = %s where id = %s", (other[0], store[0]))
    for column, value in [("code", "t06-renamed"), ("base_unit", "ea")]:
        with violates(mdb, INTEGRITY, "categories_immutable_columns"):
            mdb.execute(
                f"update app.categories set {column} = %s where id = %s",  # pyright: ignore[reportArgumentType]
                (value, category[0]),
            )


def test_patch_unknown_id_is_404(api: Api) -> None:
    for kind in ("regions", "stores", "categories"):
        r = api.patch(kind, str(uuid.uuid4()), {"active": False})
        assert error_of(r)[:2] == (404, "NOT_FOUND")


def test_empty_patch_returns_current(api: Api) -> None:
    region = api.region()
    r = api.patch("regions", region["id"], {})
    assert r.status_code == 200 and r.json()["name"] == region["name"]


# ── 지역·카테고리 코드 ──


def test_duplicate_codes_conflict(api: Api) -> None:
    region = api.region()
    r = api.client.post(f"{ADMIN}/regions", json={"code": region["code"], "name": "다른 이름"})
    assert error_of(r) == (409, "CONFLICT", [["body", "code"]])
    assert api.category("c").status_code == 201
    assert error_of(api.category("c")) == (409, "CONFLICT", [["body", "code"]])


@pytest.mark.parametrize("code", ["UPPER", "-lead", "has space", "한글", "a" * 65, ""])
def test_invalid_region_code(api: Api, code: str) -> None:
    r = api.client.post(f"{ADMIN}/regions", json={"code": code, "name": "x"})
    assert error_of(r) == (422, "VALIDATION_ERROR", [["body", "code"]])


@pytest.mark.parametrize(
    ("given", "shown"), [("100", "100"), ("100.500", "100.5"), ("0.5", "0.5"), ("1", "1")]
)
def test_base_quantity_is_normalized(api: Api, given: str, shown: str) -> None:
    r = api.category(base_quantity=given)
    assert r.status_code == 201, r.text
    assert r.json()["base_quantity"] == shown


@pytest.mark.parametrize(
    "value", ["0", "0.000", "-1", "1.2345", "1234567890", "1e3", " 1", "", 100, 1.5, None]
)
def test_invalid_base_quantity(api: Api, value: object) -> None:
    assert error_of(api.category(base_quantity=value))[:2] == (422, "VALIDATION_ERROR")


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("sort_order", 10000),
        ("sort_order", -1),
        ("sort_order", "5"),
        ("sort_order", True),
        ("base_unit", "kg"),
        ("base_unit", "G"),
    ],
)
def test_invalid_category_fields(api: Api, field_name: str, value: object) -> None:
    overrides: dict[str, object] = {field_name: value}
    r = api.category("", **overrides)
    assert error_of(r) == (422, "VALIDATION_ERROR", [["body", field_name]])


def test_category_patch_allows_quantity_and_order(api: Api) -> None:
    category = api.category(base_quantity="100").json()
    r = api.patch("categories", category["id"], {"base_quantity": "1000", "sort_order": 3})
    assert r.status_code == 200
    assert (r.json()["base_quantity"], r.json()["sort_order"], r.json()["base_unit"]) == (
        "1000",
        3,
        "g",
    )


# ── 관리자 목록과 커서 ──


def test_admin_lists_filter_and_include_inactive(api: Api) -> None:
    a, b = api.region("a"), api.region("b")
    s1 = api.store(a["id"], "가 마트").json()
    s2 = api.store(a["id"], "나 마트").json()
    api.store(b["id"], "다른 지역 마트")
    api.patch("stores", s2["id"], {"active": False})
    url = f"{ADMIN}/stores"
    in_a = api.client.get(url, params={"region_id": a["id"]}).json()["items"]
    assert [s["id"] for s in in_a] == [s1["id"], s2["id"]]
    only_active = api.client.get(url, params={"region_id": a["id"], "active": "true"}).json()
    assert [s["id"] for s in only_active["items"]] == [s1["id"]]
    only_off = api.client.get(url, params={"region_id": a["id"], "active": "false"}).json()
    assert [s["id"] for s in only_off["items"]] == [s2["id"]]
    assert api.client.get(url, params={"active": "maybe"}).status_code == 422

    api.patch("regions", b["id"], {"active": False})
    regions = all_pages(api.client, f"{ADMIN}/regions", 100)
    assert {a["id"], b["id"]} <= {r["id"] for r in regions}
    off_regions = api.client.get(f"{ADMIN}/regions", params={"active": "false"}).json()["items"]
    assert b["id"] in {r["id"] for r in off_regions}
    assert a["id"] not in {r["id"] for r in off_regions}


def test_store_cursor_walks_every_row_once(api: Api) -> None:
    region = api.region()
    names = [f"마트 {i:02d}" for i in range(7)]
    for name in reversed(names):
        assert api.store(region["id"], name).status_code == 201
    for limit in (1, 2, 3, 7, 8):
        url = f"{ADMIN}/stores?region_id={region['id']}"
        got = [s["name"] for s in all_pages(api.client, url, limit)]
        assert got == names, limit
        public = f"{PUBLIC}/stores?region={region['code']}"
        assert [s["name"] for s in all_pages(api.client, public, limit)] == names


def test_last_page_and_empty_list_have_no_cursor(api: Api) -> None:
    region = api.region()
    empty = api.client.get(f"{PUBLIC}/stores", params={"region": region["code"]}).json()
    assert empty == {"items": [], "next_cursor": None}
    for i in range(2):
        api.store(region["id"], f"마트{i}")
    exact = api.client.get(f"{PUBLIC}/stores", params={"region": region["code"], "limit": 2})
    assert exact.json()["next_cursor"] is None


def test_category_cursor_walks_in_order(api: Api) -> None:
    for i, order in enumerate([5, 1, 5, 3]):
        assert api.category(f"{i}", sort_order=order, name=f"이름{i}").status_code == 201
    mine = [
        c
        for c in all_pages(api.client, f"{ADMIN}/categories", 2)
        if c["code"].startswith(api.code())
    ]
    assert [(c["sort_order"], c["name"]) for c in mine] == [
        (1, "이름1"),
        (3, "이름3"),
        (5, "이름0"),
        (5, "이름2"),
    ]


@pytest.mark.parametrize(
    "cursor",
    [
        "not-a-cursor!",
        "e30",  # {}
        encode_cursor("admin-stores", ["x", str(uuid.uuid4())]),  # 다른 목록의 커서
        encode_cursor("stores", ["x"]),  # 개수가 다름
        encode_cursor("stores", [1, str(uuid.uuid4())]),  # 타입이 다름
        encode_cursor("stores", ["x", "not-uuid"]),
    ],
)
def test_broken_cursor_is_400(api: Api, cursor: str) -> None:
    r = api.client.get(f"{PUBLIC}/stores", params={"cursor": cursor})
    assert error_of(r)[:2] == (400, "BAD_REQUEST")


@pytest.mark.parametrize("url", [f"{ADMIN}/regions", f"{ADMIN}/categories"])
def test_admin_list_rejects_cursor_of_other_list(api: Api, url: str) -> None:
    other = encode_cursor("stores", ["x", str(uuid.uuid4())])
    assert error_of(api.client.get(url, params={"cursor": other}))[:2] == (400, "BAD_REQUEST")
