"""5xx 응답·로그에 내부 문자열(더미 비밀)이 남지 않는지 확인한다 (T03 리뷰 S1)."""

import logging
from collections.abc import Callable

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core.errors import AppError, ErrorDetail, ErrorResponse

DUMMY_SECRET = "dummy-secret"
DUMMY_DSN = f"postgresql://u:{DUMMY_SECRET}@h/db"
ORIGIN = "http://127.0.0.1:3000"


def _leaky_app(app_factory: Callable[..., FastAPI]) -> FastAPI:
    app = app_factory(cors_allowed_origins=ORIGIN)

    @app.get("/_test/http-500")
    def http_500() -> None:
        raise HTTPException(
            status_code=500,
            detail=f"connect failed: {DUMMY_DSN}",
            headers={"X-Debug": DUMMY_DSN, "Retry-After": "5"},
        )

    @app.get("/_test/http-500-dict")
    def http_500_dict() -> None:
        raise HTTPException(status_code=500, detail={"dsn": DUMMY_DSN})

    @app.get("/_test/app-503")
    def app_503() -> None:
        raise AppError(
            503,
            "DATABASE_UNAVAILABLE",
            f"db down: {DUMMY_DSN}",
            [ErrorDetail(loc=["dsn"], message=DUMMY_DSN, type="internal")],
        )

    @app.get("/_test/app-bad-code")
    def app_bad_code() -> None:
        raise AppError(502, f"BAD {DUMMY_SECRET}", "x")

    @app.get("/_test/crash/{item_id}")
    def crash(item_id: str) -> None:
        raise RuntimeError(f"psycopg could not connect to {DUMMY_DSN} for {item_id}")

    return app


def _assert_no_secret(res_text: str, headers: dict[str, str], log_text: str) -> None:
    assert DUMMY_SECRET not in res_text
    assert all(DUMMY_SECRET not in v for v in headers.values())
    assert DUMMY_SECRET not in log_text


@pytest.fixture
def client_and_logs(
    app_factory: Callable[..., FastAPI], caplog: pytest.LogCaptureFixture
) -> tuple[TestClient, pytest.LogCaptureFixture]:
    caplog.set_level(logging.DEBUG)  # 모든 로거(uvicorn·starlette 포함)를 잡는다
    # raise_server_exceptions=True(기본): 앱이 예외를 다시 던지면 테스트가 실패한다.
    # = Uvicorn까지 예외(와 그 메시지가 담긴 스택)가 올라가지 않는다는 확인.
    return TestClient(_leaky_app(app_factory)), caplog


def test_explicit_http_500_uses_fixed_message(
    client_and_logs: tuple[TestClient, pytest.LogCaptureFixture],
) -> None:
    client, caplog = client_and_logs
    res = client.get("/_test/http-500")

    assert res.status_code == 500
    body = ErrorResponse.model_validate(res.json())
    assert body.error.code == "INTERNAL_ERROR"
    assert body.error.message == "서버 내부 오류입니다."
    assert res.headers["Retry-After"] == "5"
    assert "X-Debug" not in res.headers
    _assert_no_secret(res.text, dict(res.headers), caplog.text)


def test_explicit_http_500_with_dict_detail(
    client_and_logs: tuple[TestClient, pytest.LogCaptureFixture],
) -> None:
    client, caplog = client_and_logs
    res = client.get("/_test/http-500-dict")

    assert res.status_code == 500
    _assert_no_secret(res.text, dict(res.headers), caplog.text)


def test_app_error_5xx_keeps_code_but_hides_message_and_details(
    client_and_logs: tuple[TestClient, pytest.LogCaptureFixture],
) -> None:
    client, caplog = client_and_logs
    res = client.get("/_test/app-503")

    assert res.status_code == 503
    body = ErrorResponse.model_validate(res.json())
    assert body.error.code == "DATABASE_UNAVAILABLE"
    assert body.error.message == "일시적으로 사용할 수 없습니다."
    assert body.error.details == []
    _assert_no_secret(res.text, dict(res.headers), caplog.text)
    assert "DATABASE_UNAVAILABLE" in caplog.text  # 로그에는 코드·요청 ID만


def test_app_error_with_malformed_code_falls_back(
    client_and_logs: tuple[TestClient, pytest.LogCaptureFixture],
) -> None:
    client, caplog = client_and_logs
    res = client.get("/_test/app-bad-code")

    assert res.status_code == 502
    assert res.json()["error"]["code"] == "INTERNAL_ERROR"
    _assert_no_secret(res.text, dict(res.headers), caplog.text)


def test_unhandled_500_hides_message_in_response_and_logs(
    client_and_logs: tuple[TestClient, pytest.LogCaptureFixture],
) -> None:
    client, caplog = client_and_logs
    res = client.get("/_test/crash/private-item-42", headers={"X-Request-ID": "trace-500"})

    assert res.status_code == 500
    body = ErrorResponse.model_validate(res.json())
    assert body.error.code == "INTERNAL_ERROR"
    assert body.error.request_id == "trace-500"
    assert res.headers["X-Request-ID"] == "trace-500"
    _assert_no_secret(res.text, dict(res.headers), caplog.text)
    # 허용된 정보만: 요청 ID, 예외 클래스, 경로 템플릿(실제 경로 값 아님)
    assert "request_id=trace-500" in caplog.text
    assert "builtins.RuntimeError" in caplog.text
    assert "route=/_test/crash/{item_id}" in caplog.text
    # 실제 경로 값은 서버 쪽 로그에 없다(테스트 클라이언트 httpx2의 요청 로그는 제외).
    server_log = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))
    assert "private-item-42" not in server_log


def test_unhandled_500_has_cors_header_for_allowed_origin(
    client_and_logs: tuple[TestClient, pytest.LogCaptureFixture],
) -> None:
    client, _ = client_and_logs
    res = client.get("/_test/crash/1", headers={"Origin": ORIGIN})

    assert res.status_code == 500
    assert res.headers["access-control-allow-origin"] == ORIGIN
    assert res.headers["X-Request-ID"]
    assert res.json()["error"]["code"] == "INTERNAL_ERROR"


def test_unhandled_500_has_no_cors_header_for_other_origin(
    client_and_logs: tuple[TestClient, pytest.LogCaptureFixture],
) -> None:
    client, _ = client_and_logs
    res = client.get("/_test/crash/1", headers={"Origin": "http://evil.test"})

    assert res.status_code == 500
    assert "access-control-allow-origin" not in res.headers
