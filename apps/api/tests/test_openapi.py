from collections.abc import Callable
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from tests.conftest import make_settings


@pytest.fixture
def docs_client(app_factory: Callable[..., FastAPI]) -> TestClient:
    return TestClient(app_factory(api_docs_enabled=True))


def test_openapi_lists_health_endpoints(docs_client: TestClient) -> None:
    res = docs_client.get("/openapi.json")

    assert res.status_code == 200
    spec: dict[str, Any] = res.json()
    assert spec["info"]["title"] == "ddooby-mart API"
    assert "/health/live" in spec["paths"]
    assert "/health/ready" in spec["paths"]
    assert "ErrorResponse" in spec["components"]["schemas"]


def test_docs_page_is_served(docs_client: TestClient) -> None:
    res = docs_client.get("/docs")

    assert res.status_code == 200
    assert "swagger" in res.text.lower()


@pytest.mark.parametrize("path", ["/docs", "/docs/oauth2-redirect", "/openapi.json", "/redoc"])
def test_docs_are_off_by_default(client: TestClient, path: str) -> None:
    """꺼지면 다른 없는 경로와 구분되지 않는다."""
    res, missing = client.get(path), client.get("/no-such-path")

    assert res.status_code == missing.status_code == 404
    bodies = [r.json()["error"] for r in (res, missing)]
    assert [b.pop("request_id") for b in bodies] == [
        r.headers["X-Request-ID"] for r in (res, missing)
    ]
    assert bodies[0] == bodies[1]


def test_docs_setting_comes_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for value, expected in (("true", True), ("false", False), ("", False)):
        monkeypatch.setenv("API_DOCS_ENABLED", value)
        assert Settings(_env_file=None).api_docs_enabled is expected  # pyright: ignore[reportCallIssue]
    monkeypatch.delenv("API_DOCS_ENABLED")
    assert Settings(_env_file=None).api_docs_enabled is False  # pyright: ignore[reportCallIssue]


def test_docs_setting_does_not_change_the_contract(app_factory: Callable[..., FastAPI]) -> None:
    assert app_factory().openapi() == app_factory(api_docs_enabled=True).openapi()


def test_settings_reads_env_names_from_env_example(monkeypatch: Any) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@localhost:5432/db")
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "http://a.test, http://b.test,")
    monkeypatch.setenv("AI_MONTHLY_BUDGET_USD", "")  # 빈 값은 미설정으로 본다

    settings = Settings(_env_file=None)  # pyright: ignore[reportCallIssue]

    assert isinstance(settings.database_url, SecretStr)
    assert "u:p@" not in repr(settings)
    assert settings.cors_origins == ["http://a.test", "http://b.test"]
    assert settings.ai_monthly_budget_usd is None


def test_make_settings_ignores_process_env(monkeypatch: Any) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://should-not-be-used")

    assert make_settings().database_url is None


def test_cors_preflight_allows_configured_origin_only() -> None:
    from fastapi.testclient import TestClient as Client

    from app.main import create_app

    app = create_app(make_settings(cors_allowed_origins="http://127.0.0.1:3000"))
    with Client(app) as c:
        allowed = c.options(
            "/health/live",
            headers={"Origin": "http://127.0.0.1:3000", "Access-Control-Request-Method": "GET"},
        )
        denied = c.options(
            "/health/live",
            headers={"Origin": "http://evil.test", "Access-Control-Request-Method": "GET"},
        )
        simple_allowed = c.get("/health/live", headers={"Origin": "http://127.0.0.1:3000"})
        simple_denied = c.get("/health/live", headers={"Origin": "http://evil.test"})

    assert allowed.status_code == 200
    assert allowed.headers.get("access-control-allow-origin") == "http://127.0.0.1:3000"
    # 웹 프록시가 넘기는 메서드와 같다(가림 저장이 PUT)
    methods = {m.strip() for m in allowed.headers["access-control-allow-methods"].split(",")}
    assert methods == {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"}
    # preflight는 CORS 프로토콜 응답이라 공통 오류 모양을 쓰지 않는다(contract.md 2절 예외).
    # 대신 요청 ID는 허용·거절 모두 붙는다.
    assert allowed.headers["X-Request-ID"]
    assert denied.status_code == 400
    assert "access-control-allow-origin" not in denied.headers
    assert denied.headers["X-Request-ID"]
    assert simple_allowed.headers["access-control-allow-origin"] == "http://127.0.0.1:3000"
    assert "X-Request-ID" in simple_allowed.headers["access-control-expose-headers"]
    assert "access-control-allow-origin" not in simple_denied.headers
