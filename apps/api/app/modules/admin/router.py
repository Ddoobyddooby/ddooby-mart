"""관리자 API (`/api/v1/admin/*`). 모든 응답은 `Cache-Control: no-store`(main.NoStoreMiddleware)."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.errors import ErrorResponse
from app.modules.admin.dependencies import require_admin
from app.modules.admin.repository import AdminUser

ADMIN_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse, "description": "인증 실패 (UNAUTHORIZED)"},
    403: {"model": ErrorResponse, "description": "관리자 아님·비활성 (FORBIDDEN)"},
    503: {
        "model": ErrorResponse,
        "description": "인증 키·DB를 사용할 수 없음 (SERVICE_UNAVAILABLE, DATABASE_UNAVAILABLE)",
    },
}

router = APIRouter(prefix="/admin", tags=["admin"], responses=ADMIN_ERROR_RESPONSES)


class AdminMe(BaseModel):
    user_id: uuid.UUID
    display_name: str | None = Field(description="표시 이름. 없으면 null")


@router.get("/me", response_model=AdminMe, summary="현재 관리자")
def get_me(admin: Annotated[AdminUser, Depends(require_admin)]) -> AdminMe:
    return AdminMe(user_id=admin.user_id, display_name=admin.display_name)
