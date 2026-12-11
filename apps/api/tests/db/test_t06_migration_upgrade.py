"""T06 migration을 T04 데이터가 있는 DB에 적용하는 경로 (T06 리뷰 5차, codex S2-R3).

같은 클러스터에 임시 데이터베이스를 만들어
T04 migration → 비정규 데이터 → T06 migration 순으로 적용한다.
공유 DB(postgres)의 상태는 건드리지 않는다. 임시 DB는 끝에 지운다.
Supabase의 auth 스키마는 없으므로 T04가 참조하는 auth.users만 최소로 만든다.
"""

import secrets
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.core.cursor import CURSOR_MAX
from tests.db.conftest import ApiLogin, Connect
from tests.db.test_catalog_api import make_client

MIGRATIONS = Path(__file__).resolve().parents[4] / "supabase" / "migrations"
T04 = MIGRATIONS / "20261211090000_t04_domain_schema.sql"
T06 = MIGRATIONS / "20261211120000_t06_catalog_rules.sql"

SP = " "
TAB, LF, NBSP, FS, IDEO = chr(9), chr(10), chr(0xA0), chr(0x1C), chr(0x3000)


def _url(base: str, dbname: str) -> str:
    params = conninfo_to_dict(base)
    params["dbname"] = dbname
    return make_conninfo(**params)  # pyright: ignore[reportArgumentType]


@pytest.fixture
def t04_db(migration_connect: Connect) -> Iterator[str]:
    """T04까지만 적용된 임시 데이터베이스의 migration 역할 접속 문자열."""
    name = f"ddooby_t06_upgrade_{secrets.token_hex(4)}"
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
            conn.execute(sql.SQL(T04.read_text(encoding="utf-8")))  # pyright: ignore[reportArgumentType]
        yield url
    finally:
        with migration_connect() as admin:
            admin.autocommit = True
            admin.execute(
                sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(name))
            )


def _apply_t06(url: str) -> None:
    with psycopg.connect(url) as conn:  # 한 트랜잭션: 실패하면 아무것도 남지 않는다
        conn.execute(sql.SQL(T06.read_text(encoding="utf-8")))  # pyright: ignore[reportArgumentType]


def _scalar_rows(url: str, query: str) -> list[tuple[Any, ...]]:
    with psycopg.connect(url) as conn:
        return conn.execute(sql.SQL(query)).fetchall()  # pyright: ignore[reportArgumentType]


def test_t06_normalizes_t04_data_and_lists_walk(t04_db: str, api_login: ApiLogin) -> None:
    long_padded = SP * 215 + "가" * 100  # 원문 315자, 정리하면 100자
    with psycopg.connect(t04_db) as conn:
        region = conn.execute(
            "insert into app.regions (code, name) values ('r1', %s) returning id",
            (NBSP + "다산" + TAB + TAB + "지구" + IDEO,),
        ).fetchone()
        assert region
        conn.execute("insert into app.regions (code, name) values ('r2', %s)", (long_padded,))
        stores = [
            (long_padded, None),
            ("Tab" + TAB + "Mart", TAB + SP + LF),  # 공백 문자뿐인 주소(T04 btrim은 통과) → null
            ("A" + SP * 4 + "B" + LF, SP + "주소" + SP * 2 + "1" + LF),  # 안쪽 연속 공백은 유지
            ("C" + FS + "D", None),
        ]
        for name, address in stores:
            conn.execute(
                "insert into app.stores (region_id, name, address) values (%s, %s, %s)",
                (region[0], name, address),
            )
        for i, name in enumerate([long_padded, LF + "채소" + SP + SP + "과일" + TAB]):
            conn.execute(
                "insert into app.categories (code, name, base_quantity, base_unit, sort_order)"
                " values (%s, %s, 100, 'g', %s)",
                (f"c{i}", name, i),
            )

    _apply_t06(t04_db)

    assert _scalar_rows(t04_db, "select code, name from app.regions order by code") == [
        ("r1", "다산 지구"),
        ("r2", "가" * 100),
    ]
    assert _scalar_rows(t04_db, "select name, address from app.stores order by name") == [
        ("A B", "주소  1"),
        ("C D", None),
        ("Tab Mart", None),
        ("가" * 100, None),
    ]
    assert _scalar_rows(t04_db, "select name from app.categories order by sort_order") == [
        ("가" * 100,),
        ("채소 과일",),
    ]

    dbname = str(conninfo_to_dict(t04_db)["dbname"])
    login = ApiLogin(role=api_login.role, url=_url(api_login.url, dbname))
    with make_client(login) as client:

        def walk(url: str, params: dict[str, str]) -> list[str]:
            names: list[str] = []
            cursor: str | None = None
            for _ in range(50):
                query: dict[str, str | int] = {**params, "limit": 1}
                if cursor:
                    assert len(cursor) <= CURSOR_MAX
                    query["cursor"] = cursor
                r = client.get(url, params=query)
                assert r.status_code == 200, r.text
                names += [item["name"] for item in r.json()["items"]]
                cursor = r.json()["next_cursor"]
                if cursor is None:
                    return names
            raise AssertionError("끝나지 않음")

        store_names = ["A B", "C D", "Tab Mart", "가" * 100]
        assert walk("/api/v1/stores", {"region": "r1"}) == store_names
        assert walk("/api/v1/admin/stores", {"region_id": str(region[0])}) == store_names
        assert walk("/api/v1/admin/regions", {}) == ["가" * 100, "다산 지구"]
        assert walk("/api/v1/admin/categories", {}) == ["가" * 100, "채소 과일"]


def test_t06_fails_instead_of_merging_names_that_collide(t04_db: str) -> None:
    # U+001C~001F는 Python 공백이라 정규화가 1칸으로 접지만 이름 키(PG 정규식 공백)는 접지 않는다.
    # 그런 이름이 같은 지역에 "C D"와 함께 있으면 정규화 뒤 같은 이름이 된다.
    # 조용히 합치지 않고 migration이 실패해야 한다
    with psycopg.connect(t04_db) as conn:
        row = conn.execute(
            "insert into app.regions (code, name) values ('r1', 'x') returning id"
        ).fetchone()
        assert row
        for name in ("C D", "C" + FS + "D"):
            conn.execute("insert into app.stores (region_id, name) values (%s, %s)", (row[0], name))
    with pytest.raises(psycopg.errors.UniqueViolation) as caught:
        _apply_t06(t04_db)
    assert caught.value.diag.constraint_name == "stores_region_name_key"
    # 한 트랜잭션이라 아무것도 적용되지 않았다
    assert _scalar_rows(
        t04_db, "select count(*) from pg_proc where proname = 'store_name_key'"
    ) == [(0,)]
