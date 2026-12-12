"""T08 migration을 T07까지의 데이터가 있는 DB에 적용하는 경로 (T07 업그레이드 테스트와 같은 방식).

같은 클러스터에 임시 데이터베이스를 만들어 T04 → T06 → T07 → 기존 데이터 → T08 순으로 적용한다.
공유 DB(postgres)는 건드리지 않고 임시 DB는 끝에 지운다. 운영 이관 전 확인 쿼리는 docs/db/schema.md
"T08 이관 전 확인"에 있고, 여기서 실패하는 데이터가 그 쿼리에 걸리는 데이터다.
"""

import secrets
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.types.json import Jsonb

from tests.db.conftest import Connect

MIGRATIONS = Path(__file__).resolve().parents[4] / "supabase" / "migrations"
BEFORE = [
    MIGRATIONS / "20261211090000_t04_domain_schema.sql",
    MIGRATIONS / "20261211120000_t06_catalog_rules.sql",
    MIGRATIONS / "20261212090000_t07_product_rules.sql",
]
T08 = MIGRATIONS / "20261213090000_t08_price_rules.sql"
SCHEMA_DOC = MIGRATIONS.parents[1] / "docs" / "db" / "schema.md"
TAB, IDEO = chr(9), chr(0x3000)
OBSERVED = "2026-12-11T09:00:00+09:00"


def _run(url: str, path: Path) -> None:
    with psycopg.connect(url) as conn:  # 한 트랜잭션: 실패하면 아무것도 남지 않는다
        conn.execute(sql.SQL(path.read_text(encoding="utf-8")))  # pyright: ignore[reportArgumentType]


def _check_queries() -> list[str]:
    text = SCHEMA_DOC.read_text(encoding="utf-8")
    start = text.index("```sql", text.index("### T08 이관 전 확인")) + len("```sql")
    block = text[start : text.index("```", start)]
    return [q.strip() for q in block.split(";") if q.strip()]


def _found(url: str) -> list[int]:
    """문서의 확인 쿼리 1)~4) 각각의 행 수."""
    with psycopg.connect(url) as conn:
        return [
            len(conn.execute(sql.SQL(q)).fetchall())  # pyright: ignore[reportArgumentType]
            for q in _check_queries()
        ]


@pytest.fixture
def t07_db(migration_connect: Connect) -> Iterator[str]:
    name = f"ddooby_t08_upgrade_{secrets.token_hex(4)}"
    with migration_connect() as admin:
        admin.autocommit = True
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
        base = admin.info.dsn
        password = admin.info.password
    params = conninfo_to_dict(base)
    params.update(dbname=name, password=password)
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


def _world(conn: psycopg.Connection[tuple[Any, ...]]) -> dict[str, Any]:
    def one(query: str, params: tuple[object, ...] = ()) -> Any:
        row = conn.execute(sql.SQL(query), params).fetchone()  # pyright: ignore[reportArgumentType]
        assert row
        return row[0]

    user = uuid.uuid4()
    conn.execute("insert into auth.users (id) values (%s)", (user,))
    admin = one("insert into app.admin_users (user_id) values (%s) returning id", (user,))
    region = one("insert into app.regions (code, name) values ('r1', '지역') returning id")
    store = one(
        "insert into app.stores (region_id, name) values (%s, '마트') returning id", (region,)
    )
    category = one(
        "insert into app.categories (code, name, base_quantity, base_unit)"
        " values ('c1', '라면', 100, 'g') returning id"
    )
    group = one(
        "insert into app.product_groups (category_id, name) values (%s, '라면') returning id",
        (category,),
    )
    product = one(
        "insert into app.products (group_id, product_type, name, quantity, quantity_unit)"
        " values (%s, 'STANDARD', '신라면', 120, 'g') returning id",
        (group,),
    )
    sp = one(
        "insert into app.store_products (store_id, product_id) values (%s, %s) returning id",
        (store, product),
    )
    source = one(
        "insert into app.price_sources (source_type, label, created_by)"
        " values ('MANUAL', %s, %s) returning id",
        (TAB + "직접" + "   " + "입력" + IDEO, admin),
    )
    promotion = one(
        "insert into app.promotions (store_id, source_id, title, description)"
        " values (%s, %s, %s, %s) returning id",
        (store, source, " 주말  특가 ", IDEO),
    )
    return {
        "admin": admin,
        "store": store,
        "sp": sp,
        "source": source,
        "promotion": promotion,
    }


def _price(conn: psycopg.Connection[tuple[Any, ...]], w: dict[str, Any], **values: object) -> Any:
    row: dict[str, object] = {
        "store_id": w["store"],
        "store_product_id": w["sp"],
        "source_id": w["source"],
        "price_type": "REGULAR",
        "sale_price": 1290,
        "quantity": 120,
        "quantity_unit": "g",
        "observed_at": OBSERVED,
        "idempotency_key": f"t08-up-{uuid.uuid4().hex}",
        "created_by": w["admin"],
        **values,
    }
    query = sql.SQL("insert into app.price_records ({}) values ({}) returning id").format(
        sql.SQL(", ").join(sql.Identifier(c) for c in row),
        sql.SQL(", ").join(sql.Placeholder() * len(row)),
    )
    found = conn.execute(query, list(row.values())).fetchone()
    assert found
    return found[0]


def test_t08_normalizes_text_and_keeps_valid_prices(t07_db: str) -> None:
    with psycopg.connect(t07_db) as conn:
        w = _world(conn)
        _price(conn, w)
        _price(conn, w, observed_at="2026-12-12T09:00:00+09:00")  # 다른 관측일
        _price(conn, w, price_type="MEMBER", conditions=Jsonb({"description": "회원"}))
    assert _found(t07_db) == [0, 0, 0, 0]
    _run(t07_db, T08)
    with psycopg.connect(t07_db) as conn:
        label = conn.execute(
            "select label from app.price_sources where id = %s", (w["source"],)
        ).fetchone()
        promo = conn.execute(
            "select title, description, replaces_id, confirm_key from app.promotions where id = %s",
            (w["promotion"],),
        ).fetchone()
        count = conn.execute("select count(*) from app.price_records").fetchone()
    assert label == ("직접 입력",)
    assert promo == ("주말 특가", None, None, None)
    assert count == (3,)


@pytest.mark.parametrize(
    ("bad", "query_index", "constraint"),
    [
        ("duplicate", 3, "price_records_duplicate_current"),
        ("conditions", 2, "price_records_conditions_by_type"),
        ("pack_count", 1, "price_records_pack_count_range"),
        ("promotion_link", 1, "price_records_promotion_iff_type"),
    ],
)
def test_t08_fails_on_data_it_cannot_fix(
    t07_db: str, bad: str, query_index: int, constraint: str
) -> None:
    with psycopg.connect(t07_db) as conn:
        w = _world(conn)
        _price(conn, w)
        if bad == "duplicate":
            _price(conn, w, observed_at="2026-12-11T22:00:00+09:00", source_id=w["source"])
        elif bad == "promotion_link":  # T04는 비행사가의 행사 연결을 막지 않았다
            _price(conn, w, promotion_id=w["promotion"], sale_price=1000)
        elif bad == "conditions":
            _price(conn, w, price_type="CARD", sale_price=1000)
        else:
            _price(conn, w, pack_count=1000, sale_price=1000)
    found = _found(t07_db)
    assert found[query_index] > 0 and sum(found) == found[query_index], found
    with pytest.raises(psycopg.Error) as caught:
        _run(t07_db, T08)
    assert caught.value.diag.constraint_name == constraint
    with psycopg.connect(t07_db) as conn:  # 롤백되어 T08 객체가 남지 않는다
        column = conn.execute(
            "select 1 from information_schema.columns where table_schema = 'app'"
            " and table_name = 'promotions' and column_name = 'replaces_id'"
        ).fetchone()
    assert column is None
