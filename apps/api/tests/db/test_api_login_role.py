"""비대화형 API 로그인 역할 SQL (T05 리뷰 S3-6). 생성한 SQL로 실제 역할을 만들고 로그인해 본다."""

import os
import secrets

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.cli.api_login_role import RoleSetupError, role_sql, scram_sha256_verifier
from tests.db.conftest import Connect


def login_url(role: str, password: str) -> str:
    params = conninfo_to_dict(os.environ["TEST_DATABASE_URL"])
    params.update(user=role, password=password)
    return make_conninfo(**params)  # pyright: ignore[reportArgumentType]


def test_generated_sql_creates_api_login_role(migration_connect: Connect) -> None:
    role = f"ddooby_api_test_{secrets.token_hex(6)}"
    password = secrets.token_urlsafe(24)
    script = role_sql(role, password)
    assert password not in script
    try:
        with migration_connect() as conn:
            conn.execute(sql.SQL(script))  # pyright: ignore[reportArgumentType]
            conn.execute(sql.SQL(script))  # pyright: ignore[reportArgumentType]  # 재실행 가능
        with psycopg.connect(login_url(role, password), connect_timeout=5) as api:
            row = api.execute(
                "select current_user, pg_has_role(current_user, 'app_api', 'member'),"
                " has_table_privilege('app.admin_users', 'select'),"
                " has_table_privilege('app.admin_users', 'insert')"
            ).fetchone()
        assert row == (role, True, True, False)
        with pytest.raises(psycopg.OperationalError):
            psycopg.connect(login_url(role, password + "x"), connect_timeout=5).close()
        with migration_connect() as conn:
            attrs = conn.execute(
                "select rolsuper, rolcreaterole, rolcreatedb, rolbypassrls, rolcanlogin"
                " from pg_roles where rolname = %s",
                (role,),
            ).fetchone()
        assert attrs == (False, False, False, False, True)
    finally:
        with migration_connect() as conn:
            conn.execute(sql.SQL("drop role if exists {}").format(sql.Identifier(role)))


@pytest.mark.parametrize(
    ("role", "password"),
    [
        ("postgres", "x" * 20),
        ("app_api", "x" * 20),
        ("Bad-Name", "x" * 20),
        ("ok_role; drop table x", "x" * 20),
        ("ok_role", "short"),
        ("ok_role", "has space in password!"),
        ("ok_role", "한글비밀번호가들어간긴비밀번호입니다"),
        ("ok_role", "quote'inside-password"),
    ],
)
def test_role_sql_rejects_unsafe_input(role: str, password: str) -> None:
    if password == "quote'inside-password":
        # 따옴표는 검증값(base64)에만 들어가므로 허용된다
        assert "quote'" not in role_sql(role, password)
        return
    with pytest.raises(RoleSetupError):
        role_sql(role, password)


def test_verifier_matches_postgres_format() -> None:
    v = scram_sha256_verifier("password-123456789", salt=b"\x00" * 16)
    assert v.startswith("SCRAM-SHA-256$4096:AAAAAAAAAAAAAAAAAAAAAA==$")
    assert v.count("$") == 2 and v.count(":") == 2
