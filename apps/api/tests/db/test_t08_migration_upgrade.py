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
from psycopg.types.string import TextLoader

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
    """문서의 확인 쿼리 1)~8) 각각의 행 수. 8)이 찾는 ±infinity·10000년 값은 Python datetime으로
    읽을 수 없으므로 시각을 문자열로 받는다(행 수만 센다)."""
    with psycopg.connect(url) as conn:
        conn.adapters.register_loader("timestamptz", TextLoader)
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
    assert _found(t07_db) == [0] * 8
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


LO, HI_EXCLUDED = "2000-01-01T00:00:00Z", "2100-01-01T00:00:00Z"
LAST = "2099-12-31T23:59:59.999999Z"
BEFORE_LO = "1999-12-31T23:59:59.999999Z"
# 범위 밖 기간(한쪽만 있는 경우 포함, 재리뷰 2 codex S1-R2)
BAD_PERIODS = {
    "start_only_after": {"valid_from": HI_EXCLUDED},
    "end_only_before": {"valid_until": BEFORE_LO},
    "end_only_after": {"valid_until": "2100-01-01T03:00:00Z"},
    "start_only_before": {"valid_from": BEFORE_LO},
}


def _api_client(t07_db: str, api_login: ApiLogin, user: Any) -> Any:
    params = conninfo_to_dict(api_login.url)
    params["dbname"] = str(conninfo_to_dict(t07_db)["dbname"])
    login = ApiLogin(role=api_login.role, url=make_conninfo(**params))  # pyright: ignore[reportArgumentType]
    return client_for(login, user)


def _row(url: str, query: str, params: tuple[object, ...]) -> tuple[Any, ...] | None:
    with psycopg.connect(url) as conn:
        return conn.execute(sql.SQL(query), params).fetchone()  # pyright: ignore[reportArgumentType]


def _price_count(url: str) -> int:
    row = _row(url, "select count(*) from app.price_records", ())
    assert row is not None
    return int(row[0])


@pytest.mark.parametrize("kind", ["promotion_link", *BAD_PERIODS])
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
            {"promotion_id": w["promotion"]} if kind == "promotion_link" else {**BAD_PERIODS[kind]}
        )
        bad = _price(conn, w, **values)
    shape = "select promotion_id, valid_from, valid_until from app.price_records where id = %s"
    original_shape = _row(t07_db, shape, (bad,))
    assert _found(t07_db) == [0, 0, 0, 0, 1, 0, 0, 0]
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
    assert _found(t07_db) == [0] * 8
    _run(t07_db, T08)
    # 과거 행은 원래 모양 그대로
    assert _row(t07_db, shape, (bad,)) == original_shape
    state = _row(
        t07_db,
        "select superseded_at is not null, revoked_at is not null from app.price_records"
        " where id = %s",
        (bad,),
    )
    assert state == ((True, False) if action == "correct" else (False, True))
    with psycopg.connect(t07_db) as conn:
        current = conn.execute(
            "select promotion_id, valid_from, valid_until from app.price_records"
            " where superseded_at is null and revoked_at is null"
        ).fetchall()
    assert current == ([(None, None, None)] if action == "correct" else [])


@pytest.mark.parametrize("kind", ["start_only_after", "end_only_before", "end_only_after"])
@pytest.mark.parametrize("with_price", [False, True])
@pytest.mark.parametrize("cleanup", [True, False])
def test_t08_out_of_range_promotion(
    t07_db: str, api_login: ApiLogin, kind: str, with_price: bool, cleanup: bool
) -> None:
    """범위 밖 기간의 활성 행사(한쪽 기간 포함)와 거기 연결된 현재 행사가.
    정리는 행사가 C(철회) → 행사 D(비활성화). B는 행사가를 정정하지 않는다(재리뷰 2 S3-R2-1)."""
    with psycopg.connect(t07_db) as conn:
        w = _world(conn)
        period = BAD_PERIODS[kind]
        query = sql.SQL(
            "insert into app.promotions (store_id, source_id, title, {})"
            " values (%s, %s, '긴 행사', %s) returning id"
        ).format(sql.Identifier(next(iter(period))))
        row = conn.execute(query, (w["store"], w["source"], next(iter(period.values())))).fetchone()
        assert row
        promo = row[0]
        price = (
            _price(conn, w, price_type="PROMOTION", promotion_id=promo, **period)
            if with_price
            else None
        )
    assert _found(t07_db) == [0, 0, 0, 0, 1 if with_price else 0, 1, 0, 0]
    if not cleanup:
        with pytest.raises(psycopg.Error) as caught:
            _run(t07_db, T08)
        # 가격 제약이 행사 제약보다 먼저 추가된다
        expected = "price_records_period_range" if with_price else "promotions_period_range"
        assert caught.value.diag.constraint_name == expected
        return
    if price is not None:
        before = _price_count(t07_db)
        _apply(t07_db, "B", bad=price, admin=w["admin"])  # 행사가에는 아무것도 하지 않는다
        assert _price_count(t07_db) == before
        _apply(t07_db, "C", bad=price, admin=w["admin"])
    _apply(t07_db, "D", promotion=promo)
    assert _found(t07_db) == [0] * 8
    _run(t07_db, T08)
    with _api_client(t07_db, api_login, w["user"]) as client:
        r = client.patch(f"/api/v1/admin/promotions/{promo}", json={"active": True})
        assert r.status_code == 422, r.text
        detail = r.json()["error"]["details"][0]
        assert (detail["loc"], detail["type"]) == (["body", "active"], "range")
        r = client.post(
            "/api/v1/admin/prices",
            json={
                "store_product_id": str(w["sp"]),
                "price_type": "PROMOTION",
                "promotion_id": str(promo),
                "sale_price": "990",
                "source_id": str(w["source"]),
                "observed_at": OBSERVED,
                "idempotency_key": f"t08-up:{uuid.uuid4().hex}",
            },
        )
        assert r.status_code == 422, r.text
        assert r.json()["error"]["details"][0]["type"] == "inactive"


@pytest.mark.parametrize("cleanup", [True, False])
def test_t08_current_observed_at_after_2100(t07_db: str, cleanup: bool) -> None:
    """같은 패턴 점검: observed_at은 하한만 모든 행에 있었다. 현재 기록의 상한도 막는다."""
    with psycopg.connect(t07_db) as conn:
        w = _world(conn)
        bad = _price(conn, w, observed_at=HI_EXCLUDED)
    assert _found(t07_db) == [0, 0, 0, 0, 0, 0, 1, 0]
    if not cleanup:
        with pytest.raises(psycopg.Error) as caught:
            _run(t07_db, T08)
        assert caught.value.diag.constraint_name == "price_records_observed_at_max"
        return
    _apply(t07_db, "C", bad=bad, admin=w["admin"])
    assert _found(t07_db) == [0] * 8
    _run(t07_db, T08)


@pytest.mark.parametrize(
    "period",
    [
        {"valid_from": LO, "valid_until": LAST},
        {"valid_from": LO},
        {"valid_until": LAST},
    ],
    ids=["both", "start_only", "end_only"],
)
def test_migrated_boundary_period_can_be_resent_in_correction(
    t07_db: str, api_login: ApiLogin, period: dict[str, str]
) -> None:
    """이관된 경계 값(한쪽만 있는 기간 포함)을 그대로 다시 보내는 정정이 통과한다(재리뷰 1·2)."""
    with psycopg.connect(t07_db) as conn:
        w = _world(conn)
        original = _price(conn, w, **period)
    assert _found(t07_db) == [0] * 8
    _run(t07_db, T08)
    with _api_client(t07_db, api_login, w["user"]) as client:
        stored = client.get(f"/api/v1/admin/prices/{original}").json()
        assert stored["state"] == "CURRENT"
        assert stored["valid_from"] == period.get("valid_from")
        assert stored["valid_until"] == period.get("valid_until")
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
        assert (r.json()["valid_from"], r.json()["valid_until"]) == (
            stored["valid_from"],
            stored["valid_until"],
        )


@pytest.mark.parametrize(
    ("case", "column"),
    [
        ("observed_at_infinity_revoked", "observed_at"),
        ("valid_from_minus_infinity_corrected", "valid_from"),
        ("observed_at_year_10000_current", "observed_at"),
        ("inactive_promotion_year_10000", "valid_until"),
    ],
)
def test_t08_check_8_finds_unreadable_timestamps(t07_db: str, case: str, column: str) -> None:
    """8)은 정정·철회·비활성 행까지 API가 읽을 수 없는 시각(±infinity, 10000년)을 찾는다
    (재리뷰 3 codex S2-R4). 정상 데이터에서 0행인 것은 다른 테스트의 [0] * 8이 확인한다."""
    with psycopg.connect(t07_db) as conn:
        w = _world(conn)
        _price(conn, w)  # 정상 행은 잡히지 않는다
        if case == "inactive_promotion_year_10000":
            row = conn.execute(
                "insert into app.promotions (store_id, source_id, title, valid_until, active)"
                " values (%s, %s, '먼 행사', '10000-01-01T00:00:00Z', false) returning id",
                (w["store"], w["source"]),
            ).fetchone()
            assert row
            target = row[0]
        elif case == "observed_at_infinity_revoked":
            target = _price(conn, w, observed_at="infinity", sale_price=990)
        elif case == "valid_from_minus_infinity_corrected":
            target = _price(conn, w, valid_from="-infinity", sale_price=990)
        else:
            target = _price(conn, w, observed_at="10000-01-01T00:00:00Z", sale_price=990)
    if case == "observed_at_infinity_revoked":
        _apply(t07_db, "C", bad=target, admin=w["admin"])
    elif case == "valid_from_minus_infinity_corrected":
        _apply(t07_db, "B", bad=target, admin=w["admin"])
    with psycopg.connect(t07_db) as conn:
        rows = conn.execute(sql.SQL(_check_queries()[7])).fetchall()  # pyright: ignore[reportArgumentType]
    # 과거 행(철회·정정된 원본)과 비활성 행사도 잡는다. 정정본(기간 null)과 정상 행은 잡지 않는다
    assert [(str(r[1]), r[2]) for r in rows] == [(str(target), column)]


def test_documented_a_then_b_for_link_and_period(t07_db: str) -> None:
    """행사 연결과 범위 밖 기간을 함께 가진 비행사가: A 다음 A가 만든 기록에 B(재리뷰 3 참고)."""
    with psycopg.connect(t07_db) as conn:
        w = _world(conn)
        bad = _price(conn, w, promotion_id=w["promotion"], valid_until="2100-01-01T03:00:00Z")
    _apply(t07_db, "A", bad=bad, admin=w["admin"])
    assert _found(t07_db)[4] == 1  # A만으로는 기간이 남는다
    row = _row(t07_db, "select id from app.price_records where supersedes_id = %s", (bad,))
    assert row
    _apply(t07_db, "B", bad=row[0], admin=w["admin"])
    assert _found(t07_db) == [0] * 8
    _run(t07_db, T08)
