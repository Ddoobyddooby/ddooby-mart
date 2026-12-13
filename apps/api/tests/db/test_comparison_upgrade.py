"""T09 리뷰 1차 회귀: T07 상태에 직접 SQL로 넣은 데이터 → T08 migration → app_api 로더 → 계산.

- codex S1-1: 500mL 상품에 120g 가격이 붙은 행(T08 관리자 입력은 규격을 복사하므로 직접 입력·이관
  행에서만 생긴다)이 UNIT·SIMILAR 통계에 들어가지 않는다. FRESH 1망 후보는 비교 불가 후보다.
  같은 차원의 100g·100mL 비교는 그대로다
- codex S2-1: 해석할 수 없는 시각(infinity·10000년)이 있는 철회 행이 로더 전체를 막지 않는다
"""

import secrets
import uuid
from collections.abc import Iterator
from datetime import timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.modules.comparison.engine import compare
from app.modules.comparison.loader import load_comparison_input
from app.modules.comparison.model import (
    Bucket,
    ComparisonResult,
    ComparisonType,
    Exclusion,
    SampleStatus,
)
from app.modules.comparison.output import decimal2
from tests.comparison.factories import N
from tests.db.conftest import ApiLogin, Connect

MIGRATIONS = Path(__file__).resolve().parents[4] / "supabase" / "migrations"
BEFORE = [
    MIGRATIONS / "20261211090000_t04_domain_schema.sql",
    MIGRATIONS / "20261211120000_t06_catalog_rules.sql",
    MIGRATIONS / "20261212090000_t07_product_rules.sql",
]
T08 = MIGRATIONS / "20261213090000_t08_price_rules.sql"
OBSERVED = N - timedelta(hours=1)
UNIT, SIMILAR, EXACT = ComparisonType.UNIT, ComparisonType.SIMILAR, ComparisonType.EXACT
REG = Bucket.REGULAR


def _run(url: str, path: Path) -> None:
    with psycopg.connect(url) as conn:
        conn.execute(sql.SQL(path.read_text(encoding="utf-8")))  # pyright: ignore[reportArgumentType]


@pytest.fixture
def t07_db(migration_connect: Connect) -> Iterator[str]:
    name = f"ddooby_t09_upgrade_{secrets.token_hex(4)}"
    with migration_connect() as admin:
        admin.autocommit = True
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
        params = conninfo_to_dict(admin.info.dsn)
        params.update(dbname=name, password=admin.info.password)
    url = make_conninfo(**params)  # pyright: ignore[reportArgumentType]
    try:
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute("create schema auth")
            conn.execute("create table auth.users (id uuid primary key)")
        for path in BEFORE:
            _run(url, path)
        yield url
    finally:
        with migration_connect() as admin:
            admin.autocommit = True
            admin.execute(
                sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(name))
            )


class _World:
    def __init__(self, conn: psycopg.Connection[tuple[Any, ...]]) -> None:
        self.conn = conn
        user = uuid.uuid4()
        conn.execute("insert into auth.users (id) values (%s)", (user,))
        self.admin = self.one(
            "insert into app.admin_users (user_id) values (%s) returning id", user
        )
        self.region = self.one(
            "insert into app.regions (code, name) values ('r1', '지역') returning id"
        )
        self.store = self.one(
            "insert into app.stores (region_id, name) values (%s, '마트') returning id", self.region
        )
        category = self.one(
            "insert into app.categories (code, name, base_quantity, base_unit)"
            " values ('c1', '음료', 100, 'g') returning id"
        )
        self.group = self.one(
            "insert into app.product_groups (category_id, name) values (%s, '음료') returning id",
            category,
        )
        self.source = self.one(
            "insert into app.price_sources (source_type, label, created_by)"
            " values ('MANUAL', '직접 입력', %s) returning id",
            self.admin,
        )

    def one(self, query: str, *params: object) -> Any:
        row = self.conn.execute(sql.SQL(query), params).fetchone()  # pyright: ignore[reportArgumentType]
        assert row
        return row[0]

    def product(self, name: str, **values: object) -> uuid.UUID:
        row: dict[str, object] = {"group_id": self.group, "product_type": "STANDARD", "name": name}
        row.update(values)
        query = sql.SQL("insert into app.products ({}) values ({}) returning id").format(
            sql.SQL(", ").join(sql.Identifier(c) for c in row),
            sql.SQL(", ").join(sql.Placeholder() * len(row)),
        )
        found = self.conn.execute(query, list(row.values())).fetchone()
        assert found
        product_id: uuid.UUID = found[0]
        self.sp = self.one(
            "insert into app.store_products (store_id, product_id) values (%s, %s) returning id",
            self.store,
            product_id,
        )
        self.mapping = getattr(self, "mapping", {})
        self.mapping[product_id] = self.sp
        return product_id

    def price(
        self, product: uuid.UUID, sale: int, quantity: object, unit: str, **kw: object
    ) -> Any:
        row: dict[str, object] = {
            "store_id": self.store,
            "store_product_id": self.mapping[product],
            "source_id": self.source,
            "price_type": "REGULAR",
            "sale_price": sale,
            "quantity": quantity,
            "quantity_unit": unit,
            "observed_at": OBSERVED,
            "idempotency_key": f"t09-up-{uuid.uuid4().hex}",
            "created_by": self.admin,
        }
        row.update(kw)
        query = sql.SQL("insert into app.price_records ({}) values ({}) returning id").format(
            sql.SQL(", ").join(sql.Identifier(c) for c in row),
            sql.SQL(", ").join(sql.Placeholder() * len(row)),
        )
        found = self.conn.execute(query, list(row.values())).fetchone()
        assert found
        return found[0]


def _d2(value: Fraction | None) -> str:
    assert value is not None
    return format(decimal2(value), "f")


def _api(t07_db: str, api_login: ApiLogin) -> str:
    params = conninfo_to_dict(api_login.url)
    params["dbname"] = str(conninfo_to_dict(t07_db)["dbname"])
    return make_conninfo(**params)  # pyright: ignore[reportArgumentType]


def _compare(url: str, product: uuid.UUID, region: uuid.UUID) -> ComparisonResult:
    with psycopg.connect(url) as conn:
        data = load_comparison_input(conn, product, region, N)
    assert data is not None
    return compare(data, N)


def test_s1_1_cross_dimension_records_excluded(t07_db: str, api_login: ApiLogin) -> None:
    with psycopg.connect(t07_db) as conn:
        w = _World(conn)
        p = w.product("기준 500g", quantity=500, quantity_unit="g")
        p_price = w.price(p, 2000, 500, "g")  # 100g당 400
        unit_g = w.product("1kg", quantity=1, quantity_unit="kg")
        unit_g_price = w.price(unit_g, 3000, 1, "kg")  # 100g당 300
        ml = {"base_quantity": 100, "base_unit": "mL"}
        unit_ml = w.product("500mL", quantity=500, quantity_unit="mL", **ml)  # 속성 같음 → UNIT
        bad_unit = w.price(unit_ml, 120, 120, "g")  # 직접 SQL: 상품은 mL, 기록은 g
        similar_ml = w.product("수입 500mL", origin="수입", quantity=500, quantity_unit="mL", **ml)
        bad_similar = w.price(similar_ml, 120, 120, "g")
        net = w.product("1망", product_type="FRESH", origin="국내", quantity=1, quantity_unit="net")
        net_price = w.price(net, 1000, 1, "net")
        liter = w.product("1L", quantity=1, quantity_unit="L", **ml)
        liter_price = w.price(liter, 1500, 1, "L")  # 100mL당 150
    _run(t07_db, T08)
    api = _api(t07_db, api_login)

    result = _compare(api, p, w.region)
    assert result.record(bad_unit).comparison_type == UNIT  # 분류는 유지
    assert result.record(bad_unit).excluded == Exclusion.UNIT_INCOMPATIBLE
    assert result.record(bad_similar).comparison_type == SIMILAR
    assert result.record(bad_similar).excluded == Exclusion.UNIT_INCOMPATIBLE
    assert result.record(net_price).excluded == Exclusion.UNIT_INCOMPATIBLE
    assert result.record(liter_price).excluded == Exclusion.UNIT_INCOMPATIBLE
    unit = result.group(UNIT, REG)
    assert (unit.store_count, unit.representatives) == (1, (unit_g_price,))
    assert _d2(unit.single) == "300.00"
    assert result.group(SIMILAR, REG).sample == SampleStatus.NONE
    assert _d2(result.group(EXACT, REG).single) == "400.00"
    assert result.record(p_price).excluded is None
    comparable = {d.product_id: d.comparable for d in result.similar}
    assert comparable == {similar_ml: False, net: False}

    by_ml = _compare(api, unit_ml, w.region)  # 100mL 기준 정상 비교
    assert by_ml.record(bad_unit).excluded == Exclusion.UNIT_INCOMPATIBLE  # 규격이 상품과 다름
    ml_unit = by_ml.group(UNIT, REG)
    assert (ml_unit.representatives, _d2(ml_unit.single)) == (
        (liter_price,),
        "150.00",
    )
    assert by_ml.record(p_price).excluded == Exclusion.UNIT_INCOMPATIBLE  # g 상품


@pytest.mark.parametrize(
    ("column", "value"),
    [("valid_until", "infinity"), ("observed_at", "10000-01-01T00:00:00Z")],
)
def test_s2_1_unreadable_time_does_not_block(
    t07_db: str, api_login: ApiLogin, column: str, value: str
) -> None:
    with psycopg.connect(t07_db) as conn:
        w = _World(conn)
        p = w.product("기준 500g", quantity=500, quantity_unit="g")
        normal = w.price(p, 1200, 500, "g")
        odd = w.price(p, 600, 500, "g", **{column: value})
        conn.execute(
            "update app.price_records set revoked_at = now(), revoked_by = %s,"
            " revoke_reason = '오입력' where id = %s",
            (w.admin, odd),
        )
    _run(t07_db, T08)  # 철회된 행은 T08 현재 기록 CHECK 밖이라 남는다
    result = _compare(_api(t07_db, api_login), p, w.region)
    assert result.record(odd).excluded == Exclusion.REVOKED
    assert result.group(EXACT, REG).representatives == (normal,)
