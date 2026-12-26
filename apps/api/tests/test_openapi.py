from typing import Any

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from tests.conftest import make_settings


def test_openapi_lists_health_endpoints(client: TestClient) -> None:
    res = client.get("/openapi.json")

    assert res.status_code == 200
    spec: dict[str, Any] = res.json()
    assert spec["info"]["title"] == "ddooby-mart API"
    assert "/health/live" in spec["paths"]
    assert "/health/ready" in spec["paths"]
    assert "ErrorResponse" in spec["components"]["schemas"]


def test_docs_page_is_served(client: TestClient) -> None:
    res = client.get("/docs")

    assert res.status_code == 200
    assert "swagger" in res.text.lower()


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
