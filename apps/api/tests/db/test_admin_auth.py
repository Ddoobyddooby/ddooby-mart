"""실제 로컬 Supabase Auth + DB로 관리자 인증 전체 경로 확인 (T05).

필요 변수: TEST_DATABASE_URL(+ 이 디렉터리 공통), TEST_SUPABASE_URL, TEST_SUPABASE_PUBLISHABLE_KEY,
TEST_SUPABASE_SECRET_KEY(로컬 `pnpm db:status`의 SECRET_KEY, 서버 전용). 없으면 건너뛴다.

- 사용자는 Admin API로 만들고, 로그인(password grant)으로 실제 access token을 받는다
- API는 테스트용 실행 역할 로그인(api_login, app_api 부여)으로 admin_users를 조회한다
- 관리자 경로는 aal2를 요구하므로 TOTP를 실제로 등록·확인한다(T05-F, 끄는 설정 없음)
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

import jwt
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.cli import reset_admin_mfa
from app.cli.create_admin import AdminSetupConfig, AdminSetupError, create_admin, http_call
from app.core.config import Settings
from app.core.security import get_jwks_cache
from app.main import create_app
from tests.auth_helpers import totp_code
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
    method: str,
    path: str,
    key: str,
    body: dict[str, object] | None = None,
    token: str | None = None,
) -> tuple[int, Any]:
    assert SUPABASE_URL
    req = urllib.request.Request(
        f"{SUPABASE_URL.rstrip('/')}{path}",
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={
            "apikey": key,
            "Content-Type": "application/json",
            **({"Authorization": f"Bearer {token}"} if token else {}),
        },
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


Session = dict[str, Any]


def auth(
    method: str, path: str, body: dict[str, object] | None = None, token: str | None = None
) -> tuple[int, dict[str, Any]]:
    """웹 서버처럼 공개 키(+ 사용자 토큰)로 Auth를 부른다."""
    assert PUBLISHABLE_KEY
    return request(method, f"/auth/v1{path}", PUBLISHABLE_KEY, body, token)


def sign_in(email: str, password: str) -> Session:
    status, body = auth(
        "POST", "/token?grant_type=password", {"email": email, "password": password}
    )
    assert status == 200, status
    return body


def login(email: str, password: str) -> str:
    return sign_in(email, password)["access_token"]


def refresh(session: Session) -> tuple[int, dict[str, Any]]:
    return auth(
        "POST", "/token?grant_type=refresh_token", {"refresh_token": session["refresh_token"]}
    )


def enroll(token: str, name: str = "주 인증 앱") -> tuple[int, dict[str, Any]]:
    return auth("POST", "/factors", {"factor_type": "totp", "friendly_name": name}, token)


def verify(token: str, factor_id: str, code: str) -> tuple[int, dict[str, Any]]:
    status, challenge = auth("POST", f"/factors/{factor_id}/challenge", {}, token)
    assert status == 200, status
    return auth(
        "POST",
        f"/factors/{factor_id}/verify",
        {"challenge_id": challenge["id"], "code": code},
        token,
    )


@dataclass(frozen=True)
class Mfa:
    session: Session
    factor_id: str
    secret: str = field(repr=False)

    @property
    def token(self) -> str:
        return self.session["access_token"]


def login_mfa(email: str, password: str) -> Mfa:
    """로그인 → 인증 앱 등록 → 숫자 확인까지 마친 aal2 세션."""
    token = login(email, password)
    status, factor = enroll(token)
    assert status == 200, status
    secret = factor["totp"]["secret"]
    status, session = verify(token, factor["id"], totp_code(secret))
    assert status == 200, status
    return Mfa(session, factor["id"], secret)


def token_claims(token: str) -> dict[str, Any]:
    return jwt.decode(token, options={"verify_signature": False})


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
    status, body, headers = me(make_app(), login_mfa(email, password).token)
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
    head, payload, sig = login_mfa(email, password).token.split(".")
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
    status, body, _ = me(make_app(**override), login_mfa(email, password).token)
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


# ── T05-F: 2단계 인증(실제 Auth) ──


@pytest.fixture
def admin_account(users: Users, migration_url: str) -> tuple[str, str]:
    email, password = new_email(), new_password()
    users.admin(email, password, "2단계", migration_url)
    return email, password


Account = tuple[str, str]


def assert_mfa_required(app: FastAPI, token: str) -> None:
    status, body, _ = me(app, token)
    assert (status, body["error"]["code"]) == (403, "MFA_REQUIRED")


def test_password_only_session_is_rejected_until_totp(
    make_app: AppFactory, admin_account: Account
) -> None:
    app = make_app()
    before = login(*admin_account)
    assert token_claims(before)["aal"] == "aal1"
    assert_mfa_required(app, before)
    mfa = login_mfa(*admin_account)
    claims = token_claims(mfa.token)
    assert claims["aal"] == "aal2"
    assert claims["exp"] - claims["iat"] == 900  # config.jsonc auth.jwt_expiry
    assert me(app, mfa.token)[0] == 200
    # 확인 전에 받은 토큰은 그대로 aal1이고, 새 로그인도 다시 숫자를 물어야 한다
    assert_mfa_required(app, before)
    assert_mfa_required(app, login(*admin_account))
    # 갱신해도 aal2가 유지된다
    status, renewed = refresh(mfa.session)
    assert status == 200
    assert me(app, renewed["access_token"])[0] == 200


def test_password_only_session_cannot_replace_authenticator(admin_account: Account) -> None:
    """비밀번호만 아는 사람이 자기 앱을 등록하거나 기존 앱을 지워 우회하지 못한다."""
    mfa = login_mfa(*admin_account)
    token = login(*admin_account)
    status, body = enroll(token, "공격자")
    assert (status, body["error_code"]) == (403, "insufficient_aal")
    status, body = auth("DELETE", f"/factors/{mfa.factor_id}", token=token)
    assert (status, body["error_code"]) == (422, "insufficient_aal")
    status, body = verify(token, mfa.factor_id, "000000")
    assert (status, body["error_code"]) == (422, "mfa_verification_failed")


def test_backup_authenticator_works_alone(make_app: AppFactory, admin_account: Account) -> None:
    mfa = login_mfa(*admin_account)
    status, backup = enroll(mfa.token, "예비 인증 앱")
    assert status == 200
    status, _ = verify(mfa.token, backup["id"], totp_code(backup["totp"]["secret"]))
    assert status == 200
    status, session = verify(
        login(*admin_account), backup["id"], totp_code(backup["totp"]["secret"])
    )
    assert status == 200
    assert me(make_app(), session["access_token"])[0] == 200


def test_reset_removes_authenticators_and_sessions(
    make_app: AppFactory,
    admin_account: Account,
    migration_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mfa = login_mfa(*admin_account)
    status, _ = enroll(mfa.token, "확인 안 한 앱")
    assert status == 200
    settings = Settings.model_validate({"admin_setup_database_url": migration_url})
    monkeypatch.setattr(reset_admin_mfa, "get_settings", lambda: settings)
    assert reset_admin_mfa.main(["--email", admin_account[0].upper()]) == 0
    out = capsys.readouterr().out
    assert "지운 인증 앱 2개, 끝낸 세션 1개" in out
    assert admin_account[0] not in out.lower()
    status, body = refresh(mfa.session)
    assert (status, body["error_code"]) == (400, "refresh_token_not_found")
    # 아직 만료되지 않은 토큰으로 Auth에서 앱을 다시 등록하지도 못한다
    assert enroll(mfa.token, "옛 세션")[0] == 403
    # 다음 로그인에서 새로 등록한다
    assert_mfa_required(make_app(), login(*admin_account))
    assert me(make_app(), login_mfa(*admin_account).token)[0] == 200


def test_reset_failure_changes_nothing(
    admin_account: Account,
    migration_url: str,
    migration_connect: Connect,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mfa = login_mfa(*admin_account)
    monkeypatch.setattr(reset_admin_mfa, "STATEMENT_TIMEOUT_MS", 300)
    with migration_connect() as blocker:
        # 세션을 지운 뒤 인증 앱을 지우다 실패하는 상황
        blocker.execute("select 1 from auth.mfa_factors where id = %s for update", (mfa.factor_id,))
        with pytest.raises(AdminSetupError, match="완료로 보지 말고"):
            reset_admin_mfa.reset_mfa(SecretStr(migration_url), admin_account[0])
    status, renewed = refresh(mfa.session)  # 세션 삭제도 되돌려졌다
    assert status == 200 and token_claims(renewed["access_token"])["aal"] == "aal2"


def test_reset_refuses_non_admin(users: Users, migration_url: str) -> None:
    email, password = new_email(), new_password()
    users.plain_user(email, password)
    mfa = login_mfa(email, password)
    for target in (email, new_email()):
        with pytest.raises(AdminSetupError, match="찾지 못했습니다"):
            reset_admin_mfa.reset_mfa(SecretStr(migration_url), target)
    assert refresh(mfa.session)[0] == 200


def test_reset_does_not_report_success_when_rls_hides_rows(
    admin_account: Account, api_login: ApiLogin
) -> None:
    # 권한이 모자란 연결이면 "지울 것 없음"이 아니라 실패다
    login_mfa(*admin_account)
    with pytest.raises(AdminSetupError, match=psycopg.errors.InsufficientPrivilege.__name__):
        reset_admin_mfa.reset_mfa(SecretStr(api_login.url), admin_account[0])
