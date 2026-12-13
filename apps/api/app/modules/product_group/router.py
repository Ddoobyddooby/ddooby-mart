"""상품군 API.

공개: GET /api/v1/product-groups(실효 활성 전체). 관리자: /api/v1/admin/product-groups.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.errors import BAD_CURSOR, NOT_FOUND, error_responses
from app.core.fields import CODE_PATTERN
from app.core.pagination import CursorPage, PageParams, page_params
from app.db.connection import DB
from app.modules.product_group import service
from app.modules.product_group.schemas import (
    ProductGroupAdmin,
    ProductGroupCreate,
    ProductGroupPublic,
    ProductGroupUpdate,
)

public_router = APIRouter(tags=["product-groups"])
admin_router = APIRouter(prefix="/product-groups", tags=["admin-product-groups"])


@public_router.get(
    "/product-groups", response_model=CursorPage[ProductGroupPublic], summary="상품군 목록"
)
def list_product_groups(
    db: DB,
    category: Annotated[
        str | None, Query(pattern=CODE_PATTERN, description="카테고리 코드")
    ] = None,
) -> CursorPage[ProductGroupPublic]:
    rows = service.list_public(db, category)
    return CursorPage(items=[ProductGroupPublic.model_validate(r) for r in rows], next_cursor=None)


@admin_router.get(
    "",
    response_model=CursorPage[ProductGroupAdmin],
    summary="상품군 목록(관리자)",
    responses=error_responses({400: BAD_CURSOR}),
)
def admin_list_product_groups(
    db: DB,
    paging: Annotated[PageParams, Depends(page_params)],
    category_id: Annotated[uuid.UUID | None, Query(description="카테고리 id 필터")] = None,
    active: Annotated[bool | None, Query(description="활성 여부 필터")] = None,
) -> CursorPage[ProductGroupAdmin]:
    rows, next_cursor = service.list_admin(db, category_id, active, paging.cursor, paging.limit)
    return CursorPage(
        items=[ProductGroupAdmin.model_validate(r) for r in rows], next_cursor=next_cursor
    )


@admin_router.post(
    "",
    response_model=ProductGroupAdmin,
    status_code=status.HTTP_201_CREATED,
    summary="상품군 추가",
    responses=error_responses({409: "같은 카테고리에 같은 이름의 상품군 (CONFLICT)"}),
)
def admin_create_product_group(db: DB, body: ProductGroupCreate) -> ProductGroupAdmin:
    return ProductGroupAdmin.model_validate(service.create(db, body))


@admin_router.patch(
    "/{group_id}",
    response_model=ProductGroupAdmin,
    summary="상품군 수정·비활성화",
    responses=error_responses(
        {404: NOT_FOUND, 409: "같은 카테고리에 같은 이름의 상품군 (CONFLICT)"}
    ),
)
def admin_update_product_group(
    db: DB, group_id: uuid.UUID, body: ProductGroupUpdate
) -> ProductGroupAdmin:
    return ProductGroupAdmin.model_validate(service.update(db, group_id, body))
