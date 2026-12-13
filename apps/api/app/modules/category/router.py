"""카테고리 API. 공개: GET /api/v1/categories(활성 전체). 관리자: /api/v1/admin/categories."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.errors import BAD_CURSOR, NOT_FOUND, error_responses
from app.core.pagination import CursorPage, PageParams, page_params
from app.db.connection import DB
from app.modules.category import service
from app.modules.category.schemas import (
    CategoryAdmin,
    CategoryCreate,
    CategoryPublic,
    CategoryUpdate,
)

public_router = APIRouter(tags=["categories"])
admin_router = APIRouter(prefix="/categories", tags=["admin-categories"])


@public_router.get(
    "/categories", response_model=CursorPage[CategoryPublic], summary="카테고리 목록"
)
def list_categories(db: DB) -> CursorPage[CategoryPublic]:
    rows = service.list_public(db)
    return CursorPage(items=[CategoryPublic.model_validate(r) for r in rows], next_cursor=None)


@admin_router.get(
    "",
    response_model=CursorPage[CategoryAdmin],
    summary="카테고리 목록(관리자)",
    responses=error_responses({400: BAD_CURSOR}),
)
def admin_list_categories(
    db: DB,
    paging: Annotated[PageParams, Depends(page_params)],
    active: Annotated[bool | None, Query(description="활성 여부 필터")] = None,
) -> CursorPage[CategoryAdmin]:
    rows, next_cursor = service.list_admin(db, active, paging.cursor, paging.limit)
    return CursorPage(
        items=[CategoryAdmin.model_validate(r) for r in rows], next_cursor=next_cursor
    )


@admin_router.post(
    "",
    response_model=CategoryAdmin,
    status_code=status.HTTP_201_CREATED,
    summary="카테고리 추가",
    responses=error_responses({409: "이미 사용 중인 카테고리 코드 (CONFLICT)"}),
)
def admin_create_category(db: DB, body: CategoryCreate) -> CategoryAdmin:
    return CategoryAdmin.model_validate(service.create(db, body))


@admin_router.patch(
    "/{category_id}",
    response_model=CategoryAdmin,
    summary="카테고리 수정·비활성화",
    responses=error_responses({404: NOT_FOUND}),
)
def admin_update_category(db: DB, category_id: uuid.UUID, body: CategoryUpdate) -> CategoryAdmin:
    return CategoryAdmin.model_validate(service.update(db, category_id, body))
