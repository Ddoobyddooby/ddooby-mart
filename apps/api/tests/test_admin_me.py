"""GET /api/v1/admin/me (T05). JWKS·관리자 조회는 가짜로 바꾼다. 실제 Auth·DB 경로는 tests/db."""

import logging
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import SecretStr

from app.core.security import JWKSCache
from app.modules.admin import dependencies
from app.modules.admin.repository import AdminLookupUnavailableError, AdminUser
from tests.auth_helpers import (
    AUDIENCE,
    ISSUER,
    FakeClock,
    FakeJWKS,
    SigningKey,
    claims,
    ec_key,
    hs256_token,
    jwks_body,
    sign,
    unsigned_token,
)

ME = "/api/v1/admin/me"


def fixed_cache(cache: JWKSCache) -> Callable[[str], JWKSCache]:
    def get(url: str) -> JWKSCache:
        return cache

    return get


FAKE_DB_URL = "postgresql://api:pw@127.0.0.1:9/postgres"


@dataclass
class FakeAdmins:
    rows: dict[uuid.UUID, str | None] = field(default_factory=dict[uuid.UUID, str | None])
    down: bool = False
    calls: list[uuid.UUID] = field(default_factory=list[uuid.UUID])

    def __call__(self, database_url: str, user_id: uuid.UUID) -> AdminUser | None:
        self.calls.append(user_id)
        if self.down:
            raise AdminLookupUnavailableError
        if user_id not in self.rows:
            return None
        return AdminUser(user_id=user_id, display_name=self.rows[user_id])


@dataclass
class Env:
    client: TestClient
    key: SigningKey
    jwks: FakeJWKS
    admins: FakeAdmins

    def get(self, token: str | None = None, header: str | None = None) -> Response:
        headers = {"Authorization": header or f"Bearer {token}"} if (token or header) else {}
        return self.client.get(ME, headers=headers)


@pytest.fixture
def env(app_factory: Callable[..., FastAPI], monkeypatch: pytest.MonkeyPatch) -> Iterator[Env]:
    key = ec_key()
    jwks = FakeJWKS(jwks_body(key))
    cache = JWKSCache("unused", fetcher=jwks, clock=FakeClock())
    admins = FakeAdmins()
    monkeypatch.setattr(dependencies, "get_jwks_cache", fixed_cache(cache))
    monkeypatch.setattr(dependencies, "find_active_admin", admins)
    app = app_factory(
        database_url=SecretStr(FAKE_DB_URL),
        supabase_url="http://127.0.0.1:54321",
        supabase_jwt_issuer=ISSUER,
        supabase_jwt_audience=AUDIENCE,
    )
    with TestClient(app) as client:
        yield Env(client, key, jwks, admins)


def assert_error(response: Response, status: int, code: str) -> None:
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["error"]["code"] == code
    assert body["error"]["details"] == []
    assert body["error"]["request_id"] == response.headers["x-request-id"]


def test_admin_gets_profile(env: Env) -> None:
    user = uuid.uuid4()
    env.admins.rows[user] = "운영자"
    response = env.get(sign(env.key, claims(sub=str(user))))
    assert response.status_code == 200
    assert response.json() == {"user_id": str(user), "display_name": "운영자"}
    assert response.headers["cache-control"] == "no-store"


def test_null_display_name_is_null(env: Env) -> None:
    user = uuid.uuid4()
    env.admins.rows[user] = None
    response = env.get(sign(env.key, claims(sub=str(user))))
    assert response.json() == {"user_id": str(user), "display_name": None}


def test_non_admin_is_forbidden(env: Env) -> None:
    response = env.get(sign(env.key))
    assert_error(response, 403, "FORBIDDEN")
    assert len(env.admins.calls) == 1


def bad_tokens(env: Env) -> dict[str, str]:
    other = ec_key(kid=env.key.kid)
    return {
        "expired": sign(env.key, claims(exp=1_000_000)),
        "wrong_iss": sign(env.key, claims(iss="https://evil.example/auth/v1")),
        "wrong_aud": sign(env.key, claims(aud="anon")),
        "other_key": sign(other),
        "alg_none": unsigned_token(env.key.kid),
        "hs256": hs256_token(b"secret", env.key.kid),
        "unknown_kid": sign(ec_key()),
        "garbage": "a.b.c",
    }


@pytest.mark.parametrize(
    "case",
    [
        "expired",
        "wrong_iss",
        "wrong_aud",
        "other_key",
        "alg_none",
        "hs256",
        "unknown_kid",
        "garbage",
    ],
)
def test_invalid_token_is_unauthorized(env: Env, case: str) -> None:
    response = env.get(bad_tokens(env)[case])
    assert_error(response, 401, "UNAUTHORIZED")
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["error"]["message"] == "인증이 필요합니다."
    assert env.admins.calls == []  # 토큰이 틀리면 DB를 보지 않는다


@pytest.mark.parametrize("header", [None, "Basic dXNlcjpwYXNz", "Bearer", "Bearer a.b"])
def test_missing_or_malformed_header_is_unauthorized(env: Env, header: str | None) -> None:
    response = env.get(header=header)
    assert_error(response, 401, "UNAUTHORIZED")
    assert response.headers["www-authenticate"] == "Bearer"


def test_jwks_down_is_503_not_401(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = JWKSCache("unused", fetcher=FakeJWKS(None), clock=FakeClock())
    monkeypatch.setattr(dependencies, "get_jwks_cache", fixed_cache(cache))
    assert_error(env.get(sign(env.key)), 503, "SERVICE_UNAVAILABLE")


def test_admin_db_down_is_503(env: Env) -> None:
    env.admins.down = True
    assert_error(env.get(sign(env.key)), 503, "DATABASE_UNAVAILABLE")


@pytest.mark.parametrize(
    "missing", ["supabase_url", "supabase_jwt_issuer", "supabase_jwt_audience"]
)
def test_missing_auth_settings_is_503(app_factory: Callable[..., FastAPI], missing: str) -> None:
    values: dict[str, object] = {
        "database_url": SecretStr(FAKE_DB_URL),
        "supabase_url": "http://127.0.0.1:54321",
        "supabase_jwt_issuer": ISSUER,
        "supabase_jwt_audience": AUDIENCE,
    }
    values[missing] = None
    key = ec_key()
    with TestClient(app_factory(**values)) as client:
        response = client.get(ME, headers={"Authorization": f"Bearer {sign(key)}"})
    assert_error(response, 503, "SERVICE_UNAVAILABLE")


def test_missing_database_url_is_503(env: Env, app_factory: Callable[..., FastAPI]) -> None:
    app = app_factory(
        database_url=None,
        supabase_url="http://127.0.0.1:54321",
        supabase_jwt_issuer=ISSUER,
        supabase_jwt_audience=AUDIENCE,
    )
    with TestClient(app) as client:
        response = client.get(ME, headers={"Authorization": f"Bearer {sign(env.key)}"})
    assert_error(response, 503, "DATABASE_UNAVAILABLE")


def test_logs_do_not_contain_token_or_subject(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    user = uuid.uuid4()
    tokens = [sign(env.key, claims(sub=str(user))), sign(env.key, claims(exp=1_000_000))]
    for token in tokens:
        env.get(token)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "auth_rejected reason=ExpiredSignatureError" in text
    assert "admin_forbidden" in text
    for token in tokens:
        for part in token.split("."):
            assert part not in text
    assert str(user) not in text


def test_non_admin_paths_are_not_no_store(client: TestClient) -> None:
    assert "cache-control" not in client.get("/health/live").headers


def test_openapi_documents_admin_me(client: TestClient) -> None:
    spec = client.get("/openapi.json").json()
    op = spec["paths"][ME]["get"]
    assert {"200", "401", "403", "503"} <= set(op["responses"])
    schema = spec["components"]["schemas"]["AdminMe"]
    assert schema["required"] == ["user_id", "display_name"]
    assert {"type": "null"} in schema["properties"]["display_name"]["anyOf"]
    # Authorization은 헤더 파라미터로 노출하지 않는다(보안 스키마는 계약 문서에서 설명)
    assert all(p.get("name", "").lower() != "authorization" for p in op.get("parameters", []))
