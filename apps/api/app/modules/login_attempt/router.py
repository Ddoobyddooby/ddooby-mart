"""웹 서버 전용 내부 경로 `/api/v1/internal/login-attempts` (T05-F, contract.md 5.21절).

공개 OpenAPI에 싣지 않는다. 인증은 관리자 토큰이 아니라 서버끼리 나눈 `X-Internal-Key`다
(로그인 전에 부르므로 토큰이 없다). 이메일·IP·해시를 로그에 남기지 않는다.
"""

import hmac
import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request

from app.core.config import Settings, get_settings
from app.core.errors import DEFAULT_MESSAGES, AppError
from app.core.request_id import get_request_id
from app.db.connection import DB
from app.modules.login_attempt import service
from app.modules.login_attempt.schemas import (
    LoginAttemptAllowed,
    LoginAttemptBlocked,
    LoginAttemptIn,
)

logger = logging.getLogger(__name__)

MIN_KEY_LENGTH = 32


def require_internal_key(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    x_internal_key: Annotated[str | None, Header()] = None,
) -> str:
    key = settings.internal_api_key.get_secret_value() if settings.internal_api_key else ""
    if len(key) < MIN_KEY_LENGTH:
        logger.error("internal_key_not_configured request_id=%s", get_request_id(request))
        raise AppError(503, "SERVICE_UNAVAILABLE", DEFAULT_MESSAGES[503])
    if not hmac.compare_digest((x_internal_key or "").encode(), key.encode()):
        logger.warning("internal_key_rejected request_id=%s", get_request_id(request))
        raise AppError(401, "UNAUTHORIZED", DEFAULT_MESSAGES[401])
    return key


InternalKey = Annotated[str, Depends(require_internal_key)]

internal_api = APIRouter(
    prefix="/internal", include_in_schema=False, dependencies=[Depends(require_internal_key)]
)


@internal_api.post("/login-attempts")
def start_login_attempt(
    request: Request, key: InternalKey, db: DB, body: LoginAttemptIn
) -> LoginAttemptAllowed | LoginAttemptBlocked:
    result = service.start(db, key, body)
    if isinstance(result, LoginAttemptBlocked):
        logger.warning(
            "login_attempt_blocked purpose=%s request_id=%s", body.purpose, get_request_id(request)
        )
    return result


@internal_api.post("/login-attempts/{attempt_id}/release", status_code=204)
def release_login_attempt(db: DB, attempt_id: uuid.UUID) -> None:
    service.release(db, attempt_id)
