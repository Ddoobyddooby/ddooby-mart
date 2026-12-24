"""지역·마트·카테고리 API를 실제 DB(API 실행 역할 로그인)로 확인 (T06).

- 관리자 인증은 의존성 재정의로 통과시킨다(인증 자체는 tests/test_admin_me.py·test_admin_auth.py)
- API가 커밋하므로 각 테스트는 고유 코드(`t06-<hex>`)로 만들고 끝에 자기 행을 지운다
- 공개 목록은 다른 탭·seed 데이터와 섞여 있으므로 "내 행이 있다/없다"로만 확인한다
"""

import base64
import json
import secrets
import threading
import unicodedata
import uuid
from collections.abc import Iterator
from contextlib import ExitStack
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from psycopg import sql
from pydantic import SecretStr

from app.core.config import Settings
from app.core.cursor import CURSOR_MAX, encode_cursor
from app.core.errors import AppError
from app.core.listing import page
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


def get_page(client: TestClient, url: str, limit: int, cursor: str | None) -> Response:
    """url의 조건(region 등)을 지키며 한 쪽을 읽는다. params를 넘기면 url의 쿼리는 버려진다."""
    path, _, query = url.partition("?")
    params: dict[str, str | int] = {**dict(parse_qsl(query)), "limit": limit}
    if cursor:
        params["cursor"] = cursor
    return client.get(path, params=params)


def all_pages(client: TestClient, url: str, limit: int) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    for _ in range(50):
        r = get_page(client, url, limit, cursor)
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
    """앱·클라이언트는 스레드 전에 만들고 준비 요청까지 보낸다. 스레드 예외는 본 테스트로 전달한다
    (Q01-F: 첫 요청의 라우트 준비가 쓰는 warnings.catch_warnings()가 스레드 안전하지 않음,
    tests/db/test_product_api.py 경합 테스트 설명)."""
    region = api.region()
    barrier = threading.Barrier(2, timeout=20)
    results: list[int] = []
    errors: list[BaseException] = []

    def create(client: TestClient) -> None:
        try:
            barrier.wait()
            r = client.post(f"{ADMIN}/stores", json={"region_id": region["id"], "name": "경합마트"})
            results.append(r.status_code)
        except BaseException as exc:  # 본 테스트로 전달한다
            errors.append(exc)
            barrier.abort()

    with ExitStack() as stack:
        clients = [stack.enter_context(make_client(api_login)) for _ in range(2)]
        for client in clients:  # 같은 경로의 첫 요청(본문 없음 → 422, DB 쓰기 없음)
            assert client.post(f"{ADMIN}/stores", json={}).status_code == 422
        threads = [threading.Thread(target=create, args=(c,)) for c in clients]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        assert not any(t.is_alive() for t in threads), "스레드가 끝나지 않음"
    if errors:
        raise errors[0]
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


def raw_cursor(payload: object) -> str:
    """서버 인코딩을 거치지 않은 커서(조작·이전 형식 재현용)."""
    data = json.dumps(payload, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


SOME_ID = str(uuid.uuid4())


@pytest.mark.parametrize(
    "cursor",
    [
        "not-a-cursor!",
        "e30",  # {}
        "abc" + chr(0) + "def",
        "A" * 1025,  # 길이 상한 초과
        raw_cursor([1, 2]),
        raw_cursor({"k": "stores"}),
        raw_cursor({"k": "admin-stores", "v": ["x", SOME_ID]}),  # 다른 목록
        raw_cursor({"k": "stores", "v": ["x"]}),  # 개수
        raw_cursor({"k": "stores", "v": [1, SOME_ID]}),  # 타입
        raw_cursor({"k": "stores", "v": ["x", "not-uuid"]}),
        raw_cursor({"k": "stores", "v": ["a" + chr(0) + "b", SOME_ID]}),  # NUL
        raw_cursor({"k": "stores", "v": ["x" * 301, SOME_ID]}),  # 문자열 길이
        raw_cursor({"k": "stores", "id": SOME_ID}),  # 이전(1차 수정) 형식
        raw_cursor({"k": "stores", "v": ["x", SOME_ID], "extra": 1}),
    ],
)
def test_broken_cursor_is_400(api: Api, cursor: str) -> None:
    r = api.client.get(f"{PUBLIC}/stores", params={"cursor": cursor})
    assert error_of(r)[:2] == (400, "BAD_REQUEST"), r.text


@pytest.mark.parametrize("order", [-1, 10000, 2**40, 2**70, True, 1.5, "1"])
def test_category_cursor_sort_order_out_of_range_is_400(api: Api, order: object) -> None:
    cursor = raw_cursor({"k": "admin-categories", "v": [order, "x", SOME_ID]})
    r = api.client.get(f"{ADMIN}/categories", params={"cursor": cursor})
    assert error_of(r)[:2] == (400, "BAD_REQUEST"), r.text


@pytest.mark.parametrize(
    ("url", "payload"),
    [
        (f"{PUBLIC}/stores", {"k": "stores", "v": ["a" + chr(0xD800) + "b", SOME_ID]}),
        (
            f"{ADMIN}/categories",
            {"k": "admin-categories", "v": [0, "a" + chr(0xDFFF), SOME_ID]},
        ),
    ],
)
def test_cursor_with_lone_surrogate_is_400(api: Api, url: str, payload: object) -> None:
    # json.dumps(ensure_ascii=True)가 짝 없는 서로게이트를 "\ud800" 이스케이프로 보낸다
    r = api.client.get(url, params={"cursor": raw_cursor(payload)})
    assert error_of(r)[:2] == (400, "BAD_REQUEST"), r.text


@pytest.mark.parametrize("url", [f"{ADMIN}/regions", f"{ADMIN}/categories"])
def test_admin_list_rejects_cursor_of_other_list(api: Api, url: str) -> None:
    other = encode_cursor("stores", ["x", uuid.uuid4()])
    assert error_of(api.client.get(url, params={"cursor": other}))[:2] == (400, "BAD_REQUEST")


# ══ 리뷰 1차 회귀 (codex S1-1·S1-2·S2-1·S3-1, claude S2-1·S2-2·S3-1·S3-5) ══


# ── 커밋은 응답 전에 끝난다 ──


@pytest.fixture
def injected_failures(migration_connect: Connect) -> Iterator[str]:
    """이 테스트만의 코드 접두어. 그 지역 INSERT는 커밋 때(deferred) 또는 문장 중에 실패한다."""
    tag = secrets.token_hex(4)
    fn = f"t06_fail_{tag}"
    ddl = [
        f"create function app.{fn}() returns trigger language plpgsql as $$"
        " begin raise exception 'injected' using errcode = 'query_canceled'; end $$",
        f"create constraint trigger {fn}_commit after insert on app.regions"
        f" deferrable initially deferred for each row"
        f" when (new.code like 't06-commitfail-{tag}%') execute function app.{fn}()",
        f"create trigger {fn}_query before insert on app.regions for each row"
        f" when (new.code like 't06-queryfail-{tag}%') execute function app.{fn}()",
    ]
    # 식별자·접두어는 이 테스트가 만든 16진수뿐이라 문자열 조립이 안전하다
    with migration_connect() as conn:
        for statement in ddl:
            conn.execute(sql.SQL(statement))  # pyright: ignore[reportArgumentType]
    try:
        yield tag
    finally:
        with migration_connect() as conn:
            for statement in (
                f"drop trigger {fn}_commit on app.regions",
                f"drop trigger {fn}_query on app.regions",
                f"drop function app.{fn}()",
            ):
                conn.execute(sql.SQL(statement))  # pyright: ignore[reportArgumentType]


def region_count(migration_connect: Connect, code: str) -> int:
    with migration_connect() as conn:
        row = conn.execute("select count(*) from app.regions where code = %s", (code,)).fetchone()
    assert row is not None
    return int(row[0])  # pyright: ignore[reportArgumentType]


@pytest.mark.parametrize("phase", ["commitfail", "queryfail"])
def test_failure_at_commit_or_query_is_503_and_nothing_saved(
    api: Api, migration_connect: Connect, injected_failures: str, phase: str
) -> None:
    code = f"t06-{phase}-{injected_failures}"
    r = api.client.post(f"{ADMIN}/regions", json={"code": code, "name": "실패 주입"})
    assert error_of(r)[:2] == (503, "DATABASE_UNAVAILABLE"), r.text
    assert region_count(migration_connect, code) == 0


def test_success_response_means_committed(api: Api, migration_connect: Connect) -> None:
    region = api.region()
    assert region_count(migration_connect, region["code"]) == 1  # 응답을 받은 시점에 이미 커밋
    assert api.patch("regions", region["id"], {"name": "바뀐 이름"}).status_code == 200
    with migration_connect() as conn:
        row = conn.execute("select name from app.regions where id = %s", (region["id"],)).fetchone()
    assert row == ("바뀐 이름",)


# ── 발급한 커서는 항상 다시 받는다 ──

FOUR_BYTE = "\U0001d4d0"  # MATHEMATICAL BOLD SCRIPT CAPITAL A, UTF-8 4바이트
ESCAPED = '"\\'  # JSON에서 각각 두 글자로 늘어나는 문자


def long_names(prefix: str, count: int) -> list[str]:
    return [(prefix * 100)[:99] + str(i) for i in range(count)]


@pytest.mark.parametrize("filler", [FOUR_BYTE, ESCAPED])
def test_cursor_from_longest_names_walks_every_list(api: Api, filler: str) -> None:
    region = api.region("a", name=long_names(filler, 1)[0])
    api.region("b", name=long_names(filler, 2)[1])
    names = long_names(filler, 3)
    for name in names:
        assert api.store(region["id"], name).status_code == 201
    for i, name in enumerate(names):
        r = api.category(f"c{i}", name=name, sort_order=9999)
        assert r.status_code == 201, r.text

    def walk(url: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(500):
            assert cursor is None or len(cursor) <= CURSOR_MAX
            r = get_page(api.client, url, 1, cursor)
            assert r.status_code == 200, r.text
            items += r.json()["items"]
            cursor = r.json()["next_cursor"]
            if cursor is None:
                return items
        raise AssertionError("끝나지 않음")

    public = walk(f"{PUBLIC}/stores?region={region['code']}")
    assert [s["name"] for s in public] == names
    admin = walk(f"{ADMIN}/stores?region_id={region['id']}")
    assert [s["name"] for s in admin] == names
    assert {region["id"]} <= {r["id"] for r in walk(f"{ADMIN}/regions")}
    mine = [c["name"] for c in walk(f"{ADMIN}/categories") if c["code"].startswith(api.code())]
    assert mine == names


CURSOR_KIND = {
    f"{PUBLIC}/stores": "stores",
    f"{ADMIN}/stores": "admin-stores",
    f"{ADMIN}/regions": "admin-regions",
    f"{ADMIN}/categories": "admin-categories",
}


@pytest.mark.parametrize("url", list(CURSOR_KIND))
def test_cursor_row_need_not_exist(api: Api, url: str) -> None:
    # 커서는 발급 시점의 정렬 키로 이어 간다. 가리킨 행이 없어도(삭제·다른 표 id) 400이 아니다
    region = api.region()
    keys: list[object] = ["", uuid.uuid4()]
    if url.endswith("categories"):
        keys = [0, "", uuid.uuid4()]
    params: dict[str, str] = {"cursor": encode_cursor(CURSOR_KIND[url], keys)}
    if url.endswith("stores"):
        api.store(region["id"], "남은 마트")
        # PUBLIC은 ADMIN의 앞부분이기도 하므로 ADMIN으로 가른다
        admin = url.startswith(ADMIN)
        params["region_id" if admin else "region"] = region["id"] if admin else region["code"]
    r = api.client.get(url, params=params)
    assert r.status_code == 200, r.text
    if url.endswith("stores"):
        assert [s["name"] for s in r.json()["items"]] == ["남은 마트"]


@pytest.mark.parametrize("scope", ["public", "admin"])
@pytest.mark.parametrize(("renamed", "expected_rest"), [("Zulu", ["Bravo", "Charlie"])])
def test_renaming_cursor_row_does_not_skip_unchanged_rows(
    api: Api, scope: str, renamed: str, expected_rest: list[str]
) -> None:
    region = api.region()
    ids = {
        name: api.store(region["id"], name).json()["id"] for name in ("Alpha", "Bravo", "Charlie")
    }
    if scope == "public":
        url, params = f"{PUBLIC}/stores", {"region": region["code"]}
    else:
        url, params = f"{ADMIN}/stores", {"region_id": region["id"]}
    first = api.client.get(url, params={**params, "limit": 1}).json()
    assert [s["name"] for s in first["items"]] == ["Alpha"]
    assert api.patch("stores", ids["Alpha"], {"name": renamed}).status_code == 200
    rest: list[str] = []
    cursor = first["next_cursor"]
    while cursor:
        page = api.client.get(url, params={**params, "limit": 1, "cursor": cursor}).json()
        rest += [s["name"] for s in page["items"]]
        cursor = page["next_cursor"]
    # 바뀌지 않은 행은 빠지지 않는다. 바뀐 행은 새 위치에서 다시 나올 수 있다(계약 4절)
    assert [n for n in rest if n != renamed] == expected_rest


def test_renaming_cursor_row_earlier_does_not_repeat_unchanged_rows(api: Api) -> None:
    region = api.region()
    ids = {
        name: api.store(region["id"], name).json()["id"] for name in ("Bravo", "Charlie", "Delta")
    }
    first = api.client.get(
        f"{ADMIN}/regions", params={"limit": 1}
    )  # 다른 목록과 무관함 확인용 호출
    assert first.status_code == 200
    params = {"region_id": region["id"]}
    page1 = api.client.get(f"{ADMIN}/stores", params={**params, "limit": 2}).json()
    assert [s["name"] for s in page1["items"]] == ["Bravo", "Charlie"]
    assert api.patch("stores", ids["Charlie"], {"name": "Aaa"}).status_code == 200
    page2 = api.client.get(
        f"{ADMIN}/stores", params={**params, "limit": 2, "cursor": page1["next_cursor"]}
    ).json()
    assert [s["name"] for s in page2["items"]] == ["Delta"]


# ── 이름·주소의 NUL·제어·서식 문자 ──


@pytest.mark.parametrize("bad", ["a\x00b", "a\x07b", "a\u200bb", "\ufeffa", "a\u200eb", "a\u202eb"])
def test_name_and_address_reject_control_and_format_chars(api: Api, bad: str) -> None:
    region = api.region()
    assert error_of(api.store(region["id"], bad))[:3] == (
        422,
        "VALIDATION_ERROR",
        [["body", "name"]],
    )
    assert error_of(api.store(region["id"], "정상", address=bad))[2] == [["body", "address"]]
    r = api.client.post(f"{ADMIN}/regions", json={"code": api.code("x"), "name": bad})
    assert error_of(r)[2] == [["body", "name"]]
    assert error_of(api.patch("regions", region["id"], {"name": bad}))[2] == [["body", "name"]]


def test_lone_surrogate_in_json_is_422(api: Api) -> None:
    # 짝 없는 서로게이트(Cs)는 UTF-8로 저장할 수 없다. JSON 이스케이프 그대로 보낸다
    region = api.region()
    for field_name in ("name", "address"):
        body = {"region_id": region["id"], "name": "ok", "address": "ok"}
        body[field_name] = "SURROGATE"
        raw = json.dumps(body).replace("SURROGATE", "a\\ud800b")
        r = api.client.post(
            f"{ADMIN}/stores", content=raw.encode(), headers={"Content-Type": "application/json"}
        )
        assert error_of(r)[:3] == (422, "VALIDATION_ERROR", [["body", field_name]]), r.text


# ── DB 이름 키: 공백·너비 차이 ──


@pytest.mark.parametrize(
    ("variant", "constraint"),
    [
        # 정규형인 변형: 고유 키(NFKC·lower)가 잡는다
        ("\uff31\uff21 Corner", "stores_region_name_key"),
        ("qa corner", "stores_region_name_key"),
        # 공백이 정리되지 않은 변형: 정규형 제약이 먼저 막는다(T06 리뷰 4차)
        ("\tQA Corner\n", "stores_name_canonical"),
        ("QA\u3000Corner", "stores_name_canonical"),
        ("QA\u00a0corner", "stores_name_canonical"),
        (" qa   corner ", "stores_name_canonical"),
    ],
)
def test_db_name_key_catches_variants_outside_api(mdb: Conn, variant: str, constraint: str) -> None:
    # API 정리를 거치지 않는 경로(소유자·이관)에서도 같은 지역 같은 이름은 막힌다
    row = mdb.execute(
        "insert into app.regions (code, name) values (%s, 'x') returning id",
        (f"t06-key-{secrets.token_hex(3)}",),
    ).fetchone()
    assert row
    mdb.execute("insert into app.stores (region_id, name) values (%s, 'QA Corner')", (row[0],))
    sqlstate = "23505" if constraint == "stores_region_name_key" else "23514"
    with violates(mdb, sqlstate, constraint):
        mdb.execute("insert into app.stores (region_id, name) values (%s, %s)", (row[0], variant))


def test_api_rejects_fullwidth_duplicate(api: Api) -> None:
    region = api.region()
    assert api.store(region["id"], "OO마트").status_code == 201
    assert error_of(api.store(region["id"], "\uff2f\uff2f마트"))[:2] == (409, "CONFLICT")


# ── 명시적 null의 위치 ──


@pytest.mark.parametrize(
    ("kind", "field_name"),
    [
        ("regions", "name"),
        ("regions", "active"),
        ("stores", "name"),
        ("stores", "active"),
        ("categories", "name"),
        ("categories", "base_quantity"),
        ("categories", "sort_order"),
        ("categories", "active"),
    ],
)
def test_null_on_non_nullable_field_points_at_field(api: Api, kind: str, field_name: str) -> None:
    region = api.region()
    target = {
        "regions": region,
        "stores": api.store(region["id"], "마트", address="주소").json(),
        "categories": api.category().json(),
    }[kind]
    r = api.patch(kind, target["id"], {field_name: None})
    assert error_of(r) == (422, "VALIDATION_ERROR", [["body", field_name]])


# ── 제약 이름 매핑이 실제 DB와 맞는다 ──


def test_integrity_rules_name_real_constraints(mdb: Conn) -> None:
    from app.db.integrity import RULES

    rows = mdb.execute(
        "select conname from pg_constraint where connamespace = 'app'::regnamespace"
        " union select indexname from pg_indexes where schemaname = 'app'"
        " union select tgname from pg_trigger t join pg_class c on c.oid = t.tgrelid"
        " where c.relnamespace = 'app'::regnamespace and not t.tgisinternal"
    ).fetchall()
    names = {str(r[0]) for r in rows}
    assert set(RULES) <= names, set(RULES) - names


# ══ 리뷰 수정 4차: DB도 API 정리 결과와 같은 정규형만 받는다 (codex S2-R3) ══

PY_SPACES = [chr(c) for c in range(0x110000) if chr(c).isspace()]  # Python의 공백(re `\s`) 집합
NOT_CANONICAL = [
    " " * 215 + "a" * 100,  # btrim하면 100자지만 원문은 315자
    "a" * 100 + " " * 714,
    " a",
    "a ",
    "a  b",
    *("a" + ch + "b" for ch in PY_SPACES if ch != " "),
]


def _insert_parent(mdb: Conn) -> object:
    row = mdb.execute(
        "insert into app.regions (code, name) values (%s, 'x') returning id",
        (f"t06-canon-{secrets.token_hex(3)}",),
    ).fetchone()
    assert row
    return row[0]


@pytest.mark.parametrize("name", NOT_CANONICAL)
def test_db_rejects_non_canonical_names(mdb: Conn, name: str) -> None:
    region_id = _insert_parent(mdb)
    with violates(mdb, "23514", "regions_name_canonical"):
        mdb.execute(
            "insert into app.regions (code, name) values (%s, %s)",
            (f"t06-canon-{secrets.token_hex(3)}", name),
        )
    with violates(mdb, "23514", "stores_name_canonical"):
        mdb.execute("insert into app.stores (region_id, name) values (%s, %s)", (region_id, name))
    with violates(mdb, "23514", "categories_name_canonical"):
        mdb.execute(
            "insert into app.categories (code, name, base_quantity, base_unit)"
            " values (%s, %s, 1, 'g')",
            (f"t06-canon-{secrets.token_hex(3)}", name),
        )
    with violates(mdb, "23514", "regions_name_canonical"):
        mdb.execute("update app.regions set name = %s where id = %s", (name, region_id))


@pytest.mark.parametrize(
    "address", [" a", "a ", "a" + chr(10), chr(0x3000) + "a", "a" + chr(0xA0), " " * 300 + "a"]
)
def test_db_rejects_non_canonical_address(mdb: Conn, address: str) -> None:
    region_id = _insert_parent(mdb)
    with violates(mdb, "23514", "stores_address_canonical"):
        mdb.execute(
            "insert into app.stores (region_id, name, address) values (%s, 'm', %s)",
            (region_id, address),
        )


def test_db_accepts_what_the_api_produces(mdb: Conn) -> None:
    # API 정리 결과(안쪽 공백 1칸, 주소 안쪽 연속 공백)와 API가 따로 거르는 제어 문자는 DB가 받는다
    region_id = _insert_parent(mdb)
    for name, address in (("a b", "가  나"), ("가" * 100, "a" * 300), ("a" + chr(1) + "b", None)):
        mdb.execute(
            "insert into app.stores (region_id, name, address) values (%s, %s, %s)",
            (region_id, name, address),
        )


def test_cursor_bound_holds_for_every_db_storable_character() -> None:
    # 이름 한 글자가 JSON(ensure_ascii=False)에서 차지하는 최대 바이트: 제어 문자 이스케이프 6바이트
    widest = max(
        len(json.dumps(chr(c), ensure_ascii=False).encode()) - 2
        for c in range(1, 0x110000)
        if not 0xD800 <= c <= 0xDFFF
    )
    assert widest == 6
    worst = "".join(chr(1) for _ in range(100))
    lengths = [
        len(encode_cursor(kind, [*prefix, worst, uuid.uuid4()]))
        for kind, prefix in (
            ("stores", []),
            ("admin-stores", []),
            ("admin-regions", []),
            ("admin-categories", [9999]),
        )
    ]
    assert max(lengths) <= CURSOR_MAX, lengths


def test_issuing_over_limit_cursor_is_logged_internal_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    row = {"id": uuid.uuid4(), "name": "x" * 2000}
    with pytest.raises(AppError) as caught, caplog.at_level("ERROR"):
        page([row, row], 1, "stores", lambda r: [r["name"], r["id"]])  # pyright: ignore[reportArgumentType]
    assert caught.value.status_code == 500
    assert any("cursor_over_limit" in rec.getMessage() for rec in caplog.records)
    assert all("x" * 50 not in rec.getMessage() for rec in caplog.records)  # 데이터는 로그에 없다


def test_cursor_walk_with_worst_db_storable_names(api: Api, migration_connect: Connect) -> None:
    # API는 제어 문자를 거르지만 DB 직접 입력은 받는다. 그래도 커서는 상한 안이고 다시 받아들여진다
    region = api.region()
    names = ["".join(chr(1) for _ in range(99)) + str(i) for i in range(3)]
    with migration_connect() as conn:
        conn.execute("update app.regions set name = %s where id = %s", (names[0], region["id"]))
        for i, name in enumerate(names):
            conn.execute(
                "insert into app.stores (region_id, name) values (%s, %s)", (region["id"], name)
            )
            row = conn.execute(
                "insert into app.categories (code, name, base_quantity, base_unit, sort_order)"
                " values (%s, %s, 1, 'g', 9999) returning id",
                (api.code(f"w{i}"), name),
            ).fetchone()
            assert row
            api.categories.append(str(row[0]))

    def walk(url: str, params: dict[str, str]) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(500):
            query: dict[str, str | int] = {**params, "limit": 1}
            if cursor:
                assert len(cursor) <= CURSOR_MAX
                query["cursor"] = cursor
            r = api.client.get(url, params=query)
            assert r.status_code == 200, r.text
            items += r.json()["items"]
            cursor = r.json()["next_cursor"]
            if cursor is None:
                return items
        raise AssertionError("끝나지 않음")

    assert [s["name"] for s in walk(f"{PUBLIC}/stores", {"region": region["code"]})] == names
    assert [s["name"] for s in walk(f"{ADMIN}/stores", {"region_id": region["id"]})] == names
    assert region["id"] in {r["id"] for r in walk(f"{ADMIN}/regions", {})}
    mine = [c["name"] for c in walk(f"{ADMIN}/categories", {}) if c["code"].startswith(api.code())]
    assert mine == names
