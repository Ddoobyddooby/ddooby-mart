from collections.abc import Callable
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core.errors import AppError, ErrorResponse
from app.core.pagination import CursorPage, PageParams, page_params


def _assert_error_shape(body: dict[str, Any], code: str) -> None:
    # 공통 오류 스키마로 검증된다 = 모양이 계약과 같다.
    parsed = ErrorResponse.model_validate(body)
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details", "request_id"}
    assert parsed.error.code == code
    assert parsed.error.message


def _app_with_test_routes(app_factory: Callable[..., FastAPI]) -> FastAPI:
    app = app_factory()

    @app.get("/_test/app-error")
    def raise_app_error() -> None:
        raise AppError(409, "PRICE_ALREADY_REVOKED", "이미 철회된 가격입니다.")

    @app.get("/_test/http-error")
    def raise_http_error() -> None:
        raise HTTPException(status_code=403)

    @app.get("/_test/crash")
    def crash() -> None:
        raise RuntimeError("secret internal detail")

    @app.get("/_test/items")
    def items(page: Annotated[PageParams, Depends(page_params)]) -> CursorPage[int]:
        return CursorPage[int](items=list(range(page.limit)), next_cursor=None)

    return app


def test_unknown_path_returns_404_error_shape(client: TestClient) -> None:
    res = client.get("/api/v1/does-not-exist")

    assert res.status_code == 404
    _assert_error_shape(res.json(), "NOT_FOUND")
    assert res.json()["error"]["request_id"] == res.headers["X-Request-ID"]


def test_wrong_method_returns_405_error_shape(client: TestClient) -> None:
    res = client.post("/health/live")

    assert res.status_code == 405
    _assert_error_shape(res.json(), "METHOD_NOT_ALLOWED")
    assert "GET" in res.headers["Allow"]


def test_validation_error_returns_422_with_field_details(
    app_factory: Callable[..., FastAPI],
) -> None:
    with TestClient(_app_with_test_routes(app_factory)) as c:
        res = c.get("/_test/items", params={"limit": 0})

    assert res.status_code == 422
    body = res.json()
    _assert_error_shape(body, "VALIDATION_ERROR")
    assert body["error"]["details"][0]["loc"] == ["query", "limit"]
    assert body["error"]["details"][0]["type"] == "greater_than_equal"


def test_app_error_keeps_domain_code(app_factory: Callable[..., FastAPI]) -> None:
    with TestClient(_app_with_test_routes(app_factory)) as c:
        res = c.get("/_test/app-error")

    assert res.status_code == 409
    _assert_error_shape(res.json(), "PRICE_ALREADY_REVOKED")
    assert res.json()["error"]["message"] == "이미 철회된 가격입니다."


def test_http_exception_maps_to_default_code_and_message(
    app_factory: Callable[..., FastAPI],
) -> None:
    with TestClient(_app_with_test_routes(app_factory)) as c:
        res = c.get("/_test/http-error")

    assert res.status_code == 403
    _assert_error_shape(res.json(), "FORBIDDEN")
    assert res.json()["error"]["message"] == "권한이 없습니다."


def test_unexpected_error_returns_500_without_internal_detail(
    app_factory: Callable[..., FastAPI],
) -> None:
    # 기본 raise_server_exceptions=True: 예외가 앱 밖으로 다시 던져지지 않아야 통과한다.
    with TestClient(_app_with_test_routes(app_factory)) as c:
        res = c.get("/_test/crash", headers={"X-Request-ID": "trace-123"})

    assert res.status_code == 500
    _assert_error_shape(res.json(), "INTERNAL_ERROR")
    assert "secret internal detail" not in res.text
    assert res.json()["error"]["request_id"] == "trace-123"
    assert res.headers["X-Request-ID"] == "trace-123"


def test_unsafe_incoming_request_id_is_replaced(client: TestClient) -> None:
    res = client.get("/health/live", headers={"X-Request-ID": "bad id\twith spaces"})

    assert res.headers["X-Request-ID"] != "bad id\twith spaces"
    assert len(res.headers["X-Request-ID"]) == 32


def test_pagination_defaults(app_factory: Callable[..., FastAPI]) -> None:
    with TestClient(_app_with_test_routes(app_factory)) as c:
        res = c.get("/_test/items")

    assert res.status_code == 200
    assert res.json() == {"items": list(range(20)), "next_cursor": None}


def test_pagination_limit_above_max_is_rejected(app_factory: Callable[..., FastAPI]) -> None:
    with TestClient(_app_with_test_routes(app_factory)) as c:
        res = c.get("/_test/items", params={"limit": 101})

    assert res.status_code == 422
    _assert_error_shape(res.json(), "VALIDATION_ERROR")
