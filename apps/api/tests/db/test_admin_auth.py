"""실제 로컬 Supabase Auth + DB로 관리자 인증 전체 경로 확인 (T05).

필요 변수: TEST_DATABASE_URL(+ 이 디렉터리 공통), TEST_SUPABASE_URL, TEST_SUPABASE_PUBLISHABLE_KEY,
TEST_SUPABASE_SECRET_KEY(로컬 `pnpm db:status`의 SECRET_KEY, 서버 전용). 없으면 건너뛴다.

- 사용자는 Admin API로 만들고, 로그인(password grant)으로 실제 access token을 받는다
- API는 테스트용 실행 역할 로그인(api_login, app_api 부여)으로 admin_users를 조회한다
- 만든 Auth 사용자·admin_users 행은 끝에 지운다(흔적 0)
"""

import json
import os
import secrets
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.cli.create_admin import AdminSetupConfig, AdminSetupError, create_admin, http_call
from app.core.config import Settings
from app.core.security import get_jwks_cache
from app.main import create_app
from tests.db.conftest import ApiLogin, Connect
from tests.db.helpers import PRIVILEGE, Conn, violates

SUPABASE_URL = os.environ.get("TEST_SUPABASE_URL")
PUBLISHABLE_KEY = os.environ.get("TEST_SUPABASE_PUBLISHABLE_KEY")
SECRET_KEY = os.environ.get("TEST_SUPABASE_SECRET_KEY")

pytestmark = pytest.mark.skipif(
    not (SUPABASE_URL and PUBLISHABLE_KEY and SECRET_KEY),
    reason="TEST_SUPABASE_URL·_PUBLISHABLE_KEY·_SECRET_KEY 없음: 실제 Auth 확인 건너뜀",
)

ME = "/api/v1/admin/me"
ISSUER_SUFFIX = "/auth/v1"


def request(
    method: str, path: str, key: str, body: dict[str, object] | None = None
) -> tuple[int, Any]:
    assert SUPABASE_URL
    req = urllib.request.Request(
        f"{SUPABASE_URL.rstrip('/')}{path}",
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={"apikey": key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"null")


def new_email() -> str:
    return f"t05-{secrets.token_hex(6)}@example.com"


def new_password() -> str:
    return secrets.token_urlsafe(18)


@dataclass
class Users:
    """만든 Auth 사용자를 기억했다가 지운다."""

    migration_connect: Connect
    created: list[uuid.UUID] = field(default_factory=list[uuid.UUID])

    def config(self, database_url: str) -> AdminSetupConfig:
        assert SUPABASE_URL and SECRET_KEY
        return AdminSetupConfig(SUPABASE_URL, SecretStr(SECRET_KEY), SecretStr(database_url))

    def plain_user(self, email: str, password: str) -> uuid.UUID:
        assert SECRET_KEY
        status, body = request(
            "POST",
            "/auth/v1/admin/users",
            SECRET_KEY,
            {"email": email, "password": password, "email_confirm": True},
        )
        assert status == 200, body
        user_id = uuid.UUID(cast(dict[str, str], body)["id"])
        self.created.append(user_id)
        return user_id

    def admin(self, email: str, password: str, display_name: str, database_url: str) -> uuid.UUID:
        user_id = create_admin(self.config(database_url), email, password, display_name)
        self.created.append(user_id)
        return user_id

    def cleanup(self) -> None:
        assert SECRET_KEY
        with self.migration_connect() as conn:
            conn.execute("delete from app.admin_users where user_id = any(%s)", (self.created,))
        for user_id in self.created:
            request("DELETE", f"/auth/v1/admin/users/{user_id}", SECRET_KEY)


def login(email: str, password: str) -> str:
    assert PUBLISHABLE_KEY
    status, body = request(
        "POST",
        "/auth/v1/token?grant_type=password",
        PUBLISHABLE_KEY,
        {"email": email, "password": password},
    )
    assert status == 200, status
    return cast(dict[str, str], body)["access_token"]


@pytest.fixture
def users(migration_connect: Connect) -> Iterator[Users]:
    created = Users(migration_connect)
    try:
        yield created
    finally:
        created.cleanup()


@pytest.fixture
def migration_url() -> str:
    # 소유자 연결 = 관리자 생성 스크립트의 ADMIN_SETUP_DATABASE_URL 역할
    url = os.environ.get("TEST_DATABASE_URL")
    assert url
    return url


AppFactory = Callable[..., FastAPI]


@pytest.fixture
def make_app(api_login: ApiLogin) -> AppFactory:
    def factory(**overrides: object) -> FastAPI:
        assert SUPABASE_URL
        get_jwks_cache.cache_clear()
        values: dict[str, object] = {
            "database_url": SecretStr(api_login.url),
            "supabase_url": SUPABASE_URL,
            "supabase_jwt_issuer": SUPABASE_URL.rstrip("/") + ISSUER_SUFFIX,
            "supabase_jwt_audience": "authenticated",
            "cors_allowed_origins": "",
        }
        values.update(overrides)
        return create_app(Settings.model_validate(values))

    return factory


def me(app: FastAPI, token: str) -> tuple[int, dict[str, Any], dict[str, str]]:
    with TestClient(app) as client:
        response = client.get(ME, headers={"Authorization": f"Bearer {token}"})
    return response.status_code, response.json(), dict(response.headers)


def test_admin_login_reaches_admin_me(
    users: Users, make_app: AppFactory, migration_url: str
) -> None:
    email, password = new_email(), new_password()
    user_id = users.admin(email, password, "T05 관리자", migration_url)
    status, body, headers = me(make_app(), login(email, password))
    assert status == 200
    assert body == {"user_id": str(user_id), "display_name": "T05 관리자"}
    assert headers["cache-control"] == "no-store"


def test_non_admin_user_is_forbidden(users: Users, make_app: AppFactory) -> None:
    email, password = new_email(), new_password()
    users.plain_user(email, password)
    status, body, _ = me(make_app(), login(email, password))
    assert (status, body["error"]["code"]) == (403, "FORBIDDEN")


def test_inactive_admin_is_forbidden(
    users: Users, make_app: AppFactory, migration_url: str, migration_connect: Connect
) -> None:
    email, password = new_email(), new_password()
    user_id = users.admin(email, password, "비활성", migration_url)
    with migration_connect() as conn:
        conn.execute("update app.admin_users set active = false where user_id = %s", (user_id,))
    status, body, _ = me(make_app(), login(email, password))
    assert (status, body["error"]["code"]) == (403, "FORBIDDEN")


def test_tampered_real_token_is_unauthorized(
    users: Users, make_app: AppFactory, migration_url: str
) -> None:
    email, password = new_email(), new_password()
    users.admin(email, password, "변조", migration_url)
    head, payload, sig = login(email, password).split(".")
    flipped = sig[:-2] + ("AA" if sig[-2:] != "AA" else "BB")
    for token in [f"{head}.{payload}.{flipped}", f"{head}.{payload}."]:
        status, body, headers = me(make_app(), token)
        assert (status, body["error"]["code"]) == (401, "UNAUTHORIZED")
        assert headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "override",
    [
        {"supabase_jwt_audience": "anon"},
        {"supabase_jwt_issuer": "http://127.0.0.1:54321/other"},
    ],
)
def test_real_token_with_wrong_expected_iss_or_aud_is_unauthorized(
    users: Users, make_app: AppFactory, migration_url: str, override: dict[str, object]
) -> None:
    email, password = new_email(), new_password()
    users.admin(email, password, "설정", migration_url)
    status, body, _ = me(make_app(**override), login(email, password))
    assert (status, body["error"]["code"]) == (401, "UNAUTHORIZED")


def test_api_keys_are_not_user_tokens(make_app: AppFactory) -> None:
    # 공개 키·비밀 키는 사용자 access token이 아니다
    assert PUBLISHABLE_KEY and SECRET_KEY
    for key in [PUBLISHABLE_KEY, SECRET_KEY]:
        status, body, _ = me(make_app(), key)
        assert (status, body["error"]["code"]) == (401, "UNAUTHORIZED")


def test_public_signup_is_disabled() -> None:
    assert PUBLISHABLE_KEY
    status, body = request(
        "POST",
        "/auth/v1/signup",
        PUBLISHABLE_KEY,
        {"email": new_email(), "password": new_password()},
    )
    assert status == 422
    assert cast(dict[str, str], body)["error_code"] == "signup_disabled"


def test_create_admin_rejects_existing_email(users: Users, migration_url: str) -> None:
    email = new_email()
    users.plain_user(email, new_password())
    with pytest.raises(AdminSetupError, match="이미 등록된 이메일"):
        create_admin(users.config(migration_url), email, new_password(), "중복")


def test_create_admin_rolls_back_auth_user_when_db_fails(
    users: Users, migration_connect: Connect
) -> None:
    email = new_email()
    bad_db = "postgresql://postgres:wrong@127.0.0.1:9/postgres"
    with pytest.raises(AdminSetupError, match="지웠습니다"):
        create_admin(users.config(bad_db), email, new_password(), "롤백")
    with migration_connect() as conn:
        row = conn.execute("select count(*) from auth.users where email = %s", (email,)).fetchone()
    assert row == (0,)


def test_create_admin_does_not_call_auth_for_short_password(
    users: Users, migration_url: str
) -> None:
    calls: list[str] = []

    def spy(method: str, url: str, key: SecretStr, body: dict[str, Any] | None) -> tuple[int, Any]:
        calls.append(method)
        return http_call(method, url, key, body)

    with pytest.raises(AdminSetupError, match="12자"):
        create_admin(users.config(migration_url), new_email(), "short-pw", "짧음", call=spy)
    assert calls == []


def test_api_role_cannot_write_admin_users(adb: Conn) -> None:
    with violates(adb, PRIVILEGE):
        adb.execute("insert into app.admin_users (user_id) values (%s)", (uuid.uuid4(),))
    with violates(adb, PRIVILEGE):
        adb.execute("update app.admin_users set active = true")
