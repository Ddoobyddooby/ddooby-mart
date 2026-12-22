"""공통 오류 응답 (API 계약 초안: docs/api/contract.md 2절).

모든 오류는 같은 모양으로 내려간다:

    {"error": {"code": "NOT_FOUND", "message": "...", "details": [], "request_id": "..."}}

- `code`: 기계가 분기하는 값. 대문자 스네이크, 한 번 공개하면 의미를 바꾸지 않는다.
- `message`: 사람이 읽는 설명. 문구는 바뀔 수 있으므로 클라이언트가 분기에 쓰지 않는다.
- `details`: 필드 단위 오류 목록(주로 422). 없으면 빈 배열.
- `request_id`: 응답 헤더 `X-Request-ID`와 같은 값. 문의·로그 대조용.
"""

import logging
import re
import traceback
import uuid
from collections.abc import Mapping, Sequence
from email.utils import format_datetime, parsedate_to_datetime
from http import HTTPStatus
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.request_id import REQUEST_ID_HEADER, get_request_id

logger = logging.getLogger(__name__)


class ErrorDetail(BaseModel):
    loc: list[str | int] = Field(description="오류 위치. 예: ['query', 'limit']")
    message: str
    type: str = Field(description="검증 오류 종류. 예: 'greater_than_equal'")
    product_id: uuid.UUID | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="바코드 중복(409)에서만: 그 바코드가 이미 연결된 상품 id(관리자 전용, T07)",
    )
    existing_price_id: uuid.UUID | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="중복 가격(409 duplicate_price)에서만: 같은 관측일의 기존 현재 가격 id(T08)",
    )
    latest_price_id: uuid.UUID | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="이미 정정된 원본(409 superseded)에서만: 정정 체인의 최신 기록 id(T08)",
    )
    new_promotion_id: uuid.UUID | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="이미 기간 확정된 행사(409 already_confirmed)에서만: 대체한 새 행사 id(T08)",
    )
    price_ids: list[uuid.UUID] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="기간 확정 중 실효 비활성 가격(422 inactive)에서만: 해당 가격 id 전부(T08)",
    )
    existing_collection_id: uuid.UUID | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="같은 이미지(409 duplicate_image)에서만: 그 이미지가 이미 있는 수집 id(T11)",
    )
    existing_image_id: uuid.UUID | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="같은 이미지(409 duplicate_image)에서만: 이미 있는 이미지 id(T11)",
    )
    image_ids: list[uuid.UUID] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="확정 불가(409 images_not_verified)에서만: 아직 검증되지 않은 이미지 id(T11)",
    )
    item_id: uuid.UUID | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="일괄 승인 거부(409)에서만: 이 이유로 막힌 품목 id(T16)",
    )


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
    410: "GONE",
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
    410: "보관 기한이 지나 삭제된 리소스입니다.",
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
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = list(details)
        # 4xx에만 전달한다(예: 401의 WWW-Authenticate). 5xx는 _safe_headers 규칙을 따른다.
        self.headers = dict(headers or {})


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
        response_headers[REQUEST_ID_HEADER] = body.error.request_id
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(mode="json"),
        headers=response_headers,
    )


# 4xx AppError code의 형식. 5xx는 형식이 아니라 등록부(_PUBLIC_5XX_CODES)로 판단한다.
_CODE_RE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")

# 5xx 응답·로그에 쓸 수 있는 공개 코드 등록부. 등록되지 않은 값은 형식이 맞아도
# 내부 문자열일 수 있으므로 상태별 기본 코드로 바꾸고, 로그에도 원문을 남기지 않는다.
# 새 5xx 코드는 docs/api/contract.md 3절에 적고 register_error_codes()로 등록한다.
_PUBLIC_5XX_CODES: set[str] = {
    "INTERNAL_ERROR",
    "SERVICE_UNAVAILABLE",
    "DATABASE_UNAVAILABLE",
    "STORAGE_UNAVAILABLE",  # T11: Supabase Storage 장애·시간 초과
    "VERIFY_BUSY",  # T11: 이미지 검증 차례를 기다리다 시간 초과(Retry-After)
}


def register_error_codes(*codes: str) -> None:
    for code in codes:
        if not _CODE_RE.fullmatch(code):
            raise ValueError("오류 코드는 대문자 스네이크(최대 64자)여야 합니다")
        _PUBLIC_5XX_CODES.add(code)


def is_public_error_code(code: str) -> bool:
    return code in _PUBLIC_5XX_CODES


# Retry-After: 지연 초(정수) 또는 IMF-fixdate HTTP 날짜만. 받은 값을 그대로 쓰지 않고
# 검증한 값으로 다시 만든다.
_DELAY_SECONDS_RE = re.compile(r"[0-9]{1,10}")
_HTTP_DATE_RE = re.compile(
    r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun), [0-9]{2} "
    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) [0-9]{4} "
    r"[0-9]{2}:[0-9]{2}:[0-9]{2} GMT"
)


def safe_retry_after(value: str) -> str | None:
    if _DELAY_SECONDS_RE.fullmatch(value):
        return str(int(value))
    if _HTTP_DATE_RE.fullmatch(value):
        try:
            return format_datetime(parsedate_to_datetime(value), usegmt=True)
        except (TypeError, ValueError):
            return None
    return None


def _safe_headers(status_code: int, headers: Mapping[str, str] | None) -> dict[str, str] | None:
    if not headers:
        return None
    if status_code < 500:
        return dict(headers)
    # 5xx: 검증한 Retry-After만 전달한다. 나머지 헤더는 버린다.
    for key, value in headers.items():
        if key.lower() == "retry-after":
            retry_after = safe_retry_after(value)
            return {"Retry-After": retry_after} if retry_after else None
    return None


async def _handle_app_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    if exc.status_code >= 500:
        # 서버 쪽 실패. 메시지·details는 내부 사정(연결 정보 등)을 담을 수 있어 버린다.
        registered = is_public_error_code(exc.code)
        code = exc.code if registered else code_for_status(exc.status_code)
        logger.error(
            "app_error status=%s code=%s code_registered=%s request_id=%s",
            exc.status_code,
            code,
            registered,
            get_request_id(request),
        )
        return error_response(
            request,
            exc.status_code,
            code,
            message_for_status(exc.status_code),
            headers=_safe_headers(exc.status_code, exc.headers),
        )
    code = exc.code if _CODE_RE.fullmatch(exc.code) else code_for_status(exc.status_code)
    return error_response(
        request, exc.status_code, code, exc.message, exc.details, headers=exc.headers or None
    )


async def _handle_http_exception(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    # 4xx: detail이 문자열이면 의도한 사용자 메시지로 본다. 그 외(dict 등)는 숨긴다.
    # 5xx: 항상 기본 문구.
    detail: Any = exc.detail  # 타입 선언은 str이지만 FastAPI HTTPException은 dict 등도 받는다
    message = (
        detail
        if exc.status_code < 500
        and isinstance(detail, str)
        and detail
        and detail != _phrase(exc.status_code)
        else message_for_status(exc.status_code)
    )
    return error_response(
        request,
        exc.status_code,
        code_for_status(exc.status_code),
        message,
        headers=_safe_headers(exc.status_code, exc.headers),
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


def _error_location(exc: BaseException) -> str:
    # 예외 메시지 없이 코드 위치(파일:줄 함수)만. 마지막 3개 프레임.
    frames = traceback.extract_tb(exc.__traceback__)[-3:]
    return " <- ".join(f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in reversed(frames))


def log_unhandled(scope: Scope, exc: BaseException) -> None:
    """처리되지 않은 예외를 허용된 정보만으로 기록한다.

    예외 메시지·args·스택의 지역 값은 비밀(연결 문자열 등)을 담을 수 있으므로 남기지 않는다.
    남기는 것: 요청 ID, 예외 클래스, 메서드, 경로 템플릿(실제 경로·쿼리 아님), 코드 위치.
    """
    state: Mapping[str, object] = scope.get("state", {})
    route = scope.get("route")
    route_path = getattr(route, "path", None)
    error_type = type(exc)
    logger.error(
        "unhandled_error request_id=%s error_type=%s.%s method=%s route=%s at=%s",
        state.get("request_id", "-"),
        error_type.__module__,
        error_type.__qualname__,
        scope.get("method", "-"),
        route_path if isinstance(route_path, str) else "-",
        _error_location(exc),
    )


class UnhandledErrorMiddleware:
    """처리되지 않은 예외를 공통 500으로 바꾸고, 예외를 다시 던지지 않는다.

    Starlette의 `Exception` 핸들러(ServerErrorMiddleware)는 핸들러 실행 후 예외를 다시 던져
    Uvicorn이 예외 메시지가 담긴 스택을 기록하고, 가장 바깥이라 CORS 헤더도 붙지 않는다.
    그래서 CORS 안쪽에 이 미들웨어를 두고 여기서 끝낸다.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def send_tracking(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_tracking)
        except Exception as exc:
            log_unhandled(scope, exc)
            if response_started:
                # 이미 보낸 응답은 바꿀 수 없다. 연결을 끝내는 것은 서버에 맡긴다.
                return
            response = error_response(Request(scope), 500, "INTERNAL_ERROR", DEFAULT_MESSAGES[500])
            await response(scope, receive, send)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    # 미처리 예외는 UnhandledErrorMiddleware가 맡는다(main.create_app 미들웨어 순서 참고).


# OpenAPI에 공통으로 붙이는 오류 응답 선언. FastAPI 기본 422(HTTPValidationError)를 대체한다.
COMMON_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    422: {"model": ErrorResponse, "description": "입력값 검증 실패 (VALIDATION_ERROR)"},
    500: {"model": ErrorResponse, "description": "서버 내부 오류 (INTERNAL_ERROR)"},
}


# 경로별 선언에 자주 쓰는 설명(실제로 그 status가 나는 경로에만 붙인다. 대조 회귀
# tests/test_zz_declared_responses.py).
BAD_CURSOR = "잘못된 커서: 길이 초과·해석 실패·다른 목록의 커서 (BAD_REQUEST)"
NOT_FOUND = "대상 없음 (NOT_FOUND)"


def error_responses(descriptions: Mapping[int, str]) -> dict[int | str, dict[str, Any]]:
    """경로별 도메인 오류 선언(OpenAPI). 런타임 응답은 바꾸지 않는다(Q01-F S2-1)."""
    return {
        status: {"model": ErrorResponse, "description": text}
        for status, text in descriptions.items()
    }
