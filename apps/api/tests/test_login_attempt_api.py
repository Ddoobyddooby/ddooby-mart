"""로그인 시도 제한 내부 경로 (T05-F, contract.md 5.21절). DB 없이 볼 수 있는 부분."""

import json
import logging
import uuid
from collections.abc import Callable
from ipaddress import ip_address

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.internal import normalize_ip
from app.db.connection import get_db
from app.modules.login_attempt.service import normalize_email
from tests.auth_helpers import totp_code
from tests.conftest import UNREACHABLE_DATABASE_URL

START = "/api/v1/internal/login-attempts"
RELEASE = f"{START}/{uuid.uuid4()}/release"
KEY = "k" * 32
EMAIL = "secret-person@example.com"
BODY = {"purpose": "PASSWORD", "email": EMAIL, "client_ip": "203.0.113.7"}


@pytest.fixture
def internal(app_factory: Callable[..., FastAPI]) -> TestClient:
    return TestClient(
        app_factory(
            database_url=SecretStr(UNREACHABLE_DATABASE_URL), internal_api_key=SecretStr(KEY)
        )
    )


@pytest.mark.parametrize("path", [START, RELEASE])
@pytest.mark.parametrize("key", [None, "", "k" * 31, "k" * 33, "키".encode() * 11])
def test_wrong_key_is_401_without_touching_db(
    internal: TestClient, path: str, key: str | bytes | None
) -> None:
    headers = {} if key is None else {"X-Internal-Key": key}
    response = internal.post(path, json=BODY, headers=headers)  # pyright: ignore[reportArgumentType]
    # DB에 닿으면 503이다
    assert (response.status_code, response.json()["error"]["code"]) == (401, "UNAUTHORIZED")
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("path", [START, RELEASE])
@pytest.mark.parametrize("configured", [None, SecretStr("short")])
def test_missing_or_short_server_key_is_503(
    app_factory: Callable[..., FastAPI], path: str, configured: SecretStr | None
) -> None:
    client = TestClient(app_factory(internal_api_key=configured))
    sent = configured.get_secret_value() if configured else ""
    response = client.post(path, json=BODY, headers={"X-Internal-Key": sent})
    assert (response.status_code, response.json()["error"]["code"]) == (503, "SERVICE_UNAVAILABLE")


def test_db_down_is_503(internal: TestClient) -> None:
    response = internal.post(START, json=BODY, headers={"X-Internal-Key": KEY})
    assert (response.status_code, response.json()["error"]["code"]) == (503, "DATABASE_UNAVAILABLE")


def test_internal_paths_are_not_documented(app_factory: Callable[..., FastAPI]) -> None:
    text = json.dumps(app_factory().openapi())
    assert "internal" not in text.lower().replace("internal_error", "")
    assert "LoginAttempt" not in text


@pytest.mark.parametrize(
    "body",
    [
        {**BODY, "purpose": EMAIL},
        {**BODY, "email": [EMAIL]},
        {**BODY, "email": EMAIL * 20},
        {**BODY, "email": EMAIL + "\ud800"},
        {**BODY, "email": "   "},
        {**BODY, "client_ip": EMAIL},
        {**BODY, "client_ip": ""},
        {"purpose": "TOTP", "email": EMAIL},
        [EMAIL],
        EMAIL,
    ],
)
def test_validation_error_does_not_echo_input(
    app_factory: Callable[..., FastAPI],
    caplog: pytest.LogCaptureFixture,
    body: object,
) -> None:
    caplog.set_level(logging.DEBUG)
    app = app_factory(internal_api_key=SecretStr(KEY))
    app.dependency_overrides[get_db] = lambda: None
    response = TestClient(app).post(
        START,
        content=json.dumps(body),  # 짝 없는 서로게이트도 그대로 보낸다
        headers={"X-Internal-Key": KEY, "Content-Type": "application/json"},
    )
    assert response.status_code == 422, response.text
    for text in (response.text, caplog.text):
        assert "secret-person" not in text


def test_broken_json_does_not_echo_input(internal: TestClient) -> None:
    response = internal.post(
        START,
        content=f'{{"email": "{EMAIL}" oops',
        headers={"X-Internal-Key": KEY, "Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert "secret-person" not in response.text


def test_email_is_folded_like_supabase_auth() -> None:
    # 실제 Auth는 'İ'를 'i'로 접어 같은 계정으로 로그인시킨다(2026-12-26 실측)
    assert normalize_email("  ADM\u0130N@Example.COM ") == "admin@example.com"


@pytest.mark.parametrize(
    ("left", "right", "same"),
    [
        ("203.0.113.7", "::ffff:203.0.113.7", True),
        ("203.0.113.7", "203.0.113.8", False),
        ("2001:db8:1:2::1", "2001:db8:1:2:ffff::9", True),
        ("2001:db8:1:2::1", "2001:db8:1:3::1", False),
        ("fe80::1%eth0", "fe80::1", True),
    ],
)
def test_ip_grouping(left: str, right: str, same: bool) -> None:
    assert (normalize_ip(ip_address(left)) == normalize_ip(ip_address(right))) is same
    assert normalize_ip(None) != normalize_ip(ip_address(left))


def test_totp_helper_matches_rfc6238() -> None:
    # RFC 6238 부록 B(SHA-1, 8자리)의 뒤 6자리
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert [totp_code(secret, at) for at in (59, 1111111109, 2000000000)] == [
        "287082",
        "081804",
        "279037",
    ]
