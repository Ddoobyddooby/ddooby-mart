"""5xx 응답·로그에 내부 문자열(더미 비밀)이 남지 않는지 확인한다 (T03 리뷰 S1)."""

import logging
from collections.abc import Callable

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core.errors import AppError, ErrorDetail, ErrorResponse, register_error_codes

DUMMY_SECRET = "dummy-secret"
DUMMY_DSN = f"postgresql://u:{DUMMY_SECRET}@h/db"
ORIGIN = "http://127.0.0.1:3000"
DUMMY_CODE = "DB_PASSWORD_DUMMY_SECRET_9F2A"

RETRY_AFTER_CASES = {
    "secret": DUMMY_DSN,
    "secret-upper": DUMMY_CODE,
    "delay": "5",
    "date": "Wed, 21 Oct 2026 07:28:00 GMT",
    "bad-date": "Wed, 32 Oct 2026 07:28:00 GMT",
    "neg": "-5",
    "space": " 5",
    "float": "5.0",
    "huge": "1" * 11,
}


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

    @app.get("/_test/http-503-retry/{value}")
    def http_503_retry(value: str) -> None:
        raise HTTPException(status_code=503, headers={"Retry-After": RETRY_AFTER_CASES[value]})

    @app.get("/_test/app-503-unregistered")
    def app_503_unregistered() -> None:
        # 대문자·숫자·밑줄 형식은 맞지만 등록되지 않은 코드(내부값이 섞인 경우)
        raise AppError(503, DUMMY_CODE, "x")

    @app.get("/_test/app-503-retry")
    def app_503_retry() -> None:
        raise HTTPException(status_code=500, headers={"Retry-After": DUMMY_SECRET})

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


@pytest.mark.parametrize(
    "case", ["secret", "secret-upper", "bad-date", "neg", "space", "float", "huge"]
)
def test_5xx_drops_invalid_retry_after(
    client_and_logs: tuple[TestClient, pytest.LogCaptureFixture], case: str
) -> None:
    client, caplog = client_and_logs
    res = client.get(f"/_test/http-503-retry/{case}")

    assert res.status_code == 503
    assert "retry-after" not in res.headers
    assert res.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
    _assert_no_secret(res.text, dict(res.headers), caplog.text)
    assert "DUMMY_SECRET" not in caplog.text


@pytest.mark.parametrize(
    ("case", "expected"),
    [("delay", "5"), ("date", "Wed, 21 Oct 2026 07:28:00 GMT")],
)
def test_5xx_keeps_valid_retry_after(
    client_and_logs: tuple[TestClient, pytest.LogCaptureFixture], case: str, expected: str
) -> None:
    client, _ = client_and_logs
    res = client.get(f"/_test/http-503-retry/{case}")

    assert res.status_code == 503
    assert res.headers["retry-after"] == expected


def test_app_error_5xx_unregistered_code_is_replaced_in_body_and_logs(
    client_and_logs: tuple[TestClient, pytest.LogCaptureFixture],
) -> None:
    client, caplog = client_and_logs
    res = client.get("/_test/app-503-unregistered")

    assert res.status_code == 503
    assert res.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
    assert DUMMY_CODE not in res.text
    assert all(DUMMY_CODE not in v for v in res.headers.values())
    assert DUMMY_CODE not in caplog.text
    assert "code_registered=False" in caplog.text


def test_registered_public_code_is_kept(
    client_and_logs: tuple[TestClient, pytest.LogCaptureFixture],
) -> None:
    client, caplog = client_and_logs
    res = client.get("/_test/app-503")

    assert res.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert "code=DATABASE_UNAVAILABLE code_registered=True" in caplog.text


def test_retry_after_on_500_with_secret_is_dropped(
    client_and_logs: tuple[TestClient, pytest.LogCaptureFixture],
) -> None:
    client, caplog = client_and_logs
    res = client.get("/_test/app-503-retry")

    assert res.status_code == 500
    assert "retry-after" not in res.headers
    _assert_no_secret(res.text, dict(res.headers), caplog.text)


def test_register_error_codes_rejects_bad_format() -> None:
    with pytest.raises(ValueError):
        register_error_codes("bad code")
