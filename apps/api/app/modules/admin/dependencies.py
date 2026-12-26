"""관리자 인증 의존성. 순서: Bearer 토큰 검증(401) → 관리자 조회(403) → 2단계 인증(403) → 통과.

- 401 `UNAUTHORIZED`: 토큰 없음·형식 오류·서명/발급자/대상/만료 실패. `WWW-Authenticate: Bearer`
- 403 `FORBIDDEN`: 유효한 토큰이지만 `app.admin_users`에 없거나 `active = false`
- 403 `MFA_REQUIRED`: 활성 관리자지만 비밀번호만 통과한 세션(`aal`이 `aal2`가 아님, T05-F).
  예외 경로도 끄는 설정도 없다
- 503: 서명 키(JWKS)를 받을 수 없거나 인증 설정이 없음(`SERVICE_UNAVAILABLE`), DB 실패
  (`DATABASE_UNAVAILABLE`). 토큰 잘못이 아니므로 401로 바꾸지 않는다
실패 이유는 응답에 쓰지 않는다(docs/api/contract.md 5절).
"""

import logging
from typing import Annotated

from fastapi import Depends, Header, Request

from app.core.config import Settings, get_settings
from app.core.errors import DEFAULT_MESSAGES, AppError
from app.core.request_id import get_request_id
from app.core.security import (
    AuthUnavailableError,
    InvalidTokenError,
    Principal,
    bearer_token,
    get_jwks_cache,
    jwks_url,
    verify_access_token,
)
from app.modules.admin.repository import (
    AdminLookupUnavailableError,
    AdminUser,
    find_active_admin,
)

logger = logging.getLogger(__name__)

UNAUTHORIZED_HEADERS = {"WWW-Authenticate": "Bearer"}


def _unauthorized() -> AppError:
    return AppError(401, "UNAUTHORIZED", DEFAULT_MESSAGES[401], headers=UNAUTHORIZED_HEADERS)


def authenticate(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header(include_in_schema=False)] = None,
) -> Principal:
    try:
        token = bearer_token(authorization)
        if not (
            settings.supabase_url
            and settings.supabase_jwt_issuer
            and settings.supabase_jwt_audience
        ):
            raise AuthUnavailableError("not_configured")
        return verify_access_token(
            token,
            get_jwks_cache(jwks_url(settings.supabase_url)),
            issuer=settings.supabase_jwt_issuer,
            audience=settings.supabase_jwt_audience,
        )
    except InvalidTokenError as exc:
        logger.info("auth_rejected reason=%s request_id=%s", exc.reason, get_request_id(request))
        raise _unauthorized() from None
    except AuthUnavailableError as exc:
        logger.warning(
            "auth_unavailable reason=%s request_id=%s", exc.reason, get_request_id(request)
        )
        raise AppError(503, "SERVICE_UNAVAILABLE", DEFAULT_MESSAGES[503]) from None


def require_admin(
    request: Request,
    principal: Annotated[Principal, Depends(authenticate)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AdminUser:
    if settings.database_url is None:
        raise AppError(503, "DATABASE_UNAVAILABLE", DEFAULT_MESSAGES[503])
    try:
        admin = find_active_admin(settings.database_url.get_secret_value(), principal.user_id)
    except AdminLookupUnavailableError:
        raise AppError(503, "DATABASE_UNAVAILABLE", DEFAULT_MESSAGES[503]) from None
    if admin is None:
        logger.info("admin_forbidden request_id=%s", get_request_id(request))
        raise AppError(403, "FORBIDDEN", DEFAULT_MESSAGES[403])
    if not principal.mfa:
        logger.info("admin_mfa_required request_id=%s", get_request_id(request))
        raise AppError(403, "MFA_REQUIRED", "2단계 인증이 필요합니다.")
    return admin
