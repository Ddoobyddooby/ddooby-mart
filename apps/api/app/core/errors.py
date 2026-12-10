"""공통 오류 응답 (API 계약 초안: docs/api/contract.md 2절).

모든 오류는 같은 모양으로 내려간다:

    {"error": {"code": "NOT_FOUND", "message": "...", "details": [], "request_id": "..."}}

- `code`: 기계가 분기하는 값. 대문자 스네이크, 한 번 공개하면 의미를 바꾸지 않는다.
- `message`: 사람이 읽는 설명. 문구는 바뀔 수 있으므로 클라이언트가 분기에 쓰지 않는다.
- `details`: 필드 단위 오류 목록(주로 422). 없으면 빈 배열.
- `request_id`: 응답 헤더 `X-Request-ID`와 같은 값. 문의·로그 대조용.
"""

import logging
from collections.abc import Mapping, Sequence
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.request_id import REQUEST_ID_HEADER, get_request_id

logger = logging.getLogger(__name__)


class ErrorDetail(BaseModel):
    loc: list[str | int] = Field(description="오류 위치. 예: ['query', 'limit']")
    message: str
    type: str = Field(description="검증 오류 종류. 예: 'greater_than_equal'")


class ErrorBody(BaseModel):
    code: str = Field(examples=["NOT_FOUND"])
    message: str = Field(examples=["요청한 리소스를 찾을 수 없습니다."])
    details: list[ErrorDetail] = Field(default_factory=list[ErrorDetail])
    request_id: str | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


# HTTP status → 기본 오류 코드. 도메인 오류는 AppError로 더 구체적인 code를 쓴다.
STATUS_CODES: dict[int, str] = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    413: "PAYLOAD_TOO_LARGE",
    415: "UNSUPPORTED_MEDIA_TYPE",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    500: "INTERNAL_ERROR",
    503: "SERVICE_UNAVAILABLE",
}

DEFAULT_MESSAGES: dict[int, str] = {
    400: "잘못된 요청입니다.",
    401: "인증이 필요합니다.",
    403: "권한이 없습니다.",
    404: "요청한 리소스를 찾을 수 없습니다.",
    405: "허용되지 않는 메서드입니다.",
    409: "현재 상태와 충돌하는 요청입니다.",
    413: "요청 본문이 너무 큽니다.",
    415: "지원하지 않는 형식입니다.",
    422: "입력값이 올바르지 않습니다.",
    429: "요청이 너무 많습니다. 잠시 후 다시 시도하세요.",
    500: "서버 내부 오류입니다.",
    503: "일시적으로 사용할 수 없습니다.",
}


class AppError(Exception):
    """서비스·도메인 계층에서 던지는 오류. 핸들러가 공통 오류 응답으로 바꾼다."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Sequence[ErrorDetail] = (),
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = list(details)


def code_for_status(status_code: int) -> str:
    if status_code in STATUS_CODES:
        return STATUS_CODES[status_code]
    return "INTERNAL_ERROR" if status_code >= 500 else "BAD_REQUEST"


def _phrase(status_code: int) -> str | None:
    try:
        return HTTPStatus(status_code).phrase
    except ValueError:
        return None


def message_for_status(status_code: int) -> str:
    if status_code in DEFAULT_MESSAGES:
        return DEFAULT_MESSAGES[status_code]
    return _phrase(status_code) or DEFAULT_MESSAGES[500]


def error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: Sequence[ErrorDetail] = (),
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorBody(
            code=code,
            message=message,
            details=list(details),
            request_id=get_request_id(request),
        )
    )
    response_headers = dict(headers or {})
    if body.error.request_id:
        # 500 핸들러는 가장 바깥 미들웨어에서 돌기 때문에 헤더를 여기서 직접 붙인다.
        response_headers[REQUEST_ID_HEADER] = body.error.request_id
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(mode="json"),
        headers=response_headers,
    )


async def _handle_app_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    return error_response(request, exc.status_code, exc.code, exc.message, exc.details)


async def _handle_http_exception(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    # detail이 문자열이면 의도한 사용자 메시지로 본다. 그 외(dict 등)는 내부 정보일 수 있어 숨긴다.
    detail: Any = exc.detail  # 타입 선언은 str이지만 FastAPI HTTPException은 dict 등도 받는다
    message = (
        detail
        if isinstance(detail, str) and detail and detail != _phrase(exc.status_code)
        else message_for_status(exc.status_code)
    )
    return error_response(
        request,
        exc.status_code,
        code_for_status(exc.status_code),
        message,
        headers=dict(exc.headers) if exc.headers else None,
    )


def _validation_detail(err: Mapping[str, Any]) -> ErrorDetail:
    raw_loc: Sequence[object] = err.get("loc", ())
    return ErrorDetail(
        loc=[part for part in raw_loc if isinstance(part, str | int)],
        message=str(err.get("msg", "")),
        type=str(err.get("type", "")),
    )


async def _handle_validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    errors: Sequence[Mapping[str, Any]] = exc.errors()
    details = [_validation_detail(err) for err in errors]
    return error_response(request, 422, "VALIDATION_ERROR", DEFAULT_MESSAGES[422], details)


async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
    # 원인은 서버 로그에만 남기고 응답에는 내부 정보를 넣지 않는다.
    logger.exception("처리되지 않은 오류 (request_id=%s)", get_request_id(request))
    return error_response(request, 500, "INTERNAL_ERROR", DEFAULT_MESSAGES[500])


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(Exception, _handle_unexpected)


# OpenAPI에 공통으로 붙이는 오류 응답 선언. FastAPI 기본 422(HTTPValidationError)를 대체한다.
COMMON_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    422: {"model": ErrorResponse, "description": "입력값 검증 실패 (VALIDATION_ERROR)"},
    500: {"model": ErrorResponse, "description": "서버 내부 오류 (INTERNAL_ERROR)"},
}
