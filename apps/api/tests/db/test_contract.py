"""스키마 규칙과 app/db/schema.py 상수가 실제 DB와 같은지 카탈로그로 확인 (F3, F4, D6, R16)."""

import re

import pytest

from app.db.schema import (
    APP_SCHEMA,
    BASE_UNITS,
    GTIN_RAW_LENGTHS,
    IDEMPOTENCY_KEY_PATTERN,
    MAX_PRICE_WON,
    PRICE_SOURCE_TYPES,
    PRICE_TYPES,
    PRODUCT_TYPES,
    QUANTITY_UNITS,
)
from tests.db.helpers import Conn, scalar


def constraint_def(conn: Conn, name: str) -> str:
    value = scalar(
        conn,
        "select pg_get_constraintdef(c.oid) from pg_constraint c"
        " where c.conname = %s and c.connamespace = %s::regnamespace",
        (name, APP_SCHEMA),
    )
    assert isinstance(value, str)
    return value


@pytest.mark.parametrize(
    ("constraint", "expected"),
    [
        ("price_records_price_type_allowed", PRICE_TYPES),
        ("collection_items_price_type_known", PRICE_TYPES),  # T13 추출 후보
        ("products_product_type_allowed", PRODUCT_TYPES),
        ("products_quantity_unit_allowed", QUANTITY_UNITS),
        ("price_records_quantity_unit_allowed", QUANTITY_UNITS),
        ("categories_base_unit_allowed", BASE_UNITS),
        ("products_base_unit_allowed", BASE_UNITS),
        ("price_sources_source_type_allowed", PRICE_SOURCE_TYPES),
    ],
)
def test_enumerations_match_constants(
    mdb: Conn, constraint: str, expected: tuple[str, ...]
) -> None:
    values = re.findall(r"'([^']*)'::text", constraint_def(mdb, constraint))
    assert tuple(values) == expected


@pytest.mark.parametrize(
    "constraint", ["price_records_sale_price_max", "price_records_regular_price_max"]
)
def test_price_max_matches_constant(mdb: Conn, constraint: str) -> None:
    assert re.search(rf"<= {MAX_PRICE_WON}\b", constraint_def(mdb, constraint))


def test_idempotency_pattern_matches_constant(mdb: Conn) -> None:
    assert IDEMPOTENCY_KEY_PATTERN in constraint_def(mdb, "price_records_idempotency_key_format")


def test_gtin_raw_lengths_match_constant(mdb: Conn) -> None:
    accepted = [
        length
        for length in range(1, 21)
        if scalar(mdb, "select app.normalize_gtin(repeat('0', %s)) is not null", (length,))
    ]
    assert tuple(accepted) == GTIN_RAW_LENGTHS


def test_every_constraint_is_named_explicitly(mdb: Conn) -> None:
    # PostgreSQL 자동 이름(…_check, …_check1 등)이 남아 있으면 오류 매핑이 흔들린다.
    rows = mdb.execute(
        "select conname from pg_constraint where connamespace = %s::regnamespace"
        " and contype in ('c', 'f', 'u', 'p') and conname ~ '_check[0-9]*$'",
        (APP_SCHEMA,),
    ).fetchall()
    assert rows == []


def test_foreign_keys_never_cascade(mdb: Conn) -> None:
    rows = mdb.execute(
        "select conname, confdeltype, confupdtype from pg_constraint"
        " where contype = 'f' and connamespace = %s::regnamespace"
        " and (confdeltype not in ('r', 'a') or confupdtype not in ('r', 'a'))",
        (APP_SCHEMA,),
    ).fetchall()
    assert rows == []


def test_every_foreign_key_has_leading_index(mdb: Conn) -> None:
    # FK의 첫 열로 시작하는 인덱스가 있어야 참조 삭제 검사·조인이 표 전체를 훑지 않는다.
    rows = mdb.execute(
        """
        select c.conname
        from pg_constraint c
        where c.contype = 'f' and c.connamespace = %s::regnamespace
          and not exists (
            select 1 from pg_index i
            where i.indrelid = c.conrelid and i.indkey[0] = c.conkey[1]
          )
        """,
        (APP_SCHEMA,),
    ).fetchall()
    assert rows == []


def test_no_timestamp_without_time_zone(mdb: Conn) -> None:
    rows = mdb.execute(
        "select table_name, column_name from information_schema.columns"
        " where table_schema = %s and data_type = 'timestamp without time zone'",
        (APP_SCHEMA,),
    ).fetchall()
    assert rows == []


def test_money_columns_are_integer(mdb: Conn) -> None:
    rows = mdb.execute(
        "select column_name, data_type from information_schema.columns"
        " where table_schema = %s and table_name = 'price_records'"
        " and column_name in ('sale_price', 'regular_price')",
        (APP_SCHEMA,),
    ).fetchall()
    assert sorted(rows) == [("regular_price", "integer"), ("sale_price", "integer")]


def test_every_table_has_created_at_default(mdb: Conn) -> None:
    rows = mdb.execute(
        "select c.relname from pg_class c where c.relnamespace = %s::regnamespace"
        " and c.relkind = 'r' and not exists (select 1 from information_schema.columns k"
        " where k.table_schema = %s and k.table_name = c.relname"
        " and k.column_name = 'created_at' and k.is_nullable = 'NO'"
        " and k.column_default = 'now()')",
        (APP_SCHEMA, APP_SCHEMA),
    ).fetchall()
    assert rows == []
