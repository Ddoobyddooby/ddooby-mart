"""T08 가격 입력·이력 API (출처·행사·가격·정정·철회·기간 확정).

실제 API 실행 역할로 로그인하고, 관리자 인증만 테스트 관리자(admin_users 행이 있는 사용자)로 바꾼다.
시각 기준 값은 테스트 실행 시점에 계산한다(수집 시점 계산 금지, T07 수정 4차).
"""

import json
import secrets
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from psycopg import sql
from pydantic import BaseModel, SecretStr

from app.core.config import Settings
from app.core.errors import ErrorResponse
from app.main import create_app
from app.modules.admin.dependencies import require_admin
from app.modules.admin.repository import AdminUser
from app.modules.price.schemas import PriceAdmin
from app.modules.promotion.schemas import PeriodConfirmed
from tests.db.conftest import ApiLogin, Connect
from tests.db.test_product_api import cleanup as catalog_cleanup

ADMIN = "/api/v1/admin"
KST = timezone(timedelta(hours=9))


def now_kst() -> datetime:
    return datetime.now(KST)


def iso(value: datetime) -> str:
    return value.isoformat()


@pytest.fixture(scope="session")
def price_admin(migration_connect: Connect) -> Iterator[uuid.UUID]:
    """가격 기록의 created_by가 될 관리자(auth.users + admin_users). Auth 사용자 id를 준다."""
    user_id = uuid.uuid4()
    with migration_connect() as conn:
        conn.execute(
            "insert into auth.users (id, aud, role, email) values (%s, 'authenticated',"
            " 'authenticated', %s)",
            (user_id, f"t08-{user_id.hex[:12]}@example.invalid"),
        )
        conn.execute(
            "insert into app.admin_users (user_id, display_name) values (%s, '가격 담당')",
            (user_id,),
        )
    try:
        yield user_id
    finally:
        with migration_connect() as conn:
            conn.execute(
                "delete from app.price_sources where created_by in"
                " (select id from app.admin_users where user_id = %s)",
                (user_id,),
            )
            conn.execute("delete from app.admin_users where user_id = %s", (user_id,))
            conn.execute("delete from auth.users where id = %s", (user_id,))


def client_for(api_login: ApiLogin, user_id: uuid.UUID) -> TestClient:
    settings = Settings.model_validate(
        {"database_url": SecretStr(api_login.url), "cors_allowed_origins": ""}
    )
    app = create_app(settings)
    app.dependency_overrides[require_admin] = lambda: AdminUser(user_id, "가격 담당")
    return TestClient(app)


@dataclass
class World:
    """지역 → 마트 → 카테고리(g) → 상품군 → 상품(120 g) → 마트별 상품."""

    region: str
    store: str
    category: str
    group: str
    product: str
    sp: str
    source: str  # 같은 마트 전단지


@dataclass
class Api:
    client: TestClient
    tag: str = field(default_factory=lambda: secrets.token_hex(4))
    categories: list[str] = field(default_factory=list[str])
    regions: list[str] = field(default_factory=list[str])
    seq: int = 0

    def code(self) -> str:
        self.seq += 1
        return f"t08-{self.tag}-{self.seq}"

    def ok(self, r: Response, status: int = 201) -> dict[str, Any]:
        assert r.status_code == status, r.text
        body: dict[str, Any] = r.json()
        return body

    def post(self, path: str, body: dict[str, Any]) -> Response:
        return self.client.post(f"{ADMIN}/{path}", json=body)

    def region(self) -> str:
        r = self.ok(self.post("regions", {"code": self.code(), "name": "지역"}))
        self.regions.append(r["id"])
        return str(r["id"])

    def store(self, region: str | None = None) -> str:
        body = {"region_id": region or self.region(), "name": f"마트 {self.code()}"}
        return str(self.ok(self.post("stores", body))["id"])

    def category(self, base_unit: str = "g") -> str:
        body = {
            "code": self.code(),
            "name": "카테고리",
            "base_quantity": "100",
            "base_unit": base_unit,
        }
        r = self.ok(self.post("categories", body))
        self.categories.append(r["id"])
        return str(r["id"])

    def group(self, category: str | None = None) -> str:
        body = {"category_id": category or self.category(), "name": f"상품군 {self.code()}"}
        return str(self.ok(self.post("product-groups", body))["id"])

    def product(self, group: str | None = None, **overrides: object) -> str:
        body: dict[str, Any] = {
            "group_id": group or self.group(),
            "product_type": "STANDARD",
            "name": f"상품 {self.code()}",
            "quantity": "120",
            "quantity_unit": "g",
        }
        body.update(overrides)
        return str(self.ok(self.post("products", body))["id"])

    def sp(self, store: str, product: str) -> str:
        r = self.post("store-products", {"store_id": store, "product_id": product})
        return str(self.ok(r)["id"])

    def source(self, store: str | None, source_type: str = "FLYER", label: str = "전단지") -> str:
        body: dict[str, Any] = {"source_type": source_type, "label": label}
        if store is not None:
            body["store_id"] = store
        return str(self.ok(self.post("price-sources", body))["id"])

    def world(self) -> World:
        region = self.region()
        store = self.store(region)
        category = self.category()
        group = self.group(category)
        product = self.product(group)
        return World(
            region, store, category, group, product, self.sp(store, product), self.source(store)
        )

    def promotion(self, w: World, **extra: object) -> dict[str, Any]:
        body: dict[str, Any] = {"store_id": w.store, "source_id": w.source, "title": "주말 특가"}
        body.update(extra)
        return self.ok(self.post("promotions", body))

    def price_body(self, w: World, **overrides: object) -> dict[str, Any]:
        body: dict[str, Any] = {
            "store_product_id": w.sp,
            "price_type": "REGULAR",
            "sale_price": "1290",
            "source_id": w.source,
            "observed_at": iso(now_kst() - timedelta(hours=1)),
            "idempotency_key": f"t08:{uuid.uuid4().hex}",
        }
        body.update(overrides)
        return {k: v for k, v in body.items() if v is not None}

    def price(self, w: World, **overrides: object) -> Response:
        return self.post("prices", self.price_body(w, **overrides))

    def ok_price(self, w: World, **overrides: object) -> dict[str, Any]:
        return self.ok(self.price(w, **overrides))

    def correct(self, price_id: str, body: dict[str, Any]) -> Response:
        body = {k: v for k, v in body.items() if k != "store_product_id"}
        body["idempotency_key"] = f"t08c:{uuid.uuid4().hex}"
        return self.post(f"prices/{price_id}/correct", body)

    def revoke(self, price_id: str, reason: object = "오입력") -> Response:
        return self.post(f"prices/{price_id}/revoke", {"reason": reason})

    def patch(self, kind: str, item: str, body: dict[str, Any]) -> Response:
        return self.client.patch(f"{ADMIN}/{kind}/{item}", json=body)


def price_cleanup(conn: psycopg.Connection[tuple[object, ...]], regions: list[str]) -> None:
    stores = "select id from app.stores where region_id = any(%(r)s)"
    params = {"r": regions}
    while True:  # 정정 체인은 RESTRICT라 끝부터
        cur = conn.execute(
            f"delete from app.price_records p where p.store_id in ({stores}) and not exists"
            " (select 1 from app.price_records c where c.supersedes_id = p.id)",
            params,
        )
        if cur.rowcount == 0:
            break
    while True:  # 행사 대체도 끝부터
        cur = conn.execute(
            f"delete from app.promotions p where p.store_id in ({stores}) and not exists"
            " (select 1 from app.promotions c where c.replaces_id = p.id)",
            params,
        )
        if cur.rowcount == 0:
            break
    conn.execute(f"delete from app.price_sources where store_id in ({stores})", params)


@pytest.fixture
def api(api_login: ApiLogin, migration_connect: Connect, price_admin: uuid.UUID) -> Iterator[Api]:
    with client_for(api_login, price_admin) as client:
        created = Api(client)
        try:
            yield created
        finally:
            with migration_connect() as conn:
                price_cleanup(conn, created.regions)
                catalog_cleanup(conn, created.categories, created.regions)


def error_of(r: Response) -> tuple[int, str, list[Any]]:
    body = r.json()["error"]
    return r.status_code, body["code"], [d["loc"] for d in body["details"]]


def first_detail(r: Response) -> dict[str, Any]:
    detail: dict[str, Any] = r.json()["error"]["details"][0]
    return detail


def types_of(r: Response) -> list[str]:
    return [d["type"] for d in r.json()["error"]["details"]]


# ══ 금액 ══


@pytest.mark.parametrize("value", ["0", "-1", "12.5", "1e3", "1,290", " 1290", "", "100000000"])
def test_sale_price_rejected(api: Api, value: str) -> None:
    w = api.world()
    assert error_of(api.price(w, sale_price=value)) == (
        422,
        "VALIDATION_ERROR",
        [["body", "sale_price"]],
    )


def test_sale_price_rejects_fullwidth_and_json_number(api: Api) -> None:
    w = api.world()
    fullwidth = "".join(chr(0xFF10 + int(d)) for d in "1290")
    for value in (fullwidth, 1290, 1290.0, True):
        assert error_of(api.price(w, sale_price=value))[2] == [["body", "sale_price"]], value


@pytest.mark.parametrize("value", ["1", "99999999"])
def test_sale_price_boundaries_accepted(api: Api, value: str) -> None:
    w = api.world()
    assert api.ok_price(w, sale_price=value)["sale_price"] == value


def test_regular_price_rules(api: Api) -> None:
    w = api.world()
    r = api.price(w, sale_price="1290", regular_price="1000")
    assert error_of(r) == (422, "VALIDATION_ERROR", [["body", "regular_price"]])
    assert types_of(r) == ["below_sale"]
    assert api.ok_price(w, regular_price="1290")["regular_price"] == "1290"
    assert api.ok_price(w, sale_price="1300")["regular_price"] is None


# ══ 유형별 규칙 ══


def test_promotion_price_copies_period(api: Api) -> None:
    w = api.world()
    start, end = "2026-12-08T00:00:00+09:00", "2026-12-14T00:00:00+09:00"
    promo = api.promotion(w, valid_from=start, valid_until=end)
    r = api.ok_price(w, price_type="PROMOTION", promotion_id=promo["id"], sale_price="990")
    assert (r["valid_from"], r["valid_until"]) == (promo["valid_from"], promo["valid_until"])
    assert r["valid_until"] == "2026-12-13T15:00:00Z"
    assert r["promotion_title"] == "주말 특가"
    # 같은 값을 보내도 된다. 다른 값은 422
    api.ok_price(
        w, price_type="PROMOTION", promotion_id=promo["id"], sale_price="980", valid_until=end
    )
    other = api.price(
        w,
        price_type="PROMOTION",
        promotion_id=promo["id"],
        sale_price="970",
        valid_until="2026-12-15T00:00:00+09:00",
    )
    assert error_of(other) == (422, "VALIDATION_ERROR", [["body", "valid_until"]])
    assert types_of(other) == ["promotion_period"]


def test_promotion_price_with_unknown_period_stays_unknown(api: Api) -> None:
    w = api.world()
    promo = api.promotion(w)
    r = api.ok_price(w, price_type="PROMOTION", promotion_id=promo["id"])
    assert r["valid_from"] is None and r["valid_until"] is None


def test_promotion_rules(api: Api) -> None:
    w, other = api.world(), api.world()
    r = api.price(w, price_type="PROMOTION")
    assert error_of(r)[2] == [["body", "promotion_id"]] and types_of(r) == ["missing"]
    foreign = api.promotion(other)
    r = api.price(w, price_type="PROMOTION", promotion_id=foreign["id"])
    assert types_of(r) == ["other_store"]
    r = api.price(w, price_type="PROMOTION", promotion_id=str(uuid.uuid4()))
    assert error_of(r)[2] == [["body", "promotion_id"]] and types_of(r) == ["missing"]
    promo = api.promotion(w)
    api.ok(api.patch("promotions", promo["id"], {"active": False}), 200)
    r = api.price(w, price_type="PROMOTION", promotion_id=promo["id"])
    assert error_of(r)[2] == [["body", "promotion_id"]] and types_of(r) == ["inactive"]
    r = api.price(w, price_type="REGULAR", promotion_id=promo["id"])
    assert types_of(r) == ["not_allowed"]


def test_multibuy_counts(api: Api) -> None:
    w = api.world()
    r = api.price(w, price_type="MULTIBUY")
    assert error_of(r)[2] == [["body", "buy_count"], ["body", "free_count"]]
    r = api.price(w, buy_count=1, free_count=1)
    assert error_of(r)[2] == [["body", "buy_count"], ["body", "free_count"]]
    for bad in (0, 100, "2", 1.5):
        assert api.price(w, price_type="MULTIBUY", buy_count=bad, free_count=1).status_code == 422
    r = api.ok_price(w, price_type="MULTIBUY", buy_count=2, free_count=1, sale_price="2580")
    assert (r["buy_count"], r["free_count"]) == (2, 1)


@pytest.mark.parametrize(
    ("price_type", "conditions", "loc_key"),
    [
        ("BULK", {}, "bundle_quantity"),
        ("REGULAR", {"bundle_quantity": 2}, "bundle_quantity"),
        ("MEMBER", {}, "description"),
        ("CARD", {}, "description"),
        ("REGULAR", {"description": "조건"}, "description"),
        ("MEMBER", {"description": "멤버십", "card_issuer": "OO카드"}, "card_issuer"),
        ("BULK", {"bundle_quantity": 1}, "bundle_quantity"),
        ("BULK", {"bundle_quantity": 100}, "bundle_quantity"),
        ("REGULAR", {"purchase_limit": 0}, "purchase_limit"),
        ("REGULAR", {"purchase_limit": "2"}, "purchase_limit"),
        ("REGULAR", {"color": "red"}, "color"),
        ("MEMBER", {"description": "   "}, "description"),
    ],
)
def test_conditions_rejected(
    api: Api, price_type: str, conditions: dict[str, Any], loc_key: str
) -> None:
    w = api.world()
    r = api.price(w, price_type=price_type, conditions=conditions)
    assert r.status_code == 422, r.text
    assert ["body", "conditions", loc_key] in error_of(r)[2]


@pytest.mark.parametrize(
    ("price_type", "conditions"),
    [
        ("BULK", {"bundle_quantity": 3}),
        ("MEMBER", {"description": "OO멤버십"}),
        ("CARD", {"description": "OO카드 결제", "card_issuer": "OO카드"}),
        ("CLEARANCE", {"description": "마감 할인", "purchase_limit": 2}),
        ("REGULAR", {"purchase_limit": 99}),
    ],
)
def test_conditions_accepted(api: Api, price_type: str, conditions: dict[str, Any]) -> None:
    w = api.world()
    r = api.ok_price(w, price_type=price_type, conditions=conditions)
    assert r["conditions"] == conditions


def test_condition_text_is_cleaned(api: Api) -> None:
    w = api.world()
    r = api.ok_price(w, price_type="MEMBER", conditions={"description": "  OO   멤버십 "})
    assert r["conditions"] == {"description": "OO 멤버십"}


# ══ 규격 ══


def test_standard_product_spec_is_copied(api: Api) -> None:
    w = api.world()
    r = api.ok_price(w)
    assert (r["quantity"], r["quantity_unit"], r["pack_count"]) == ("120", "g", 1)
    api.ok_price(w, sale_price="1300", quantity="120", quantity_unit="g", pack_count=1)
    for field_name, value in (("quantity", "200"), ("quantity_unit", "kg"), ("pack_count", 5)):
        r = api.price(w, sale_price="1400", **{field_name: value})
        assert error_of(r)[2] == [["body", field_name]], field_name
        assert types_of(r) == ["spec_mismatch"]


def test_unmeasured_fresh_product_needs_spec(api: Api) -> None:
    w = api.world()
    fresh = api.product(
        api.group(w.category), product_type="FRESH", quantity=None, quantity_unit=None
    )
    sp = api.sp(w.store, fresh)
    w2 = World(w.region, w.store, w.category, w.group, fresh, sp, w.source)
    r = api.price(w2)
    assert error_of(r)[2] == [["body", "quantity"], ["body", "quantity_unit"]]
    r = api.price(w2, quantity="1", quantity_unit="mL")
    assert types_of(r) == ["incompatible_unit"]
    assert api.price(w2, quantity="0", quantity_unit="g").status_code == 422
    assert api.price(w2, quantity="1.2345", quantity_unit="g").status_code == 422
    ok = api.ok_price(w2, quantity="350", quantity_unit="g")
    assert (ok["quantity"], ok["pack_count"]) == ("350", 1)
    assert api.ok_price(w2, quantity="1", quantity_unit="bunch")["quantity_unit"] == "bunch"
    assert api.ok_price(w2, quantity="1.5", quantity_unit="kg", pack_count=2)["pack_count"] == 2


# ══ 시각 ══


def test_offset_is_required(api: Api) -> None:
    w = api.world()
    naive = (datetime.now(UTC) - timedelta(hours=1)).replace(tzinfo=None).isoformat()
    for name in ("observed_at", "valid_from", "valid_until"):
        r = api.price(w, **{name: naive})
        assert error_of(r)[2] == [["body", name]], name


BAD_TIMESTAMPS = [
    1767193200,
    "1767193200",
    "2026-12-13T00:00:00",
    "2026-12-13 00:00:00+09:00",
    "0001-01-01T00:00:00+14:00",
    "9999-12-31T23:59:59-12:00",
    "1999-12-31T23:59:59Z",
    "2100-01-01T00:00:00Z",
    # 오프셋 범위 밖(재리뷰 1 codex S2-R1: fromisoformat은 분 60~99를 시로 넘겨 받는다)
    "2026-12-12T08:35:00+08:60",
    "2026-12-12T08:35:00-00:60",
    "2026-12-12T08:35:00+00:99",
    "2026-12-12T08:35:00+24:00",
]


@pytest.mark.parametrize("value", BAD_TIMESTAMPS)
def test_timestamps_must_be_rfc3339_in_range(api: Api, value: object) -> None:
    """가격·행사·기간 확정의 모든 시각: 문자열 RFC 3339 + 오프셋, UTC 2000~2100(리뷰 1차 S2-1)."""
    w = api.world()
    for name in ("observed_at", "valid_from", "valid_until"):
        r = api.price(w, **{name: value})
        assert error_of(r) == (422, "VALIDATION_ERROR", [["body", name]]), (name, r.text)
    for name in ("valid_from", "valid_until"):
        body = {"store_id": w.store, "source_id": w.source, "title": "행사", name: value}
        assert error_of(api.post("promotions", body))[2] == [["body", name]], name
    promo = api.promotion(w)
    for name in ("valid_from", "valid_until"):
        body: dict[str, Any] = {
            "valid_from": "2026-12-08T00:00:00+09:00",
            "valid_until": "2026-12-14T00:00:00+09:00",
            "idempotency_key": f"confirm:{uuid.uuid4().hex}",
            name: value,
        }
        r = api.post(f"promotions/{promo['id']}/confirm-period", body)
        assert error_of(r)[2] == [["body", name]], name
    out_of_range = isinstance(value, str) and value[:4] in ("0001", "9999", "1999", "2100")
    assert types_of(api.price(w, valid_until=value)) == (
        ["range"] if out_of_range else ["timestamp_format"]
    )


def test_timestamp_range_edges_accepted(api: Api) -> None:
    w = api.world()
    r = api.ok_price(
        w, valid_from="2000-01-01T00:00:00Z", valid_until="2099-12-31T23:59:59.999999Z"
    )
    assert r["valid_until"] == "2099-12-31T23:59:59.999999Z"


def test_observed_at_bounds(api: Api) -> None:
    w = api.world()
    r = api.price(w, observed_at=iso(now_kst() + timedelta(minutes=10)))
    assert types_of(r) == ["future"]
    api.ok_price(w, observed_at=iso(now_kst() + timedelta(minutes=1)))
    r = api.price(w, observed_at="2019-12-31T23:59:59+09:00")
    assert types_of(r) == ["range"]
    api.ok_price(w, sale_price="1300", observed_at="2020-01-01T00:00:00+09:00")


def test_valid_range_and_until_example(api: Api) -> None:
    w = api.world()
    r = api.price(
        w, valid_from="2026-12-14T00:00:00+09:00", valid_until="2026-12-14T00:00:00+09:00"
    )
    assert error_of(r)[2] == [["body", "valid_until"]] and types_of(r) == ["range"]
    # "12월 8일부터 13일까지" → 8일 00:00+09:00 ~ 14일 00:00+09:00(종료 제외), 응답은 UTC
    r = api.ok_price(
        w, valid_from="2026-12-08T00:00:00+09:00", valid_until="2026-12-14T00:00:00+09:00"
    )
    assert (r["valid_from"], r["valid_until"]) == ("2026-12-07T15:00:00Z", "2026-12-13T15:00:00Z")
    one_sided = api.ok_price(w, sale_price="1300", valid_until="2026-12-14T00:00:00+09:00")
    assert one_sided["valid_from"] is None


# ══ 입력 차단(실효 비활성) ══


@pytest.mark.parametrize("target", ["region", "store", "category", "group", "product", "sp"])
def test_inactive_parent_blocks_price(api: Api, target: str) -> None:
    w = api.world()
    kind = {
        "region": "regions",
        "store": "stores",
        "category": "categories",
        "group": "product-groups",
        "product": "products",
        "sp": "store-products",
    }[target]
    api.ok(api.patch(kind, getattr(w, target), {"active": False}), 200)
    r = api.price(w)
    assert error_of(r) == (422, "VALIDATION_ERROR", [["body", "store_product_id"]])
    assert types_of(r) == ["inactive"]


def test_unknown_store_product_rejected(api: Api) -> None:
    w = api.world()
    r = api.price(w, store_product_id=str(uuid.uuid4()))
    assert error_of(r)[2] == [["body", "store_product_id"]]


def wait_for_lock_wait(
    conn: psycopg.Connection[tuple[object, ...]],
    role: str,
    waiting: int = 1,
    stop: Callable[[], bool] | None = None,
) -> None:
    """실행 역할 요청이 잠금 대기에 들어갈 때까지 기다린다. stop()이 참이면(예: 작업 스레드 실패)
    바로 끝낸다. 판정은 호출자가 한다."""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if stop is not None and stop():
            return
        row = conn.execute(
            "select count(*) from pg_stat_activity where usename = %s and wait_event_type = 'Lock'",
            (role,),
        ).fetchone()
        if row and isinstance(row[0], int) and row[0] >= waiting:
            return
        time.sleep(0.02)
    raise AssertionError(f"{waiting} request(s) did not wait for the lock")


@pytest.mark.parametrize("target", ["store", "product", "sp"])
def test_deactivation_racing_price_insert(
    api: Api, api_login: ApiLogin, migration_connect: Connect, price_admin: uuid.UUID, target: str
) -> None:
    """비활성화가 커밋 전이면 가격 입력은 잠금에서 기다렸다가 비활성을 보고 422가 된다.

    앱·클라이언트는 스레드 전에 만들고 준비 요청까지 보낸다(Q01-F, tests/db/test_product_api.py
    경합 테스트 설명). 작업 스레드가 실패하면 잠금 관찰을 바로 끝내고, 차단 트랜잭션 정리·join 뒤
    그 원래 예외를 잠금 대기 실패보다 먼저 다시 던진다(Q01-F 리뷰 S3-3)."""
    w = api.world()
    table = {"store": "stores", "product": "products", "sp": "store_products"}[target]
    results: list[Response] = []
    errors: list[BaseException] = []
    with (
        client_for(api_login, price_admin) as client,
        migration_connect() as blocker,
        migration_connect() as observer,
    ):
        # 같은 경로의 첫 요청(본문 없음 → 422, DB 쓰기 없음)
        assert client.post(f"{ADMIN}/prices", json={}).status_code == 422
        observer.autocommit = True
        blocker.execute(
            sql.SQL("update app.{} set active = false where id = %s").format(sql.Identifier(table)),
            (getattr(w, target),),
        )

        def run() -> None:
            try:
                results.append(client.post(f"{ADMIN}/prices", json=api.price_body(w)))
            except BaseException as exc:  # 본 테스트로 전달한다
                errors.append(exc)

        thread = threading.Thread(target=run)
        thread.start()
        lock_wait_failure: AssertionError | None = None
        try:
            wait_for_lock_wait(observer, api_login.role, stop=lambda: bool(errors))
        except AssertionError as exc:
            lock_wait_failure = exc
        finally:
            blocker.commit()
            thread.join(timeout=20)
    if errors:
        raise errors[0]
    if lock_wait_failure is not None:
        raise lock_wait_failure
    assert not thread.is_alive(), "스레드가 끝나지 않음"
    assert len(results) == 1
    assert error_of(results[0])[2] == [["body", "store_product_id"]]


# ══ 중복(같은 관측일·같은 내용) ══


def test_same_day_same_content_is_duplicate(api: Api) -> None:
    w = api.world()
    first = api.ok_price(w, observed_at="2026-12-11T09:00:00+09:00")
    other_source = api.source(w.store, "PRICE_TAG", "가격표")
    r = api.price(w, observed_at="2026-12-11T21:00:00+09:00", source_id=other_source)
    assert error_of(r) == (409, "CONFLICT", [["body", "sale_price"]])
    assert first_detail(r)["type"] == "duplicate_price"
    assert first_detail(r)["existing_price_id"] == first["id"]


def test_kst_day_boundary(api: Api) -> None:
    w = api.world()
    api.ok_price(w, observed_at="2026-12-10T23:59:59+09:00")
    api.ok_price(w, observed_at="2026-12-11T00:00:00+09:00")  # 다음 날(KST)
    # 같은 KST 날짜인데 UTC 날짜는 다르다(12-10 15:30Z, 12-11 14:00Z)
    r = api.price(w, observed_at="2026-12-11T23:00:00+09:00")
    assert first_detail(r)["type"] == "duplicate_price"


@pytest.mark.parametrize(
    "change",
    [
        {"sale_price": "1300"},
        {"regular_price": "1500"},
        {"price_type": "CLEARANCE"},
        {"conditions": {"purchase_limit": 2}},
        {"valid_until": "2026-12-14T00:00:00+09:00"},
        {"observed_at": "2026-12-12T09:00:00+09:00"},
    ],
)
def test_different_content_is_not_duplicate(api: Api, change: dict[str, Any]) -> None:
    w = api.world()
    api.ok_price(w, observed_at="2026-12-11T09:00:00+09:00")
    api.ok_price(w, **{"observed_at": "2026-12-11T10:00:00+09:00", **change})


def test_revoked_or_superseded_records_do_not_block(api: Api) -> None:
    w = api.world()
    revoked = api.ok_price(w, observed_at="2026-12-11T09:00:00+09:00")
    api.ok(api.revoke(revoked["id"]), 200)
    again = api.ok_price(w, observed_at="2026-12-11T10:00:00+09:00")
    body = api.price_body(w, observed_at="2026-12-11T10:00:00+09:00", sale_price="1300")
    api.ok(api.correct(again["id"], body))
    api.ok_price(w, observed_at="2026-12-11T11:00:00+09:00")  # 정정된 원본과 같은 내용


def test_correction_changing_only_source_is_allowed(api: Api) -> None:
    """정정 대상은 중복 비교에서 빠진다(트리거 실행 순서와 무관, 보완 2 Q1)."""
    w = api.world()
    original = api.ok_price(w, observed_at="2026-12-11T09:00:00+09:00")
    tag = api.source(w.store, "PRICE_TAG", "가격표")
    body = api.price_body(w, observed_at="2026-12-11T09:00:00+09:00", source_id=tag)
    fixed = api.ok(api.correct(original["id"], body))
    assert fixed["source_id"] == tag and fixed["supersedes_id"] == original["id"]
    body = api.price_body(w, observed_at="2026-12-11T09:30:00+09:00", source_id=tag)
    api.ok(api.correct(fixed["id"], body))  # 같은 날 시각만 고침


def run_parallel(
    api_login: ApiLogin, user: uuid.UUID, calls: list[tuple[str, dict[str, Any]]]
) -> list[Response]:
    barrier = threading.Barrier(len(calls), timeout=10)
    results: list[Response | None] = [None] * len(calls)
    # 앱 생성과 첫 요청(FastAPI가 요청 모델 검증기를 처음 만드는 시점)은 스레드 밖에서 차례로 한다.
    # 여러 스레드가 동시에 처음 만들면 공유 파라미터 정의를 함께 고쳐
    # pydantic 경고가 난다(테스트 하네스 문제)
    clients = [client_for(api_login, user) for _ in calls]
    for client, (path, _) in zip(clients, calls, strict=True):
        client.__enter__()
        assert client.post(f"{ADMIN}/{path}", json={}).status_code == 422  # 부작용 없는 예열

    def run(index: int, client: TestClient, path: str, body: dict[str, Any]) -> None:
        barrier.wait()
        results[index] = client.post(f"{ADMIN}/{path}", json=body)

    threads = [
        threading.Thread(target=run, args=(i, clients[i], path, body))
        for i, (path, body) in enumerate(calls)
    ]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
    finally:
        for client in clients:
            client.__exit__(None, None, None)
    assert all(r is not None for r in results)
    return [r for r in results if r is not None]


def test_concurrent_duplicates_one_wins(
    api: Api, api_login: ApiLogin, price_admin: uuid.UUID
) -> None:
    w = api.world()
    for i in range(5):
        observed = f"2026-12-0{i + 1}T09:00:00+09:00"
        bodies = [api.price_body(w, observed_at=observed) for _ in range(2)]
        results = run_parallel(api_login, price_admin, [("prices", b) for b in bodies])
        assert sorted(r.status_code for r in results) == [201, 409]
        loser = next(r for r in results if r.status_code == 409)
        winner = next(r for r in results if r.status_code == 201)
        assert first_detail(loser)["existing_price_id"] == winner.json()["id"]


def test_db_rejects_duplicate_directly(api: Api, api_connect: Connect) -> None:
    w = api.world()
    first = api.ok_price(w, observed_at="2026-12-11T09:00:00+09:00")
    with api_connect() as conn:
        admin = conn.execute(
            "select created_by from app.price_records where id = %s", (first["id"],)
        ).fetchone()
        assert admin
        with pytest.raises(psycopg.errors.UniqueViolation) as caught:
            conn.execute(
                "insert into app.price_records (store_id, store_product_id, source_id, price_type,"
                " sale_price, quantity, quantity_unit, observed_at, idempotency_key, created_by)"
                " values (%s, %s, %s, 'REGULAR', 1290, 120, 'g', %s, %s, %s)",
                (w.store, w.sp, w.source, "2026-12-11T20:00:00+09:00", "t08-direct-dup", admin[0]),
            )
    assert caught.value.diag.constraint_name == "price_records_duplicate_current"


# ══ 멱등 ══


def test_idempotent_replay(api: Api) -> None:
    w = api.world()
    body = api.price_body(w)
    first = api.ok(api.post("prices", body))
    again = api.ok(api.post("prices", body), 200)
    assert again["id"] == first["id"]
    # 서버가 채운 규격을 명시해도 같은 요청이다
    same = {**body, "quantity": "120", "quantity_unit": "g", "pack_count": 1}
    assert api.ok(api.post("prices", same), 200)["id"] == first["id"]
    r = api.post("prices", {**body, "sale_price": "1300"})
    assert error_of(r) == (409, "CONFLICT", [["body", "idempotency_key"]])
    assert types_of(r) == ["idempotency_mismatch"]


def test_idempotency_key_format(api: Api) -> None:
    w = api.world()
    for key in ("short", "a" * 129, "has space1", "키" * 8):
        assert error_of(api.price(w, idempotency_key=key))[2] == [["body", "idempotency_key"]]


@pytest.mark.parametrize("path", ["create", "correct"])
def test_idempotency_compares_period_of_non_promotion(api: Api, path: str) -> None:
    """비행사가의 기간은 요청 값 그대로다. 생략·null·변경은 다른 요청(리뷰 1차 codex S1-3)."""
    w = api.world()
    body = api.price_body(w, valid_until="2026-12-14T00:00:00+09:00", price_type="CLEARANCE")
    if path == "create":
        url = "prices"
    else:
        original = api.ok_price(w, sale_price="5000")
        url = f"prices/{original['id']}/correct"
        body.pop("store_product_id")
    first = api.ok(api.post(url, body))
    assert api.ok(api.post(url, body), 200)["id"] == first["id"]
    omitted = {k: v for k, v in body.items() if k != "valid_until"}
    for changed in (
        omitted,
        {**body, "valid_until": None},
        {**body, "valid_until": "2026-12-15T00:00:00+09:00"},
    ):
        r = api.post(url, changed)
        assert error_of(r) == (409, "CONFLICT", [["body", "idempotency_key"]]), r.text
        assert types_of(r) == ["idempotency_mismatch"]


@pytest.mark.parametrize("path", ["create", "correct"])
def test_idempotency_promotion_period_may_be_omitted(api: Api, path: str) -> None:
    w = api.world()
    start, end = "2026-12-08T00:00:00+09:00", "2026-12-14T00:00:00+09:00"
    promo = api.promotion(w, valid_from=start, valid_until=end)
    body = api.price_body(w, price_type="PROMOTION", promotion_id=promo["id"], sale_price="990")
    if path == "create":
        url = "prices"
    else:
        original = api.ok_price(w, sale_price="5000")
        url = f"prices/{original['id']}/correct"
        body.pop("store_product_id")
    first = api.ok(api.post(url, body))
    assert first["valid_until"] == "2026-12-13T15:00:00Z"
    for same in (body, {**body, "valid_from": start, "valid_until": end}):
        assert api.ok(api.post(url, same), 200)["id"] == first["id"]


def test_concurrent_same_key_creates_once(
    api: Api, api_login: ApiLogin, price_admin: uuid.UUID
) -> None:
    w = api.world()
    for _ in range(5):
        body = api.price_body(w, sale_price=str(1000 + secrets.randbelow(9000)))
        results = run_parallel(api_login, price_admin, [("prices", body), ("prices", body)])
        assert sorted(r.status_code for r in results) == [200, 201], [r.text for r in results]
        assert results[0].json()["id"] == results[1].json()["id"]


# ══ 정정 ══


def test_correction_chain(api: Api) -> None:
    w = api.world()
    original = api.ok_price(w)
    body = api.price_body(w, sale_price="1190")
    fixed = api.ok(api.correct(original["id"], body))
    assert fixed["supersedes_id"] == original["id"] and fixed["state"] == "CURRENT"
    second = api.ok(api.correct(fixed["id"], api.price_body(w, sale_price="1090")))
    detail = api.ok(api.client.get(f"{ADMIN}/prices/{original['id']}"), 200)
    assert detail["state"] == "SUPERSEDED"
    assert [c["id"] for c in detail["chain"]] == [original["id"], fixed["id"], second["id"]]
    assert detail["chain"][1]["sale_price"] == "1190"
    middle = api.ok(api.client.get(f"{ADMIN}/prices/{fixed['id']}"), 200)
    assert [c["id"] for c in middle["chain"]] == [c["id"] for c in detail["chain"]]
    assert detail["superseded_at"] == fixed["published_at"]
    assert detail["created_by_name"] == "가격 담당"


def test_correction_can_change_type_and_promotion(api: Api) -> None:
    w = api.world()
    original = api.ok_price(w)
    promo = api.promotion(w, valid_until="2026-12-14T00:00:00+09:00")
    body = api.price_body(w, price_type="PROMOTION", promotion_id=promo["id"], sale_price="990")
    fixed = api.ok(api.correct(original["id"], body))
    assert fixed["price_type"] == "PROMOTION" and fixed["valid_until"] == "2026-12-13T15:00:00Z"


def test_correction_rules(api: Api) -> None:
    w = api.world()
    original = api.ok_price(w)
    same = {k: original[k] for k in ("price_type", "sale_price", "source_id", "observed_at")}
    r = api.correct(original["id"], same)
    assert error_of(r) == (409, "CONFLICT", [["body"]]) and types_of(r) == ["no_change"]
    fixed = api.ok(api.correct(original["id"], api.price_body(w, sale_price="1190")))
    r = api.correct(original["id"], api.price_body(w, sale_price="1090"))
    assert error_of(r) == (409, "CONFLICT", [["path", "id"]]) and types_of(r) == ["superseded"]
    assert first_detail(r)["latest_price_id"] == fixed["id"]
    api.ok(api.revoke(fixed["id"]), 200)
    r = api.correct(fixed["id"], api.price_body(w, sale_price="1090"))
    assert error_of(r) == (409, "CONFLICT", [["path", "id"]]) and types_of(r) == ["revoked"]
    assert api.correct(str(uuid.uuid4()), api.price_body(w)).status_code == 404


def test_correction_blocked_when_inactive(api: Api) -> None:
    w = api.world()
    original = api.ok_price(w)
    api.ok(api.patch("products", w.product, {"active": False}), 200)
    r = api.correct(original["id"], api.price_body(w, sale_price="1190"))
    assert error_of(r) == (422, "VALIDATION_ERROR", [["path", "id"]]) and types_of(r) == [
        "inactive"
    ]


def test_correction_replay(api: Api) -> None:
    w = api.world()
    original = api.ok_price(w)
    body = api.price_body(w, sale_price="1190")
    body.pop("store_product_id")
    path = f"prices/{original['id']}/correct"
    fixed = api.ok(api.post(path, body))
    assert api.ok(api.post(path, body), 200)["id"] == fixed["id"]
    # 같은 키를 새 가격 입력에 쓰면 다른 요청이다
    r = api.post("prices", {**body, "store_product_id": w.sp})
    assert types_of(r) == ["idempotency_mismatch"]


def test_correct_and_revoke_race_one_outcome(
    api: Api, api_login: ApiLogin, price_admin: uuid.UUID
) -> None:
    w = api.world()
    for i in range(5):
        original = api.ok_price(w, sale_price=str(2000 + i))
        body = api.price_body(w, sale_price=str(3000 + i))
        body.pop("store_product_id")
        results = run_parallel(
            api_login,
            price_admin,
            [
                (f"prices/{original['id']}/correct", body),
                (f"prices/{original['id']}/revoke", {"reason": "경합"}),
            ],
        )
        codes = [r.status_code for r in results]
        assert codes in ([201, 409], [409, 200]), [r.text for r in results]
        loser = results[0] if codes[0] == 409 else results[1]
        assert types_of(loser) in (["revoked"], ["superseded"])


# ══ 철회 ══


def test_revoke_rules(api: Api) -> None:
    w = api.world()
    price = api.ok_price(w)
    for reason in (None, "   ", "x" * 501, 1):
        assert error_of(api.revoke(price["id"], reason))[2] == [["body", "reason"]], reason
    revoked = api.ok(api.revoke(price["id"], "  가격표   오독 "), 200)
    assert revoked["state"] == "REVOKED" and revoked["revoke_reason"] == "가격표 오독"
    r = api.revoke(price["id"])
    assert error_of(r) == (409, "CONFLICT", [["path", "id"]]) and types_of(r) == ["already_revoked"]
    assert api.revoke(str(uuid.uuid4())).status_code == 404


def test_revoke_superseded_points_to_latest(api: Api) -> None:
    w = api.world()
    original = api.ok_price(w)
    fixed = api.ok(api.correct(original["id"], api.price_body(w, sale_price="1190")))
    latest = api.ok(api.correct(fixed["id"], api.price_body(w, sale_price="1090")))
    r = api.revoke(original["id"])
    assert types_of(r) == ["superseded"] and first_detail(r)["latest_price_id"] == latest["id"]


def test_revoke_allowed_when_inactive(api: Api) -> None:
    w = api.world()
    price = api.ok_price(w)
    api.ok(api.patch("stores", w.store, {"active": False}), 200)
    assert api.ok(api.revoke(price["id"]), 200)["state"] == "REVOKED"


# ══ 행사·기간 확정 ══


def two_linked_prices(api: Api, w: World, promo: dict[str, Any]) -> tuple[str, list[str]]:
    other_product = api.product(w.group)
    other_sp = api.sp(w.store, other_product)
    w2 = World(w.region, w.store, w.category, w.group, other_product, other_sp, w.source)
    ids = [
        api.ok_price(x, price_type="PROMOTION", promotion_id=promo["id"], sale_price="990")["id"]
        for x in (w, w2)
    ]
    return other_product, ids


def test_confirm_period(api: Api) -> None:
    w = api.world()
    promo = api.promotion(w, description="1+1 행사")
    _, old_prices = two_linked_prices(api, w, promo)
    key = f"confirm:{uuid.uuid4().hex}"
    body = {
        "valid_from": "2026-12-08T00:00:00+09:00",
        "valid_until": "2026-12-14T00:00:00+09:00",
        "idempotency_key": key,
    }
    path = f"promotions/{promo['id']}/confirm-period"
    result = api.ok(api.post(path, body))
    new = result["promotion"]
    assert result["corrected_count"] == 2
    assert new["replaces_id"] == promo["id"] and new["valid_until"] == "2026-12-13T15:00:00Z"
    assert (new["title"], new["description"], new["active"]) == ("주말 특가", "1+1 행사", True)
    assert new["current_price_count"] == 2
    old = api.ok(api.client.get(f"{ADMIN}/promotions/{promo['id']}"), 200)
    assert old["active"] is False and old["replaced_by_id"] == new["id"]
    assert old["current_price_count"] == 0
    for price_id in old_prices:
        detail = api.ok(api.client.get(f"{ADMIN}/prices/{price_id}"), 200)
        latest = detail["chain"][-1]
        assert detail["state"] == "SUPERSEDED"
        assert (
            latest["promotion_id"] == new["id"] and latest["valid_from"] == "2026-12-07T15:00:00Z"
        )
        assert latest["observed_at"] == detail["observed_at"]
    # 같은 키·같은 내용 → 200 같은 결과, 다른 내용 → 409, 다른 키 → 409 already_confirmed
    again = api.ok(api.post(path, body), 200)
    assert again == result
    r = api.post(path, {**body, "valid_until": "2026-12-15T00:00:00+09:00"})
    assert types_of(r) == ["idempotency_mismatch"]
    r = api.post(path, {**body, "idempotency_key": f"confirm:{uuid.uuid4().hex}"})
    assert error_of(r)[0] == 409 and types_of(r) == ["already_confirmed"]
    assert first_detail(r)["new_promotion_id"] == new["id"]
    r = api.patch("promotions", promo["id"], {"active": True})
    assert types_of(r) == ["replaced"]


def test_confirm_period_rules(api: Api) -> None:
    w = api.world()
    body = {
        "valid_from": "2026-12-08T00:00:00+09:00",
        "valid_until": "2026-12-14T00:00:00+09:00",
        "idempotency_key": f"confirm:{uuid.uuid4().hex}",
    }
    for extra in (
        {"valid_until": "2026-12-14T00:00:00+09:00"},
        {"valid_from": "2026-12-08T00:00:00+09:00"},
    ):
        promo = api.promotion(w, **extra)
        r = api.post(f"promotions/{promo['id']}/confirm-period", body)
        assert error_of(r) == (422, "VALIDATION_ERROR", [["path", "id"]]) and types_of(r) == [
            "has_period"
        ]
    promo = api.promotion(w)
    r = api.post(
        f"promotions/{promo['id']}/confirm-period", {**body, "valid_from": body["valid_until"]}
    )
    assert types_of(r) == ["range"]
    r = api.post(
        f"promotions/{promo['id']}/confirm-period", {"idempotency_key": body["idempotency_key"]}
    )
    assert error_of(r)[2] == [["body", "valid_from"], ["body", "valid_until"]]
    assert api.post(f"promotions/{uuid.uuid4()}/confirm-period", body).status_code == 404


def test_confirm_period_with_inactive_mapping_changes_nothing(api: Api) -> None:
    w = api.world()
    promo = api.promotion(w)
    other_product, ids = two_linked_prices(api, w, promo)
    api.ok(api.patch("products", other_product, {"active": False}), 200)
    body = {
        "valid_from": "2026-12-08T00:00:00+09:00",
        "valid_until": "2026-12-14T00:00:00+09:00",
        "idempotency_key": f"confirm:{uuid.uuid4().hex}",
    }
    r = api.post(f"promotions/{promo['id']}/confirm-period", body)
    assert error_of(r) == (422, "VALIDATION_ERROR", [["body"]]) and types_of(r) == ["inactive"]
    assert first_detail(r)["price_ids"] == [ids[1]]
    old = api.ok(api.client.get(f"{ADMIN}/promotions/{promo['id']}"), 200)
    assert (
        old["active"] is True and old["replaced_by_id"] is None and old["current_price_count"] == 2
    )


def test_confirm_period_failure_midway_rolls_back(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.errors import AppError
    from app.modules.promotion import service as promotion_service

    w = api.world()
    promo = api.promotion(w)
    _, ids = two_linked_prices(api, w, promo)
    real = promotion_service.correct_for_period
    calls: list[str] = []

    def fail_second(*args: Any, **kwargs: Any) -> uuid.UUID:
        calls.append("x")
        if len(calls) == 2:
            raise AppError(409, "CONFLICT", "테스트 실패")
        return real(*args, **kwargs)

    monkeypatch.setattr(promotion_service, "correct_for_period", fail_second)
    body = {
        "valid_from": "2026-12-08T00:00:00+09:00",
        "valid_until": "2026-12-14T00:00:00+09:00",
        "idempotency_key": f"confirm:{uuid.uuid4().hex}",
    }
    assert api.post(f"promotions/{promo['id']}/confirm-period", body).status_code == 409
    assert len(calls) == 2
    old = api.ok(api.client.get(f"{ADMIN}/promotions/{promo['id']}"), 200)
    assert old["active"] is True and old["replaced_by_id"] is None
    for price_id in ids:
        assert api.ok(api.client.get(f"{ADMIN}/prices/{price_id}"), 200)["state"] == "CURRENT"
    listed = api.ok(api.client.get(f"{ADMIN}/promotions", params={"store_id": w.store}), 200)
    assert [p["id"] for p in listed["items"]] == [promo["id"]]


@pytest.mark.parametrize("first", ["confirm", "patch"])
def test_confirm_and_reactivate_race(
    api: Api,
    api_login: ApiLogin,
    migration_connect: Connect,
    price_admin: uuid.UUID,
    first: str,
) -> None:
    """기간 확정과 재활성화 PATCH가 겹쳐도 대체된 원본은 비활성으로 남는다(리뷰 1차 codex S1-1).
    두 요청이 행사 행 잠금에서 정해진 순서로 기다리게 한 뒤 잠금을 푼다."""
    w = api.world()
    promo = api.promotion(w)
    two_linked_prices(api, w, promo)
    confirm_body = {
        "valid_from": "2026-12-08T00:00:00+09:00",
        "valid_until": "2026-12-14T00:00:00+09:00",
        "idempotency_key": f"confirm:{uuid.uuid4().hex}",
    }
    confirm_path = f"{ADMIN}/promotions/{promo['id']}/confirm-period"
    patch_path = f"{ADMIN}/promotions/{promo['id']}"
    clients = {name: client_for(api_login, price_admin) for name in ("confirm", "patch")}
    for client in clients.values():
        client.__enter__()
    # 부작용 없는 예열(본문 검증 422)
    assert clients["confirm"].post(confirm_path, json={}).status_code == 422
    assert clients["patch"].patch(patch_path, json={"title": 1}).status_code == 422
    results: dict[str, Response] = {}

    def send(name: str) -> None:
        if name == "confirm":
            results[name] = clients[name].post(confirm_path, json=confirm_body)
        else:
            results[name] = clients[name].patch(patch_path, json={"active": True})

    order = [first, "patch" if first == "confirm" else "confirm"]
    threads: list[threading.Thread] = []
    try:
        with migration_connect() as blocker, migration_connect() as observer:
            observer.autocommit = True
            blocker.execute("select 1 from app.promotions where id = %s for update", (promo["id"],))
            for waiting, name in enumerate(order, start=1):
                thread = threading.Thread(target=send, args=(name,))
                thread.start()
                threads.append(thread)
                wait_for_lock_wait(observer, api_login.role, waiting)
            blocker.rollback()
            for thread in threads:
                thread.join(timeout=20)
    finally:
        for client in clients.values():
            client.__exit__(None, None, None)
    assert results["confirm"].status_code == 201, results["confirm"].text
    if first == "confirm":
        r = results["patch"]
        assert error_of(r) == (422, "VALIDATION_ERROR", [["body", "active"]]) and types_of(r) == [
            "replaced"
        ]
    else:
        assert results["patch"].status_code == 200, results["patch"].text
    old = api.ok(api.client.get(f"{ADMIN}/promotions/{promo['id']}"), 200)
    assert old["active"] is False and old["replaced_by_id"] is not None
    r = api.price(w, price_type="PROMOTION", promotion_id=promo["id"], sale_price="970")
    assert error_of(r)[2] == [["body", "promotion_id"]] and types_of(r) == ["inactive"]


def test_db_rejects_reactivating_replaced_promotion(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """API 확인을 건너뛰어도 DB 트리거가 막고 같은 422로 바뀐다."""
    from app.modules.promotion import repository as promotion_repository

    w = api.world()
    promo = api.promotion(w)
    body = {
        "valid_from": "2026-12-08T00:00:00+09:00",
        "valid_until": "2026-12-14T00:00:00+09:00",
        "idempotency_key": f"confirm:{uuid.uuid4().hex}",
    }
    api.ok(api.post(f"promotions/{promo['id']}/confirm-period", body))

    def never_replaced(*_: object) -> None:
        return None

    monkeypatch.setattr(promotion_repository, "replaced_by", never_replaced)
    r = api.patch("promotions", promo["id"], {"active": True})
    assert error_of(r) == (422, "VALIDATION_ERROR", [["body", "active"]]) and types_of(r) == [
        "replaced"
    ]


def test_concurrent_confirm_same_key(api: Api, api_login: ApiLogin, price_admin: uuid.UUID) -> None:
    w = api.world()
    promo = api.promotion(w)
    two_linked_prices(api, w, promo)
    body = {
        "valid_from": "2026-12-08T00:00:00+09:00",
        "valid_until": "2026-12-14T00:00:00+09:00",
        "idempotency_key": f"confirm:{uuid.uuid4().hex}",
    }
    path = f"promotions/{promo['id']}/confirm-period"
    results = run_parallel(api_login, price_admin, [(path, body), (path, body)])
    assert sorted(r.status_code for r in results) == [200, 201], [r.text for r in results]
    assert results[0].json() == results[1].json()


def test_promotion_create_rules(api: Api) -> None:
    w, other = api.world(), api.world()
    r = api.post("promotions", {"store_id": w.store, "source_id": other.source, "title": "행사"})
    assert error_of(r)[2] == [["body", "source_id"]] and types_of(r) == ["source_store_mismatch"]
    shared = api.source(None, "MANUAL", "직접 입력")
    promo = api.promotion(w, source_id=shared, title="  연말   행사 ")
    assert promo["title"] == "연말 행사" and promo["source_type"] == "MANUAL"
    r = api.post(
        "promotions",
        {
            "store_id": w.store,
            "source_id": w.source,
            "title": "행사",
            "valid_from": "2026-12-14T00:00:00+09:00",
            "valid_until": "2026-12-08T00:00:00+09:00",
        },
    )
    assert types_of(r) == ["range"]
    api.ok(api.patch("stores", w.store, {"active": False}), 200)
    r = api.post("promotions", {"store_id": w.store, "source_id": w.source, "title": "행사"})
    assert error_of(r)[2] == [["body", "store_id"]] and types_of(r) == ["inactive"]
    r = api.patch("promotions", promo["id"], {"valid_from": "2026-12-08T00:00:00+09:00"})
    assert error_of(r)[0] == 422
    edited = api.ok(
        api.patch("promotions", promo["id"], {"description": "설명", "title": "새 제목"}), 200
    )
    assert (edited["title"], edited["description"]) == ("새 제목", "설명")
    assert (
        api.ok(api.patch("promotions", promo["id"], {"description": None}), 200)["description"]
        is None
    )


def test_promotion_current_filter_and_cursor(api: Api) -> None:
    w = api.world()
    now = now_kst()
    made = {
        "unknown": api.promotion(w, title="기간 모름"),
        "current": api.promotion(
            w, valid_from=iso(now - timedelta(days=1)), valid_until=iso(now + timedelta(days=1))
        ),
        "open_end": api.promotion(w, valid_from=iso(now - timedelta(days=1))),
        "open_start": api.promotion(w, valid_until=iso(now + timedelta(days=1))),
        "future": api.promotion(w, valid_from=iso(now + timedelta(days=1))),
        "past": api.promotion(w, valid_until=iso(now - timedelta(days=1))),
    }
    current = api.ok(
        api.client.get(f"{ADMIN}/promotions", params={"store_id": w.store, "current": "true"}), 200
    )
    assert {p["id"] for p in current["items"]} == {
        made[k]["id"] for k in ("current", "open_end", "open_start")
    }
    seen: list[str] = []
    cursor = None
    while True:
        params: dict[str, Any] = {"store_id": w.store, "limit": 2}
        if cursor:
            params["cursor"] = cursor
        page = api.ok(api.client.get(f"{ADMIN}/promotions", params=params), 200)
        seen += [p["id"] for p in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert sorted(seen) == sorted(p["id"] for p in made.values()) and len(seen) == len(set(seen))
    # valid_from desc nulls last
    starts = [
        p["valid_from"]
        for p in api.ok(api.client.get(f"{ADMIN}/promotions", params={"store_id": w.store}), 200)[
            "items"
        ]
    ]
    known = [s for s in starts if s is not None]
    assert known == sorted(known, reverse=True) and starts[len(known) :] == [None] * (
        len(starts) - len(known)
    )


# ══ 출처 ══


def test_price_source_rules(api: Api) -> None:
    w = api.world()
    for source_type in ("FLYER", "RECEIPT", "PRICE_TAG"):
        r = api.post("price-sources", {"source_type": source_type, "label": "문서"})
        assert error_of(r)[2] == [["body", "store_id"]] and types_of(r) == ["missing"]
    shared = api.ok(api.post("price-sources", {"source_type": "MANUAL", "label": "  직접   입력 "}))
    assert shared["store_id"] is None and shared["label"] == "직접 입력"
    assert shared["created_by_name"] == "가격 담당"
    dup = api.post(
        "price-sources", {"source_type": "FLYER", "label": "전단지", "store_id": w.store}
    )
    assert dup.status_code == 201  # 같은 마트·유형·라벨 중복 허용
    api.ok_price(w, source_id=shared["id"])  # 공유 출처
    other = api.world()
    r = api.price(w, source_id=other.source, sale_price="1300")
    assert error_of(r)[2] == [["body", "source_id"]] and types_of(r) == ["source_store_mismatch"]
    r = api.price(w, source_id=str(uuid.uuid4()), sale_price="1300")
    assert types_of(r) == ["missing"]
    api.ok(api.patch("regions", w.region, {"active": False}), 200)
    r = api.post("price-sources", {"source_type": "FLYER", "label": "전단지", "store_id": w.store})
    assert error_of(r)[2] == [["body", "store_id"]] and types_of(r) == ["inactive"]
    listed = api.ok(
        api.client.get(
            f"{ADMIN}/price-sources", params={"store_id": w.store, "source_type": "FLYER"}
        ),
        200,
    )
    assert {s["source_type"] for s in listed["items"]} == {"FLYER"} and len(listed["items"]) == 2


def test_price_source_list_include_shared(api: Api) -> None:
    w, other = api.world(), api.world()
    shared = api.source(None, "MANUAL", "직접 입력")
    own = w.source
    newest = api.source(w.store, "RECEIPT", "영수증")

    def ids(params: dict[str, Any]) -> list[str]:
        page = api.ok(api.client.get(f"{ADMIN}/price-sources", params=params), 200)
        return [s["id"] for s in page["items"]]

    assert ids({"store_id": w.store}) == [newest, own]
    with_shared = ids({"store_id": w.store, "include_shared": "true"})
    assert with_shared[:3] == [newest, shared, own]
    assert other.source not in with_shared
    only_shared = ids({"include_shared": "true", "limit": 100})
    assert shared in only_shared and own not in only_shared and newest not in only_shared
    # 커서로 이어 받아도 같은 집합
    first = api.ok(
        api.client.get(
            f"{ADMIN}/price-sources",
            params={"store_id": w.store, "include_shared": "true", "limit": 1},
        ),
        200,
    )
    rest = api.ok(
        api.client.get(
            f"{ADMIN}/price-sources",
            params={
                "store_id": w.store,
                "include_shared": "true",
                "limit": 2,
                "cursor": first["next_cursor"],
            },
        ),
        200,
    )
    assert [s["id"] for s in first["items"] + rest["items"]] == with_shared[:3]


# ══ 목록 ══


def test_price_list_filters_and_cursor(api: Api) -> None:
    w = api.world()
    r = api.client.get(f"{ADMIN}/prices")
    assert error_of(r) == (422, "VALIDATION_ERROR", [["query", "store_id"]]) and types_of(r) == [
        "filter_required"
    ]
    ids = [api.ok_price(w, sale_price=str(1000 + i))["id"] for i in range(5)]
    api.ok(api.revoke(ids[0]), 200)
    seen: list[str] = []
    cursor = None
    while True:
        params: dict[str, Any] = {"store_product_id": w.sp, "limit": 2}
        if cursor:
            params["cursor"] = cursor
        page = api.ok(api.client.get(f"{ADMIN}/prices", params=params), 200)
        seen += [p["id"] for p in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert seen == list(reversed(ids[1:]))  # 최신순, 철회 제외
    every = api.ok(
        api.client.get(f"{ADMIN}/prices", params={"store_id": w.store, "state": "all"}), 200
    )
    assert {p["id"] for p in every["items"]} == set(ids)
    by_product = api.ok(api.client.get(f"{ADMIN}/prices", params={"product_id": w.product}), 200)
    assert len(by_product["items"]) == 4
    item = by_product["items"][0]
    assert item["store_name"].startswith("마트") and item["source_label"] == "전단지"
    assert item["observed_at"].endswith("Z")
    typed = api.client.get(f"{ADMIN}/prices", params={"store_id": w.store, "price_type": "CARD"})
    assert api.ok(typed, 200)["items"] == []
    r = api.client.get(f"{ADMIN}/prices", params={"store_id": w.store, "cursor": "abc"})
    assert r.status_code == 400


# ══ 공통 ══


def test_retry_mapping(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.modules.price import service as price_service

    w = api.world()

    def serialization_failure(*_: Any, **__: Any) -> None:
        raise psycopg.errors.SerializationFailure("could not serialize access")

    monkeypatch.setattr(price_service, "_rule_errors", serialization_failure)
    r = api.price(w)
    assert error_of(r) == (409, "CONFLICT", [["body"]]) and types_of(r) == ["retry"]


# ══ 관리자 경로 오류 status (Q01-F 확장) ══
# 선언한 400·404·409를 실제로 관찰한다. 선언·관찰 대조는 tests/test_zz_declared_responses.py.

ADMIN_LISTS = (
    "categories",
    "price-sources",
    "prices",
    "product-groups",
    "products",
    "promotions",
    "regions",
    "store-products",
    "stores",
)


def test_admin_lists_reject_broken_cursor(api: Api) -> None:
    w = api.world()
    needs_store = {"prices", "store-products"}
    for kind in ADMIN_LISTS:
        params = {"cursor": "abc"} | ({"store_id": w.store} if kind in needs_store else {})
        r = api.client.get(f"{ADMIN}/{kind}", params=params)
        assert error_of(r)[:2] == (400, "BAD_REQUEST"), kind


def test_unknown_ids_are_404(api: Api) -> None:
    missing = uuid.uuid4()
    for kind in ("price-sources", "prices", "promotions"):
        assert error_of(api.client.get(f"{ADMIN}/{kind}/{missing}"))[:2] == (404, "NOT_FOUND")
    for kind in ("product-groups", "promotions"):
        r = api.patch(kind, str(missing), {"active": False})
        assert error_of(r)[:2] == (404, "NOT_FOUND"), kind


def test_product_group_rename_into_existing_name_conflicts(api: Api) -> None:
    category = api.category()
    api.ok(api.post("product-groups", {"category_id": category, "name": "봉지 라면"}))
    other = api.group(category)
    r = api.patch("product-groups", other, {"name": "봉지 라면"})
    assert error_of(r)[:2] == (409, "CONFLICT")


@pytest.mark.parametrize("action", ["create", "update"])
def test_promotion_retry_mapping(api: Api, monkeypatch: pytest.MonkeyPatch, action: str) -> None:
    from app.modules.promotion import service as promotion_service

    w = api.world()
    promo = api.promotion(w)

    def serialization_failure(*_: Any, **__: Any) -> None:
        raise psycopg.errors.SerializationFailure("could not serialize access")

    monkeypatch.setattr(promotion_service, action, serialization_failure)
    if action == "create":
        r = api.post(
            "promotions", {"store_id": w.store, "source_id": w.source, "title": "주말 특가"}
        )
    else:
        r = api.patch("promotions", promo["id"], {"title": "평일 특가"})
    assert error_of(r)[:2] == (409, "CONFLICT") and types_of(r) == ["retry"]


def test_admin_only_and_no_store(api_login: ApiLogin) -> None:
    settings = Settings.model_validate(
        {"database_url": SecretStr(api_login.url), "cors_allowed_origins": ""}
    )
    with TestClient(create_app(settings)) as client:
        for method, path in (
            ("get", "/prices?store_id=" + str(uuid.uuid4())),
            ("post", "/prices"),
            ("get", "/promotions"),
            ("post", f"/promotions/{uuid.uuid4()}/confirm-period"),
            ("get", "/price-sources"),
        ):
            r = client.request(method, f"{ADMIN}{path}")
            assert r.status_code == 401, path
            assert r.headers["cache-control"] == "no-store"


# ══ 계약: 런타임 응답 ↔ 생성 스냅숏 (Q01-F S2-1) ══

SNAPSHOT = Path(__file__).parents[4] / "packages" / "api-client" / "openapi.json"
CONTRACT_MODELS: dict[str, type[BaseModel]] = {
    "PriceAdmin": PriceAdmin,
    "PeriodConfirmed": PeriodConfirmed,
    "ErrorResponse": ErrorResponse,
}


def assert_declared(method: str, template: str, r: Response) -> str:
    """응답 status가 스냅숏에 선언돼 있고 본문이 선언한 스키마를 따르는지. 스키마 이름을 준다."""
    spec: dict[str, Any] = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    responses: dict[str, Any] = spec["paths"][f"{ADMIN}/{template}"][method]["responses"]
    declared = responses.get(str(r.status_code))
    assert declared is not None, (template, r.status_code, sorted(responses))
    ref: str = declared["content"]["application/json"]["schema"]["$ref"]
    name = ref.rsplit("/", 1)[1]
    schema: dict[str, Any] = spec["components"]["schemas"][name]
    body: dict[str, Any] = r.json()
    assert set(schema.get("required", [])) <= set(body) <= set(schema["properties"]), name
    CONTRACT_MODELS[name].model_validate(body)
    return name


def test_price_create_responses_match_snapshot(api: Api) -> None:
    w = api.world()
    body = api.price_body(w, sale_price="0001290")
    created = api.post("prices", body)
    assert created.status_code == 201 and created.json()["sale_price"] == "1290"
    assert assert_declared("post", "prices", created) == "PriceAdmin"
    replay = api.post("prices", body)
    assert replay.status_code == 200 and replay.json() == created.json()
    assert assert_declared("post", "prices", replay) == "PriceAdmin"
    mismatch = api.post("prices", {**body, "sale_price": "1300"})
    assert types_of(mismatch) == ["idempotency_mismatch"]
    assert assert_declared("post", "prices", mismatch) == "ErrorResponse"
    number = api.post("prices", {**api.price_body(w), "sale_price": 1290})
    assert number.status_code == 422
    assert assert_declared("post", "prices", number) == "ErrorResponse"


def test_price_correct_responses_match_snapshot(api: Api) -> None:
    w = api.world()
    original = api.ok_price(w)
    template = "prices/{price_id}/correct"
    body = {**api.price_body(w, sale_price="1300"), "idempotency_key": f"q01f:{uuid.uuid4().hex}"}
    body.pop("store_product_id")
    created = api.post(f"prices/{original['id']}/correct", body)
    assert created.status_code == 201
    assert assert_declared("post", template, created) == "PriceAdmin"
    replay = api.post(f"prices/{original['id']}/correct", body)
    assert replay.status_code == 200 and replay.json() == created.json()
    assert assert_declared("post", template, replay) == "PriceAdmin"
    missing = api.post(f"prices/{uuid.uuid4()}/correct", body)
    assert missing.status_code == 404
    assert assert_declared("post", template, missing) == "ErrorResponse"
    other = api.ok_price(w, sale_price="1500")
    api.ok(api.revoke(other["id"]), 200)
    revoked = api.correct(other["id"], api.price_body(w, sale_price="1600"))
    assert types_of(revoked) == ["revoked"] and revoked.status_code == 409
    assert assert_declared("post", template, revoked) == "ErrorResponse"


def test_confirm_period_responses_match_snapshot(api: Api) -> None:
    w = api.world()
    promo = api.promotion(w)
    template = "promotions/{promotion_id}/confirm-period"
    body = {
        "valid_from": "2026-12-08T00:00:00+09:00",
        "valid_until": "2026-12-14T00:00:00+09:00",
        "idempotency_key": f"q01f:{uuid.uuid4().hex}",
    }
    created = api.post(f"promotions/{promo['id']}/confirm-period", body)
    assert created.status_code == 201
    assert assert_declared("post", template, created) == "PeriodConfirmed"
    replay = api.post(f"promotions/{promo['id']}/confirm-period", body)
    assert replay.status_code == 200 and replay.json() == created.json()
    assert assert_declared("post", template, replay) == "PeriodConfirmed"
    again = api.post(
        f"promotions/{promo['id']}/confirm-period",
        {**body, "idempotency_key": f"q01f:{uuid.uuid4().hex}"},
    )
    assert again.status_code == 409 and types_of(again) == ["already_confirmed"]
    assert assert_declared("post", template, again) == "ErrorResponse"
    missing = api.post(
        f"promotions/{uuid.uuid4()}/confirm-period",
        body | {"idempotency_key": f"q01f:{uuid.uuid4().hex}"},
    )
    assert missing.status_code == 404
    assert assert_declared("post", template, missing) == "ErrorResponse"
