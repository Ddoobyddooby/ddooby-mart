"""역할별 권한 (R1, R2).

anon·authenticated는 SET LOCAL ROLE, API 실행 역할은 실제 로그인으로 확인한다.
"""

import os
import uuid
from pathlib import Path
from typing import LiteralString

import httpx2
import psycopg
import pytest
from psycopg import sql

from app.db.schema import API_GROUP_ROLE, APP_SCHEMA
from tests.db.conftest import ApiLogin
from tests.db.helpers import PRIVILEGE, Conn, build_world, insert_price, scalar, violates

PUBLIC_ROLES = ("anon", "authenticated")

DOMAIN_TABLES = (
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
    "collections",  # T11
    "collection_images",  # T11
    "collection_items",  # T13
    "extraction_attempts",  # T14a
    "ai_budget_months",  # T14a
    "ai_usage_logs",  # T14a
    "source_sync_logs",  # T18
    "reference_items",  # T18
    "reference_prices",  # T18
    "review_logs",  # T16
    "collection_publications",  # T17
    "login_attempts",  # T05-F
)

TABLE_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")


def test_domain_tables_match_catalog(mdb: Conn) -> None:
    rows = mdb.execute(
        "select relname from pg_class where relnamespace = %s::regnamespace and relkind = 'r'",
        (APP_SCHEMA,),
    ).fetchall()
    assert sorted(str(r[0]) for r in rows) == sorted(DOMAIN_TABLES)


# ── P1, P2: anon·authenticated 실제 실행 ──


@pytest.mark.parametrize("role", PUBLIC_ROLES)
@pytest.mark.parametrize(
    "statement",
    [
        "select * from {} limit 1",
        "insert into {} default values",
        "update {} set id = id",
        "delete from {}",
        "truncate {}",
    ],
)
@pytest.mark.parametrize("table", DOMAIN_TABLES)
def test_public_roles_cannot_touch_domain_tables(
    mdb: Conn, role: str, statement: LiteralString, table: str
) -> None:
    mdb.execute(sql.SQL("set local role {}").format(sql.Identifier(role)))
    query = sql.SQL(statement).format(sql.Identifier(APP_SCHEMA, table))
    # 스키마 USAGE가 없어 표에 닿기 전에 거부된다(TRUNCATE 포함).
    with violates(mdb, PRIVILEGE):
        mdb.execute(query)


@pytest.mark.parametrize("role", PUBLIC_ROLES)
def test_public_roles_cannot_call_domain_functions(mdb: Conn, role: str) -> None:
    mdb.execute(sql.SQL("set local role {}").format(sql.Identifier(role)))
    with violates(mdb, PRIVILEGE):
        mdb.execute("select app.normalize_gtin('96385074')")


# ── P3, P5, P6: 카탈로그 전수 ──


@pytest.mark.parametrize("role", [*PUBLIC_ROLES, "service_role", "public"])
def test_no_privileges_for_public_roles_in_catalog(mdb: Conn, role: str) -> None:
    # PUBLIC은 aclexplode에서 grantee 0으로 나온다.
    grantee = 0 if role == "public" else scalar(mdb, "select %s::regrole::oid", (role,))
    params = (APP_SCHEMA, grantee)

    schema_grants = mdb.execute(
        "select a.privilege_type from pg_namespace n, aclexplode(n.nspacl) a"
        " where n.nspname = %s and a.grantee = %s",
        params,
    ).fetchall()
    table_grants = mdb.execute(
        "select c.relname, a.privilege_type from pg_class c, aclexplode(c.relacl) a"
        " where c.relnamespace = %s::regnamespace and a.grantee = %s",
        params,
    ).fetchall()
    column_grants = mdb.execute(
        "select c.relname, att.attname from pg_attribute att"
        " join pg_class c on c.oid = att.attrelid, aclexplode(att.attacl) a"
        " where c.relnamespace = %s::regnamespace and a.grantee = %s",
        params,
    ).fetchall()
    # proacl이 NULL이면 기본값(PUBLIC EXECUTE)이므로 acldefault로 펼쳐 본다.
    function_grants = mdb.execute(
        "select p.proname from pg_proc p,"
        " aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a"
        " where p.pronamespace = %s::regnamespace and a.grantee = %s",
        params,
    ).fetchall()

    assert schema_grants == []
    assert table_grants == []
    assert column_grants == []
    assert function_grants == []


@pytest.mark.parametrize("role", PUBLIC_ROLES)
def test_has_privilege_functions_agree(mdb: Conn, role: str) -> None:
    assert scalar(mdb, "select has_schema_privilege(%s, %s, 'USAGE')", (role, APP_SCHEMA)) is False
    for table in DOMAIN_TABLES:
        for privilege in TABLE_PRIVILEGES:
            allowed = scalar(
                mdb,
                "select has_table_privilege(%s, %s, %s)",
                (role, f"{APP_SCHEMA}.{table}", privilege),
            )
            assert allowed is False, (table, privilege)


def test_rls_enabled_on_every_domain_table(mdb: Conn) -> None:
    rows = mdb.execute(
        "select relname from pg_class where relnamespace = %s::regnamespace"
        " and relkind = 'r' and not relrowsecurity",
        (APP_SCHEMA,),
    ).fetchall()
    assert rows == []


def test_rls_policies_only_for_api_role(mdb: Conn) -> None:
    rows = mdb.execute(
        "select tablename, policyname, roles::text[] from pg_policies where schemaname = %s",
        (APP_SCHEMA,),
    ).fetchall()
    assert len(rows) == len(DOMAIN_TABLES)
    assert all(r[2] == [API_GROUP_ROLE] for r in rows), rows


def test_default_privileges_do_not_grant_public_roles(mdb: Conn) -> None:
    rows = mdb.execute(
        "select d.defaclnamespace::regnamespace::text, a.grantee::regrole::text, d.defaclobjtype"
        " from pg_default_acl d, aclexplode(d.defaclacl) a"
        " where (d.defaclnamespace = 0 or d.defaclnamespace = %s::regnamespace)"
        " and a.grantee in ('anon'::regrole, 'authenticated'::regrole)",
        (APP_SCHEMA,),
    ).fetchall()
    assert rows == []


def test_app_schema_not_exposed_by_data_api_config() -> None:
    config = Path(__file__).parents[4] / "supabase" / "config.jsonc"
    text = config.read_text(encoding="utf-8")
    assert '"schemas": ["public", "graphql_public"]' in text


# ── P7~P10: API 실행 역할 ──


@pytest.mark.parametrize("which", ["group", "login"])
def test_api_roles_have_no_dangerous_attributes(mdb: Conn, api_login: ApiLogin, which: str) -> None:
    name = API_GROUP_ROLE if which == "group" else api_login.role
    row = mdb.execute(
        "select rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolreplication, rolcanlogin"
        " from pg_roles where rolname = %s",
        (name,),
    ).fetchone()
    assert row is not None
    assert row[:5] == (False, False, False, False, False)
    assert row[5] is (which == "login")


def test_api_roles_own_nothing(mdb: Conn, api_login: ApiLogin) -> None:
    owned = scalar(
        mdb,
        "select count(*) from pg_class where relowner in (%s::regrole, %s::regrole)",
        (API_GROUP_ROLE, api_login.role),
    )
    assert owned == 0


def test_api_role_is_really_logged_in(adb: Conn, api_login: ApiLogin) -> None:
    assert scalar(adb, "select current_user") == api_login.role
    assert scalar(adb, "select session_user") == api_login.role


def test_api_role_can_do_required_dml(adb: Conn, committed_admin: uuid.UUID) -> None:
    world = build_world(adb, committed_admin)
    price = insert_price(adb, world)
    adb.execute(
        "update app.price_records set revoked_at = now(), revoked_by = %s,"
        " revoke_reason = '테스트 철회' where id = %s",
        (world.admin, price),
    )
    adb.execute("update app.stores set active = false where id = %s", (world.store_b,))
    assert scalar(adb, "select count(*) from app.price_records where id = %s", (price,)) == 1
    assert scalar(adb, "select active from app.admin_users where id = %s", (committed_admin,))


@pytest.mark.parametrize(
    "statement",
    [
        "create table app.t04_probe (id int)",
        "create table public.t04_probe (id int)",
        "create function app.t04_probe() returns int language sql as 'select 1'",
        "drop table app.regions",
        "alter table app.regions add column probe int",
        "truncate app.regions",
        "delete from app.regions",
        "delete from app.stores",
        "delete from app.products",
        "delete from app.price_sources",
        "update app.price_sources set label = 'x'",
        "insert into app.admin_users (user_id) values (gen_random_uuid())",
        "update app.admin_users set active = false",
        "create schema t04_probe",
        "set role postgres",
        "select * from auth.users limit 1",
        "select * from storage.objects limit 1",
        "select * from storage.buckets limit 1",
    ],
)
def test_api_role_is_denied(adb: Conn, statement: LiteralString) -> None:
    with violates(adb, PRIVILEGE):
        adb.execute(statement)


def test_api_role_cannot_grant_itself_more(adb: Conn) -> None:
    # 권한 없는 GRANT는 경고만 내고 아무것도 주지 않는다.
    adb.execute("grant delete on app.price_records to app_api")
    allowed = scalar(adb, "select has_table_privilege('app.price_records', 'DELETE')")
    assert allowed is False


# ── P4: Data API(HTTP)에서 도메인 표가 보이지 않는다 ──

SUPABASE_URL = os.environ.get("TEST_SUPABASE_URL")
PUBLISHABLE_KEY = os.environ.get("TEST_SUPABASE_PUBLISHABLE_KEY")
needs_data_api = pytest.mark.skipif(
    not (SUPABASE_URL and PUBLISHABLE_KEY),
    reason="TEST_SUPABASE_URL·TEST_SUPABASE_PUBLISHABLE_KEY 없음: Data API HTTP 확인 건너뜀",
)


@needs_data_api
@pytest.mark.parametrize("table", ["regions", "price_records", "admin_users"])
def test_data_api_does_not_expose_domain_tables(table: str) -> None:
    assert SUPABASE_URL and PUBLISHABLE_KEY
    headers = {"apikey": PUBLISHABLE_KEY}
    with httpx2.Client(base_url=f"{SUPABASE_URL}/rest/v1", timeout=5) as client:
        # 기본 스키마(public)에는 같은 이름 표가 없다
        res = client.get(f"/{table}", headers=headers)
        assert res.status_code == 404, res.text
        # app 스키마를 직접 지정해도 노출 스키마가 아니라 거부된다
        res = client.get(f"/{table}", headers={**headers, "Accept-Profile": APP_SCHEMA})
        assert res.status_code == 406, res.text
        res = client.post(f"/{table}", headers={**headers, "Content-Profile": APP_SCHEMA}, json={})
        assert res.status_code == 406, res.text


def test_psycopg_reports_privilege_errors_as_insufficient_privilege(adb: Conn) -> None:
    # SQLSTATE 단언이 우연히 통과하지 않는지: 클래스까지 맞는지 확인한다.
    with pytest.raises(psycopg.errors.InsufficientPrivilege), adb.transaction():
        adb.execute("delete from app.regions")


@pytest.mark.parametrize("security", ["invoker", "definer"])
def test_future_app_functions_get_no_public_execute(mdb: Conn, security: LiteralString) -> None:
    # 후속 migration이 app에 함수를 만들 때를 흉내 낸다(롤백). 전역 기본 권한이 PUBLIC EXECUTE를
    # 거둬야 anon·authenticated·service_role의 유효 권한이 없다(codex S2, claude S3-1).
    mdb.execute(
        sql.SQL(
            "create function app.t04_probe() returns int language sql security {} as 'select 1'"
        ).format(sql.SQL(security))
    )
    for role in ("anon", "authenticated", "service_role"):
        allowed = scalar(
            mdb, "select has_function_privilege(%s, 'app.t04_probe()', 'EXECUTE')", (role,)
        )
        assert allowed is False, role
    public = scalar(
        mdb,
        "select exists (select 1 from pg_proc p,"
        " aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a"
        " where p.oid = 'app.t04_probe()'::regprocedure and a.grantee = 0)",
    )
    assert public is False


def test_global_default_privileges_revoke_public_function_execute(mdb: Conn) -> None:
    row = mdb.execute(
        "select defaclacl::text from pg_default_acl where defaclrole = 'postgres'::regrole"
        " and defaclnamespace = 0 and defaclobjtype = 'f'"
    ).fetchone()
    assert row is not None
    acl = str(row[0])
    assert "postgres=X/postgres" in acl
    assert "=X/" not in acl.replace("postgres=X/", "")
