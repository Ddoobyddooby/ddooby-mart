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

from tests.db.conftest import ApiLogin, Connect
from tests.db.test_price_api import client_for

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


def _procedure() -> dict[str, str]:
    """문서 "이관 전 정리 절차" 블록의 문(A~D)을 psycopg 매개변수 형태로."""
    text = SCHEMA_DOC.read_text(encoding="utf-8")
    start = text.index("```sql", text.index("**이관 전 정리 절차**")) + len("```sql")
    block = text[start : text.index("```", start)]
    statements: dict[str, str] = {}
    for chunk in block.split(";"):
        body = chunk.strip()
        if not body:
            continue
        label = body.split(")", 1)[0].removeprefix("-- ")
        for name in ("admin", "bad", "promotion"):
            body = body.replace(f":'{name}'", f"%({name})s")
        statements[label] = body
    assert sorted(statements) == ["A", "B", "C", "D"], statements
    return statements


def _apply(url: str, label: str, **params: object) -> None:
    with psycopg.connect(url) as conn:
        conn.execute(sql.SQL(_procedure()[label]), params)  # pyright: ignore[reportArgumentType]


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
        "user": user,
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
    assert _found(t07_db) == [0] * 6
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
        ("promotion_link", 4, "price_records_promotion_iff_type"),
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


OUT_OF_RANGE_END = "2100-01-01T03:00:00Z"


@pytest.mark.parametrize("kind", ["promotion_link", "period_range"])
@pytest.mark.parametrize("action", ["correct", "revoke", "none"])
def test_t08_current_record_rules_after_documented_cleanup(
    t07_db: str, kind: str, action: str
) -> None:
    """현재 기록만 보는 규칙(재리뷰 1 claude-main 결정).
    문서 절차로 정정하거나 철회하면 위반 행은 과거가 되어 그대로 남고 migration이 통과한다.
    그대로 두면 이름 붙은 제약으로 실패한다."""
    with psycopg.connect(t07_db) as conn:
        w = _world(conn)
        values: dict[str, object] = (
            {"promotion_id": w["promotion"]}
            if kind == "promotion_link"
            else {"valid_until": OUT_OF_RANGE_END}
        )
        bad = _price(conn, w, **values)
    assert _found(t07_db) == [0, 0, 0, 0, 1, 0]
    if action == "none":
        with pytest.raises(psycopg.Error) as caught:
            _run(t07_db, T08)
        expected = (
            "price_records_promotion_iff_type"
            if kind == "promotion_link"
            else "price_records_period_range"
        )
        assert caught.value.diag.constraint_name == expected
        return
    if action == "correct":
        _apply(t07_db, "A" if kind == "promotion_link" else "B", bad=bad, admin=w["admin"])
    else:
        _apply(t07_db, "C", bad=bad, admin=w["admin"])
    assert _found(t07_db) == [0] * 6
    _run(t07_db, T08)
    with psycopg.connect(t07_db) as conn:
        row = conn.execute(
            "select promotion_id, valid_until, superseded_at is not null, revoked_at is not null"
            " from app.price_records where id = %s",
            (bad,),
        ).fetchone()
        current = conn.execute(
            "select promotion_id, valid_until from app.price_records"
            " where superseded_at is null and revoked_at is null"
        ).fetchall()
    assert row is not None
    # 과거 행은 원래 모양 그대로
    assert (row[0] is not None) == (kind == "promotion_link")
    assert (row[1] is not None) == (kind == "period_range")
    assert (row[2], row[3]) == ((True, False) if action == "correct" else (False, True))
    assert current == ([(None, None)] if action == "correct" else [])


@pytest.mark.parametrize("deactivate", [True, False])
def test_t08_active_promotion_out_of_range(t07_db: str, deactivate: bool) -> None:
    with psycopg.connect(t07_db) as conn:
        w = _world(conn)
        promo = conn.execute(
            "insert into app.promotions (store_id, source_id, title, valid_until)"
            " values (%s, %s, '긴 행사', %s) returning id",
            (w["store"], w["source"], OUT_OF_RANGE_END),
        ).fetchone()
    assert promo
    assert _found(t07_db) == [0, 0, 0, 0, 0, 1]
    if not deactivate:
        with pytest.raises(psycopg.Error) as caught:
            _run(t07_db, T08)
        assert caught.value.diag.constraint_name == "promotions_period_range"
        return
    _apply(t07_db, "D", promotion=promo[0])
    _run(t07_db, T08)
    with psycopg.connect(t07_db) as conn:
        assert conn.execute(
            "select active from app.promotions where id = %s", (promo[0],)
        ).fetchone() == (False,)


def test_migrated_boundary_period_can_be_resent_in_correction(
    t07_db: str, api_login: ApiLogin
) -> None:
    """이관된 경계 값(2000-01-01Z 시작, 2099-12-31T23:59:59.999999Z 끝)을 그대로 다시 보내는 정정이
    통과한다(재리뷰 1 S2-R3)."""
    start, end = "2000-01-01T00:00:00Z", "2099-12-31T23:59:59.999999Z"
    with psycopg.connect(t07_db) as conn:
        w = _world(conn)
        original = _price(conn, w, valid_from=start, valid_until=end)
    _run(t07_db, T08)
    params = conninfo_to_dict(api_login.url)
    params["dbname"] = str(conninfo_to_dict(t07_db)["dbname"])
    login = ApiLogin(role=api_login.role, url=make_conninfo(**params))  # pyright: ignore[reportArgumentType]
    with client_for(login, w["user"]) as client:
        stored = client.get(f"/api/v1/admin/prices/{original}").json()
        assert (stored["valid_from"], stored["valid_until"]) == ("2000-01-01T00:00:00Z", end)
        body = {
            "price_type": "REGULAR",
            "sale_price": "1190",
            "source_id": str(w["source"]),
            "observed_at": stored["observed_at"],
            "valid_from": stored["valid_from"],
            "valid_until": stored["valid_until"],
            "idempotency_key": f"t08-up:{uuid.uuid4().hex}",
        }
        r = client.post(f"/api/v1/admin/prices/{original}/correct", json=body)
        assert r.status_code == 201, r.text
        assert (r.json()["valid_from"], r.json()["valid_until"]) == (stored["valid_from"], end)
