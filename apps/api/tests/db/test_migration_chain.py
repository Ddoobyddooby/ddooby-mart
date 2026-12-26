"""T04 데이터가 있는 DB에 T06 → T07 → T08을 **연속** 적용하는 경로 (Q01-F S2-3).

개별 업그레이드 테스트(test_t06·t07·t08_migration_upgrade)와 같은 방식이다.
같은 클러스터에 임시 데이터베이스를 만들어 T04 → 모든 테이블에 데이터 → T06 → T07 → T08 순으로
적용한다(이관마다 한 트랜잭션).
공유 DB(postgres)는 읽기만 하고(카탈로그 비교) 임시 DB는 끝에 지운다.

확인하는 것:
- 데이터: 모든 행이 같은 id로 남고 값은 각 이관의 정규화 규칙대로 바뀐다
  (가격 값·정정 체인·철회 상태 유지)
- 제약·트리거·인덱스·함수·열·권한(ACL): 빈 DB에 전부 적용한 공유 DB와 정의가 같다
- 트리거 동작: 이관된 행 위에서 중복 차단·정정·철회 규칙이 그대로 돈다(app_api 실행 역할 API)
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
T04 = MIGRATIONS / "20261211090000_t04_domain_schema.sql"
CHAIN = [
    MIGRATIONS / "20261211120000_t06_catalog_rules.sql",
    MIGRATIONS / "20261212090000_t07_product_rules.sql",
    MIGRATIONS / "20261213090000_t08_price_rules.sql",
    # T11은 새 표만 만든다(T04 데이터에 손대지 않는다). 버킷 행은 임시 DB의 storage 대역에 들어간다
    MIGRATIONS / "20261214090000_t11_collections.sql",
    # T12는 collection_images에 가린 본 열·제약·권한을 더하고 상태 규칙 함수를 바꾼다
    MIGRATIONS / "20261220090000_t12_redaction.sql",
    # T13은 collections에 처리 열·상태를, collection_items 표와 price_records.collection_item_id를
    # 더하고 상태 규칙 함수를 바꾼다(T04 가격 행은 새 열이 null로 남는다)
    MIGRATIONS / "20261221090000_t13_extraction.sql",
    # T14a는 시도·비용 원장 표와 collections.current_attempt_id를 더하고 전이 규칙을 넓힌다
    MIGRATIONS / "20261222090000_t14a_extraction_recovery.sql",
    # T14b는 만료 취소 사유·보관 기한 삭제 기록 열과 그 규칙을 더한다
    MIGRATIONS / "20261223090000_t14b_storage_cleanup.sql",
    # T18은 참고 시세 표(수집 기록·품목·가격)를 새로 만든다. 기존 표를 바꾸지 않는다
    MIGRATIONS / "20261224090000_t18_reference_prices.sql",
    # T16은 collection_items에 검수 열·규칙을, collections에 반려 상태를, review_logs를 더한다
    MIGRATIONS / "20261225090000_t16_review.sql",
    # T17은 공개 규칙·COMPLETED 상태·출처의 수집 연결·공개 요청 표를 더한다(기존 가격 행은 그대로)
    MIGRATIONS / "20261226090000_t17_publish.sql",
    # T05-F는 로그인 시도 표만 새로 만든다
    MIGRATIONS / "20261227090000_t05f_login_attempts.sql",
]
TABLES = (
    "admin_users",
    "regions",
    "stores",
    "categories",
    "product_groups",
    "products",
    "product_barcodes",
    "product_aliases",
    "store_products",
    "price_sources",
    "promotions",
    "price_records",
)
SP, TAB, LF, NBSP, IDEO = " ", chr(9), chr(10), chr(0xA0), chr(0x3000)
DAY1, DAY2 = "2026-12-10T09:00:00+09:00", "2026-12-11T09:00:00+09:00"

# app 스키마 정의(이름 → 정의). 임시 DB와 공유 DB에서 같은 쿼리로 읽어 비교한다.
CATALOG: dict[str, str] = {
    "constraints": (
        "select c.conrelid::regclass::text || '.' || c.conname, pg_get_constraintdef(c.oid)"
        " from pg_constraint c where c.connamespace = 'app'::regnamespace"
    ),
    "triggers": (
        "select t.tgrelid::regclass::text || '.' || t.tgname, pg_get_triggerdef(t.oid)"
        " from pg_trigger t join pg_class r on r.oid = t.tgrelid"
        " where r.relnamespace = 'app'::regnamespace and not t.tgisinternal"
    ),
    "indexes": "select indexname, indexdef from pg_indexes where schemaname = 'app'",
    "functions": (
        "select p.oid::regprocedure::text, pg_get_functiondef(p.oid)"
        " from pg_proc p where p.pronamespace = 'app'::regnamespace"
    ),
    "columns": (
        "select table_name || '.' || column_name,"
        " concat_ws(' ', data_type, is_nullable, column_default, generation_expression)"
        " from information_schema.columns where table_schema = 'app'"
    ),
    # 권한은 ACL을 직접 읽는다(information_schema는 현재 역할이 속한 역할의 권한만 보여 준다)
    "table_acl": (
        "select c.relname, coalesce(array_to_string(array(select a::text from unnest(c.relacl) a"
        " order by 1), ','), '') from pg_class c where c.relnamespace = 'app'::regnamespace"
    ),
    "column_acl": (
        "select c.relname || '.' || a.attname, array_to_string(array(select x::text"
        " from unnest(a.attacl) x order by 1), ',')"
        " from pg_attribute a join pg_class c on c.oid = a.attrelid"
        " where c.relnamespace = 'app'::regnamespace and a.attacl is not null"
    ),
    "function_acl": (
        "select p.oid::regprocedure::text, coalesce(array_to_string(array(select a::text"
        " from unnest(p.proacl) a order by 1), ','), '')"
        " from pg_proc p where p.pronamespace = 'app'::regnamespace"
    ),
    "schema_acl": (
        "select nspname, array_to_string(array(select a::text from unnest(nspacl) a order by 1),"
        " ',') from pg_namespace where nspname = 'app'"
    ),
}


def _run(url: str, path: Path) -> None:
    with psycopg.connect(url) as conn:  # 한 트랜잭션: 실패하면 아무것도 남지 않는다
        conn.execute(sql.SQL(path.read_text(encoding="utf-8")))  # pyright: ignore[reportArgumentType]


def _rows(url: str, query: str, params: tuple[object, ...] = ()) -> list[tuple[Any, ...]]:
    with psycopg.connect(url) as conn:
        return conn.execute(sql.SQL(query), params).fetchall()  # pyright: ignore[reportArgumentType]


def _catalog(conn: psycopg.Connection[tuple[Any, ...]]) -> dict[str, dict[str, str]]:
    return {
        kind: dict(conn.execute(sql.SQL(query)).fetchall())  # pyright: ignore[reportArgumentType]
        for kind, query in CATALOG.items()
    }


def _ean13(body: str) -> str:
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(body))
    return body + str((10 - total % 10) % 10)


@pytest.fixture
def t04_db(migration_connect: Connect) -> Iterator[str]:
    """T04까지만 적용된 임시 데이터베이스의 migration 역할 접속 문자열."""
    name = f"ddooby_chain_upgrade_{secrets.token_hex(4)}"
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
            # T11 migration이 버킷 행을 넣는 storage.buckets의 최소 대역(Supabase 스키마는 없다)
            conn.execute("create schema storage")
            conn.execute(
                "create table storage.buckets (id text primary key, name text,"
                " public boolean default false, file_size_limit bigint, allowed_mime_types text[])"
            )
        _run(url, T04)
        yield url
    finally:
        with migration_connect() as admin:
            admin.autocommit = True
            admin.execute(
                sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(name))
            )


def _seed(conn: psycopg.Connection[tuple[Any, ...]]) -> dict[str, Any]:
    """T04 규칙만 지키는 데이터(정리 안 된 문자열 포함)를 모든 테이블에 넣는다."""

    def one(query: str, *params: object) -> Any:
        row = conn.execute(sql.SQL(query), params).fetchone()  # pyright: ignore[reportArgumentType]
        assert row
        return row[0]

    w: dict[str, Any] = {"user": uuid.uuid4()}
    conn.execute("insert into auth.users (id) values (%s)", (w["user"],))
    w["admin"] = one(
        "insert into app.admin_users (user_id, display_name) values (%s, '담당') returning id",
        w["user"],
    )
    w["region"] = one(
        "insert into app.regions (code, name) values ('r1', %s) returning id",
        NBSP + "다산" + TAB + TAB + "지구" + IDEO,
    )
    w["store"] = one(
        "insert into app.stores (region_id, name, address) values (%s, %s, %s) returning id",
        w["region"],
        "Tab" + TAB + "Mart",
        TAB + SP + LF,
    )
    w["category"] = one(
        "insert into app.categories (code, name, base_quantity, base_unit)"
        " values ('c1', %s, 100, 'g') returning id",
        LF + "라면" + SP,
    )
    w["group"] = one(
        "insert into app.product_groups (category_id, name) values (%s, %s) returning id",
        w["category"],
        TAB + "봉지" + SP * 3 + "라면" + IDEO,
    )
    w["product"] = one(
        "insert into app.products (group_id, product_type, name, brand, manufacturer,"
        " quantity, quantity_unit) values (%s, 'STANDARD', %s, %s, %s, 120, 'g') returning id",
        w["group"],
        NBSP + "신라면" + TAB + TAB + "멀티" + LF,
        TAB + SP + LF,
        SP + "농심" + SP,
    )
    w["gtin"] = _ean13("880104301480")
    w["barcode"] = one(
        "insert into app.product_barcodes (product_id, raw_code) values (%s, %s) returning id",
        w["product"],
        w["gtin"],
    )
    w["alias"] = one(
        "insert into app.product_aliases (product_id, alias) values (%s, %s) returning id",
        w["product"],
        SP + "블랙" + SP * 2 + "신라면",
    )
    w["sp"] = one(
        "insert into app.store_products (store_id, product_id, store_label)"
        " values (%s, %s, %s) returning id",
        w["store"],
        w["product"],
        LF + "신라면(봉)" + SP,
    )
    w["source"] = one(
        "insert into app.price_sources (source_type, label, store_id, created_by)"
        " values ('FLYER', %s, %s, %s) returning id",
        TAB + "주간" + "   " + "전단" + IDEO,
        w["store"],
        w["admin"],
    )
    w["promotion"] = one(
        "insert into app.promotions (store_id, source_id, title, description)"
        " values (%s, %s, %s, %s) returning id",
        w["store"],
        w["source"],
        " 주말  특가 ",
        IDEO,
    )

    def price(key: str, **values: object) -> Any:
        row: dict[str, object] = {
            "store_id": w["store"],
            "store_product_id": w["sp"],
            "source_id": w["source"],
            "price_type": "REGULAR",
            "sale_price": 1290,
            "quantity": 120,
            "quantity_unit": "g",
            "observed_at": DAY1,
            "idempotency_key": f"chain-{key}-{uuid.uuid4().hex[:8]}",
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

    w["original"] = price("original")
    w["correction"] = price("correction", sale_price=1250, supersedes_id=w["original"])
    w["revoked"] = price("revoked", observed_at=DAY2, sale_price=1300)
    conn.execute(
        "update app.price_records set revoked_at = now(), revoked_by = %s,"
        " revoke_reason = '오입력' where id = %s",
        (w["admin"], w["revoked"]),
    )
    w["member"] = price(
        "member", price_type="MEMBER", sale_price=1100, conditions=Jsonb({"description": "회원"})
    )
    w["promo_price"] = price(
        "promo", price_type="PROMOTION", sale_price=990, promotion_id=w["promotion"]
    )
    return w


PRICE_SHAPE = (
    "select id, price_type, sale_price, promotion_id, supersedes_id,"
    " superseded_at is not null, revoked_at is not null, observed_at, idempotency_key"
    " from app.price_records order by idempotency_key"
)


def test_t04_data_survives_t06_t07_t08_in_sequence(
    t04_db: str, migration_connect: Connect, api_login: ApiLogin
) -> None:
    with psycopg.connect(t04_db) as conn:
        w = _seed(conn)
    counts_before = {t: _rows(t04_db, f"select count(*) from app.{t}")[0][0] for t in TABLES}
    ids_before = {t: _rows(t04_db, f"select id from app.{t} order by id") for t in TABLES}
    prices_before = _rows(t04_db, PRICE_SHAPE)
    assert all(counts_before.values()), counts_before

    for path in CHAIN:  # 하나라도 실패하면 예외로 테스트가 실패한다
        _run(t04_db, path)

    # ── 데이터: 같은 id, 같은 행 수, 가격·체인·철회 상태 그대로 ──
    assert {t: _rows(t04_db, f"select count(*) from app.{t}")[0][0] for t in TABLES} == (
        counts_before
    )
    assert {t: _rows(t04_db, f"select id from app.{t} order by id") for t in TABLES} == ids_before
    assert _rows(t04_db, PRICE_SHAPE) == prices_before
    # 정규화(T06: 지역·마트·카테고리, T07: 상품군·상품·별칭·매핑, T08: 출처·행사)
    assert _rows(t04_db, "select name from app.regions") == [("다산 지구",)]
    assert _rows(t04_db, "select name, address from app.stores") == [("Tab Mart", None)]
    assert _rows(t04_db, "select name from app.categories") == [("라면",)]
    assert _rows(t04_db, "select name from app.product_groups") == [("봉지 라면",)]
    assert _rows(t04_db, "select name, brand, manufacturer from app.products") == [
        ("신라면 멀티", None, "농심")
    ]
    assert _rows(t04_db, "select alias from app.product_aliases") == [("블랙 신라면",)]
    assert _rows(t04_db, "select gtin from app.product_barcodes") == [(w["gtin"].zfill(14),)]
    assert _rows(t04_db, "select store_label from app.store_products") == [("신라면(봉)",)]
    assert _rows(t04_db, "select label from app.price_sources") == [("주간 전단",)]
    assert _rows(t04_db, "select title, description from app.promotions") == [("주말 특가", None)]

    # ── 제약·트리거·인덱스·함수·열·권한: 빈 DB에 전부 적용한 공유 DB와 같다 ──
    with psycopg.connect(t04_db) as conn:
        upgraded = _catalog(conn)
    with migration_connect() as conn:
        fresh = _catalog(conn)
    for kind in CATALOG:
        assert upgraded[kind], kind
        only_upgraded = sorted(set(upgraded[kind].items()) - set(fresh[kind].items()))
        only_fresh = sorted(set(fresh[kind].items()) - set(upgraded[kind].items()))
        assert (only_upgraded, only_fresh) == ([], []), kind

    # ── 트리거 동작: 이관된 행 위에서 규칙이 그대로 돈다 ──
    with psycopg.connect(t04_db) as conn, pytest.raises(psycopg.Error) as caught:
        conn.execute(  # 현재 정정본과 같은 날 같은 내용
            "insert into app.price_records (store_id, store_product_id, source_id, price_type,"
            " sale_price, quantity, quantity_unit, observed_at, idempotency_key, created_by)"
            " values (%s, %s, %s, 'REGULAR', 1250, 120, 'g', %s, %s, %s)",
            (w["store"], w["sp"], w["source"], DAY1, f"chain-dup-{uuid.uuid4().hex}", w["admin"]),
        )
    assert caught.value.diag.constraint_name == "price_records_duplicate_current"

    params = conninfo_to_dict(api_login.url)
    params["dbname"] = str(conninfo_to_dict(t04_db)["dbname"])
    login = ApiLogin(role=api_login.role, url=make_conninfo(**params))  # pyright: ignore[reportArgumentType]
    with client_for(login, w["user"]) as client:
        base = "/api/v1/admin/prices"
        listed = client.get(base, params={"store_product_id": str(w["sp"])})
        assert listed.status_code == 200, listed.text
        assert {p["id"] for p in listed.json()["items"]} == {
            str(w[k]) for k in ("correction", "member", "promo_price")
        }
        detail = client.get(f"{base}/{w['original']}").json()
        assert detail["state"] == "SUPERSEDED"
        assert [p["id"] for p in detail["chain"]] == [str(w["original"]), str(w["correction"])]

        def correct(price_id: Any) -> Any:
            return client.post(
                f"{base}/{price_id}/correct",
                json={
                    "price_type": "REGULAR",
                    "sale_price": "1200",
                    "source_id": str(w["source"]),
                    "observed_at": DAY1,
                    "idempotency_key": f"chain-c-{uuid.uuid4().hex}",
                },
            )

        assert correct(w["original"]).json()["error"]["details"][0]["type"] == "superseded"
        assert correct(w["revoked"]).json()["error"]["details"][0]["type"] == "revoked"
        fixed = correct(w["correction"])
        assert fixed.status_code == 201, fixed.text
        assert fixed.json()["supersedes_id"] == str(w["correction"])
        again = client.post(f"{base}/{w['revoked']}/revoke", json={"reason": "다시"})
        assert again.json()["error"]["details"][0]["type"] == "already_revoked"
        confirm = client.post(
            f"/api/v1/admin/promotions/{w['promotion']}/confirm-period",
            json={
                "valid_from": "2026-12-08T00:00:00+09:00",
                "valid_until": "2026-12-14T00:00:00+09:00",
                "idempotency_key": f"chain-p-{uuid.uuid4().hex}",
            },
        )
        assert confirm.status_code == 201, confirm.text
        assert confirm.json()["corrected_count"] == 1
