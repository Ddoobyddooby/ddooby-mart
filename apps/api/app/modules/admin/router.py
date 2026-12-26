"""관리자 API (`/api/v1/admin/*`). 모든 응답은 `Cache-Control: no-store`(main.NoStoreMiddleware).

인증은 **라우터 묶음 단위**로 강제한다(리뷰 S2-1).
`admin_api`에 `dependencies=[Depends(require_admin)]`가 걸려 있으므로,
관리자 엔드포인트는 반드시 `admin_api`에 붙인다(`admin_api.include_router(...)`).
엔드포인트가 관리자 정보를 쓰려면 지금처럼 인자로 `Depends(require_admin)`를 받아도 된다.
FastAPI가 같은 요청 안에서 의존성 결과를 재사용하므로 DB 조회는 한 번이다.
회귀 테스트(tests/test_admin_me.py)가 `/api/v1/admin` 아래 모든 경로를 토큰 없이 불러
401을 확인한다.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.errors import ErrorResponse
from app.modules.admin.dependencies import require_admin
from app.modules.admin.repository import AdminUser

ADMIN_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse, "description": "인증 실패 (UNAUTHORIZED)"},
    403: {
        "model": ErrorResponse,
        "description": "관리자 아님·비활성 (FORBIDDEN), 2단계 인증 전 세션 (MFA_REQUIRED)",
    },
    503: {
        "model": ErrorResponse,
        "description": "인증 키·DB를 사용할 수 없음 (SERVICE_UNAVAILABLE, DATABASE_UNAVAILABLE)",
    },
}

# 관리자 라우터 묶음. 여기 붙은 모든 경로는 require_admin을 통과해야 실행된다.
admin_api = APIRouter(
    prefix="/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
    responses=ADMIN_ERROR_RESPONSES,
)


class AdminMe(BaseModel):
    user_id: uuid.UUID
    display_name: str | None = Field(description="표시 이름. 없으면 null")


me_router = APIRouter()


@me_router.get("/me", response_model=AdminMe, summary="현재 관리자")
def get_me(admin: Annotated[AdminUser, Depends(require_admin)]) -> AdminMe:
    return AdminMe(user_id=admin.user_id, display_name=admin.display_name)


admin_api.include_router(me_router)
