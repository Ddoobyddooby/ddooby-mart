"""지역 API. 공개: GET /api/v1/regions(활성 전체). 관리자: /api/v1/admin/regions."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.errors import BAD_CURSOR, NOT_FOUND, error_responses
from app.core.pagination import CursorPage, PageParams, page_params
from app.db.connection import DB
from app.modules.region import service
from app.modules.region.schemas import RegionAdmin, RegionCreate, RegionPublic, RegionUpdate

public_router = APIRouter(tags=["regions"])
admin_router = APIRouter(prefix="/regions", tags=["admin-regions"])


@public_router.get("/regions", response_model=CursorPage[RegionPublic], summary="지역 목록")
def list_regions(db: DB) -> CursorPage[RegionPublic]:
    rows = service.list_public(db)
    return CursorPage(items=[RegionPublic.model_validate(r) for r in rows], next_cursor=None)


@admin_router.get(
    "",
    response_model=CursorPage[RegionAdmin],
    summary="지역 목록(관리자)",
    responses=error_responses({400: BAD_CURSOR}),
)
def admin_list_regions(
    db: DB,
    paging: Annotated[PageParams, Depends(page_params)],
    active: Annotated[bool | None, Query(description="활성 여부 필터")] = None,
) -> CursorPage[RegionAdmin]:
    rows, next_cursor = service.list_admin(db, active, paging.cursor, paging.limit)
    return CursorPage(items=[RegionAdmin.model_validate(r) for r in rows], next_cursor=next_cursor)


@admin_router.post(
    "",
    response_model=RegionAdmin,
    status_code=status.HTTP_201_CREATED,
    summary="지역 추가",
    responses=error_responses({409: "이미 사용 중인 지역 코드 (CONFLICT)"}),
)
def admin_create_region(db: DB, body: RegionCreate) -> RegionAdmin:
    return RegionAdmin.model_validate(service.create(db, body))


@admin_router.patch(
    "/{region_id}",
    response_model=RegionAdmin,
    summary="지역 수정·비활성화",
    responses=error_responses({404: NOT_FOUND}),
)
def admin_update_region(db: DB, region_id: uuid.UUID, body: RegionUpdate) -> RegionAdmin:
    return RegionAdmin.model_validate(service.update(db, region_id, body))
