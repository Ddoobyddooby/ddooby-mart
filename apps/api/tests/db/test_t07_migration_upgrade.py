"""T07 migration을 T04·T06 데이터가 있는 DB에 적용하는 경로 (T06 리뷰 5차와 같은 방식).

같은 클러스터에 임시 데이터베이스를 만들어 T04 → T06 → 정리 안 된 상품 데이터 → T07 순으로 적용한다.
공유 DB(postgres)는 건드리지 않고 임시 DB는 끝에 지운다. 운영 이관 전 확인 쿼리는 docs/db/schema.md
"T07 이관 전 확인"에 있고, 여기서 실패하는 데이터가 그 쿼리에 걸리는 데이터다.
"""

import secrets
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from tests.db.conftest import ApiLogin, Connect
from tests.db.test_catalog_api import make_client

MIGRATIONS = Path(__file__).resolve().parents[4] / "supabase" / "migrations"
T04 = MIGRATIONS / "20261211090000_t04_domain_schema.sql"
T06 = MIGRATIONS / "20261211120000_t06_catalog_rules.sql"
T07 = MIGRATIONS / "20261212090000_t07_product_rules.sql"
SCHEMA_DOC = MIGRATIONS.parents[1] / "docs" / "db" / "schema.md"

SP = " "
TAB, LF, NBSP, FS, IDEO = chr(9), chr(10), chr(0xA0), chr(0x1C), chr(0x3000)


def _run(url: str, path: Path) -> None:
    with psycopg.connect(url) as conn:  # 한 트랜잭션: 실패하면 아무것도 남지 않는다
        conn.execute(sql.SQL(path.read_text(encoding="utf-8")))  # pyright: ignore[reportArgumentType]


def _rows(url: str, query: str, params: tuple[object, ...] = ()) -> list[tuple[Any, ...]]:
    with psycopg.connect(url) as conn:
        return conn.execute(sql.SQL(query), params).fetchall()  # pyright: ignore[reportArgumentType]


@pytest.fixture
def t06_db(migration_connect: Connect) -> Iterator[str]:
    """T06까지 적용된 임시 데이터베이스의 migration 역할 접속 문자열."""
    name = f"ddooby_t07_upgrade_{secrets.token_hex(4)}"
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
        _run(url, T04)
        _run(url, T06)
        yield url
    finally:
        with migration_connect() as admin:
            admin.autocommit = True
            admin.execute(
                sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(name))
            )


def _base_rows(conn: psycopg.Connection[tuple[Any, ...]]) -> tuple[Any, Any, Any]:
    """카테고리(g)·상품군·마트 1개씩. 상품군 이름은 정리 안 된 원문."""
    category = conn.execute(
        "insert into app.categories (code, name, base_quantity, base_unit)"
        " values ('c1', '라면', 100, 'g') returning id"
    ).fetchone()
    assert category
    group = conn.execute(
        "insert into app.product_groups (category_id, name) values (%s, %s) returning id",
        (category[0], TAB + "봉지" + SP * 3 + "라면" + IDEO),
    ).fetchone()
    assert group
    region = conn.execute(
        "insert into app.regions (code, name) values ('r1', '지역') returning id"
    ).fetchone()
    assert region
    store = conn.execute(
        "insert into app.stores (region_id, name) values (%s, '마트') returning id", (region[0],)
    ).fetchone()
    assert store
    return category[0], group[0], store[0]


def _product(conn: psycopg.Connection[tuple[Any, ...]], group: Any, **values: object) -> Any:
    row: dict[str, object] = {
        "group_id": group,
        "product_type": "STANDARD",
        "name": "p",
        "quantity": 120,
        "quantity_unit": "g",
        **values,
    }
    query = sql.SQL("insert into app.products ({}) values ({}) returning id").format(
        sql.SQL(", ").join(sql.Identifier(c) for c in row),
        sql.SQL(", ").join(sql.Placeholder() * len(row)),
    )
    found = conn.execute(query, list(row.values())).fetchone()
    assert found
    return found[0]


def test_t07_normalizes_existing_text_and_api_reads_it(t06_db: str, api_login: ApiLogin) -> None:
    with psycopg.connect(t06_db) as conn:
        _, group, store = _base_rows(conn)
        product = _product(
            conn,
            group,
            name=NBSP + "신라면" + TAB + TAB + "멀티" + LF,
            brand=TAB + SP + LF,  # 공백 문자뿐(T04 제약 없음) → null
            manufacturer=SP + "농심" + SP,
            origin="국내" + IDEO + "산",
        )
        conn.execute(
            "insert into app.product_aliases (product_id, alias) values (%s, %s)",
            (product, SP + "블랙" + SP * 2 + "신라면" + FS),
        )
        conn.execute(
            "insert into app.store_products (store_id, product_id, store_label)"
            " values (%s, %s, %s)",
            (store, product, LF + "신라면(봉)" + SP),
        )

    _run(t06_db, T07)

    assert _rows(t06_db, "select name from app.product_groups") == [("봉지 라면",)]
    assert _rows(t06_db, "select name, brand, manufacturer, origin from app.products") == [
        ("신라면 멀티", None, "농심", "국내 산")
    ]
    assert _rows(t06_db, "select alias from app.product_aliases") == [("블랙 신라면",)]
    assert _rows(t06_db, "select store_label from app.store_products") == [("신라면(봉)",)]

    params = conninfo_to_dict(api_login.url)
    params["dbname"] = str(conninfo_to_dict(t06_db)["dbname"])
    login = ApiLogin(role=api_login.role, url=make_conninfo(**params))  # pyright: ignore[reportArgumentType]
    with make_client(login) as client:
        detail = client.get(f"/api/v1/admin/products/{product}").json()
        assert (detail["name"], detail["group_name"]) == ("신라면 멀티", "봉지 라면")
        assert [a["alias"] for a in detail["aliases"]] == ["블랙 신라면"]
        listed = client.get("/api/v1/admin/store-products", params={"store_id": str(store)})
        assert [i["store_label"] for i in listed.json()["items"]] == ["신라면(봉)"]


def test_t07_fails_instead_of_merging_products_that_collide(t06_db: str) -> None:
    # 상품 키는 공백 문자(U+001C 포함)를 모두 지우고 비교한다(리뷰 수정 1차).
    # T04에서는 원문 기준이라 함께 들어갈 수 있던 두 행이 같은 상품이 되면,
    # 합치지 않고 migration이 실패해야 한다
    with psycopg.connect(t06_db) as conn:
        _, group, _ = _base_rows(conn)
        _product(conn, group, name="A B")
        _product(conn, group, name="A" + FS + "B")
    with pytest.raises(psycopg.errors.UniqueViolation) as caught:
        _run(t06_db, T07)
    assert caught.value.diag.constraint_name == "products_identity_key"
    assert _rows(t06_db, "select count(*) from pg_proc where proname = 'clean_text'") == [(0,)]


# 정규화로 고칠 수 없는 기존 데이터는 이름 붙은 제약으로 실패한다
# (확인 쿼리: schema.md "T07 이관 전 확인")
@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ({"name": TAB + LF}, "products_name_canonical"),  # 정리하면 빈 이름
        ({"brand": "가" * 101}, "products_brand_canonical"),
        ({"pack_count": 1000}, "products_pack_count_range"),
        ({"quantity": 30, "quantity_unit": "ea", "pack_count": 2}, "products_ea_single_pack"),
        ({"quantity": 1, "quantity_unit": "bunch"}, "products_fresh_only_units"),
        ({"attributes": '{"color": "red"}'}, "products_attributes_allowed"),
    ],
)
def test_t07_fails_on_unfixable_product_rows(
    t06_db: str, values: dict[str, object], constraint: str
) -> None:
    with psycopg.connect(t06_db) as conn:
        _, group, _ = _base_rows(conn)
        _product(conn, group, **values)
    with pytest.raises(psycopg.errors.CheckViolation) as caught:
        _run(t06_db, T07)
    assert caught.value.diag.constraint_name == constraint


def test_t07_fails_on_existing_restricted_barcode(t06_db: str) -> None:
    with psycopg.connect(t06_db) as conn:
        _, group, _ = _base_rows(conn)
        product = _product(conn, group)
        conn.execute(
            "insert into app.product_barcodes (product_id, raw_code) values (%s, '2012345678903')",
            (product,),
        )
    with pytest.raises(psycopg.errors.CheckViolation) as caught:
        _run(t06_db, T07)
    assert caught.value.diag.constraint_name == "product_barcodes_not_restricted"


@pytest.mark.parametrize(
    ("names", "constraint"),
    [
        (("신라면 멀티팩", "신라면멀티팩"), "products_identity_key"),
        (("QA 신라면", "qa 신 라 면"), "products_identity_key"),
    ],
)
def test_t07_fails_on_products_differing_only_in_spacing(
    t06_db: str, names: tuple[str, str], constraint: str
) -> None:
    with psycopg.connect(t06_db) as conn:
        _, group, _ = _base_rows(conn)
        for name in names:
            _product(conn, group, name=name)
    with pytest.raises(psycopg.errors.UniqueViolation) as caught:
        _run(t06_db, T07)
    assert caught.value.diag.constraint_name == constraint


def test_t07_fails_on_groups_differing_only_in_spacing(t06_db: str) -> None:
    with psycopg.connect(t06_db) as conn:
        category, _, _ = _base_rows(conn)
        for name in ("돼지 고기", "돼지고기"):
            conn.execute(
                "insert into app.product_groups (category_id, name) values (%s, %s)",
                (category, name),
            )
    with pytest.raises(psycopg.errors.UniqueViolation) as caught:
        _run(t06_db, T07)
    assert caught.value.diag.constraint_name == "product_groups_category_id_name_key"


# 기존 행 단위 호환(리뷰 수정 1차): 트리거는 INSERT만 보므로 migration이 직접 확인하고 실패한다
@pytest.mark.parametrize(
    "values",
    [
        {"quantity": 500, "quantity_unit": "mL"},  # g 카테고리
        {"quantity": 10, "quantity_unit": "ea"},
        {"quantity": 1, "quantity_unit": "kg", "base_quantity": 1, "base_unit": "ea"},
    ],
)
def test_t07_fails_on_existing_unit_mismatch(t06_db: str, values: dict[str, object]) -> None:
    with psycopg.connect(t06_db) as conn:
        _, group, _ = _base_rows(conn)
        _product(conn, group, **values)
    with pytest.raises(psycopg.errors.CheckViolation) as caught:
        _run(t06_db, T07)
    assert caught.value.diag.constraint_name == "products_unit_compatible"
    assert _rows(t06_db, "select count(*) from pg_proc where proname = 'product_text_key'") == [
        (0,)
    ]


def test_t07_accepts_compatible_existing_units(t06_db: str) -> None:
    with psycopg.connect(t06_db) as conn:
        _, group, _ = _base_rows(conn)
        _product(conn, group, name="a", quantity=1, quantity_unit="kg")
        _product(
            conn,
            group,
            name="b",
            quantity=500,
            quantity_unit="mL",
            base_quantity=100,
            base_unit="mL",
        )
        _product(conn, group, name="c", product_type="FRESH", quantity=1, quantity_unit="bunch")
        _product(conn, group, name="d", product_type="FRESH", quantity=None, quantity_unit=None)
    _run(t06_db, T07)
    assert _rows(t06_db, "select count(*) from app.products") == [(4,)]


def _spaced_jamo(text: str) -> str:
    import unicodedata

    return " ".join(unicodedata.normalize("NFD", text))


# 리뷰 2차(codex S1-2): 분해형 자모 사이에 공백이 낀 행은 1차 키(공백 제거만)로는 다르고
# 새 키(공백 제거 뒤 다시 NFKC)로는 같다. T04 원문 UNIQUE에서는 함께 있을 수 있었으므로
# migration이 실패해야 한다
@pytest.mark.parametrize("table", ["products", "product_groups", "product_aliases"])
def test_t07_fails_on_rows_equal_only_after_recomposition(t06_db: str, table: str) -> None:
    with psycopg.connect(t06_db) as conn:
        category, group, _ = _base_rows(conn)
        if table == "products":
            for name in ("신라면", _spaced_jamo("신라면")):
                _product(conn, group, name=name)
        elif table == "product_groups":
            for name in ("돼지고기", _spaced_jamo("돼지고기")):
                conn.execute(
                    "insert into app.product_groups (category_id, name) values (%s, %s)",
                    (category, name),
                )
        else:
            product = _product(conn, group, name="신라면")
            for alias in ("블랙", _spaced_jamo("블랙")):
                conn.execute(
                    "insert into app.product_aliases (product_id, alias) values (%s, %s)",
                    (product, alias),
                )
    constraint = {
        "products": "products_identity_key",
        "product_groups": "product_groups_category_id_name_key",
        "product_aliases": "product_aliases_product_id_alias_key",
    }[table]
    with pytest.raises(psycopg.errors.UniqueViolation) as caught:
        _run(t06_db, T07)
    assert caught.value.diag.constraint_name == constraint


# ══ 이관 전 확인 블록(T07 재리뷰 2 codex): 문서의 SQL 블록을 그대로 꺼내 실행한다 ══


def _precheck_block() -> str:
    """schema.md "T07 이관 전 확인" 절의 첫 sql 코드 블록.

    문서와 테스트가 어긋나지 않게 문서에서 그대로 읽는다.
    """
    doc = SCHEMA_DOC.read_text(encoding="utf-8")
    section = doc[doc.index("### T07 이관 전 확인") :]
    start = section.index("```sql\n") + len("```sql\n")
    return section[start : section.index("```", start)]


def _run_precheck(url: str) -> tuple[list[int], int]:
    """블록을 한 번에 실행해 SELECT마다 행 수와, 실행 뒤 남은 product_text_key 함수 수를 준다."""
    with psycopg.connect(url, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(sql.SQL(_precheck_block()))  # pyright: ignore[reportArgumentType]
            counts: list[int] = []
            while True:
                if cur.description is not None:
                    counts.append(len(cur.fetchall()))
                if not cur.nextset():
                    break
        left = conn.execute(
            "select count(*) from pg_proc where proname = 'product_text_key'"
        ).fetchone()
    assert left
    return counts, left[0]


def test_precheck_block_key_function_matches_migration() -> None:
    block = _precheck_block()
    assert block.lstrip().startswith("-- T07") and block.rstrip().endswith("rollback;")
    start = block.index("create function pg_temp.product_text_key")
    in_doc = block[start : block.index("$$;", start) + 3]
    migration = T07.read_text(encoding="utf-8")
    start = migration.index("create function app.product_text_key")
    in_migration = migration[start : migration.index("$$;", start) + 3]
    assert in_doc.replace("pg_temp.", "app.", 1) == in_migration
    assert "app.product_text_key(" not in block.replace("migration의 app.product_text_key와", "")


def test_precheck_block_leaves_nothing_and_t07_applies(t06_db: str) -> None:
    with psycopg.connect(t06_db) as conn:
        _, group, _ = _base_rows(conn)
        _product(conn, group, name="신라면")
        _product(conn, group, name="진라면", brand=SP + "오뚜기" + TAB)  # migration이 정리하는 행
    counts, left = _run_precheck(t06_db)
    assert counts == [0, 0, 0, 0, 0]
    assert left == 0  # 임시 함수는 롤백으로 사라지고 app에도 만들지 않는다
    _run(t06_db, T07)
    assert _rows(t06_db, "select count(*) from app.products") == [(2,)]


@pytest.mark.parametrize("query", [1, 2, 3, 4, 5])
def test_precheck_block_catches_each_problem(t06_db: str, query: int) -> None:
    with psycopg.connect(t06_db) as conn:
        _, group, _ = _base_rows(conn)
        if query == 1:
            _product(conn, group, name=TAB + LF)
        elif query == 2:
            _product(conn, group, pack_count=1000)
        elif query == 3:
            _product(conn, group, quantity=500, quantity_unit="mL")
        elif query == 4:
            _product(conn, group, name="신라면")
            _product(conn, group, name=_spaced_jamo("신라면"))
        else:
            product = _product(conn, group)
            conn.execute(
                "insert into app.product_barcodes (product_id, raw_code) values (%s, %s)",
                (product, "001000000052"),
            )
    counts, left = _run_precheck(t06_db)
    assert [n > 0 for n in counts] == [i + 1 == query for i in range(5)], counts
    assert left == 0
    with pytest.raises(psycopg.errors.IntegrityError):
        _run(t06_db, T07)
