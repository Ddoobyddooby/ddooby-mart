"""마트별 상품 API (T07).

관리자 전용: /api/v1/admin/store-products. 공개 경로 없음(가격 조회는 T09).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.errors import BAD_CURSOR, NOT_FOUND, error_responses
from app.core.pagination import CursorPage, PageParams, page_params
from app.db.connection import DB
from app.modules.store_product import service
from app.modules.store_product.schemas import (
    StoreProductAdmin,
    StoreProductCreate,
    StoreProductUpdate,
)

public_router = APIRouter()
admin_router = APIRouter(prefix="/store-products", tags=["admin-store-products"])


@admin_router.get(
    "",
    response_model=CursorPage[StoreProductAdmin],
    summary="마트별 상품 목록(관리자)",
    responses=error_responses({400: BAD_CURSOR}),
)
def admin_list_store_products(
    db: DB,
    paging: Annotated[PageParams, Depends(page_params)],
    store_id: Annotated[
        uuid.UUID | None, Query(description="마트 id(store_id·product_id 중 하나 필수)")
    ] = None,
    product_id: Annotated[uuid.UUID | None, Query(description="상품 id")] = None,
    active: Annotated[bool | None, Query(description="활성 여부 필터")] = None,
) -> CursorPage[StoreProductAdmin]:
    rows, next_cursor = service.list_admin(
        db, store_id, product_id, active, paging.cursor, paging.limit
    )
    return CursorPage(
        items=[StoreProductAdmin.model_validate(r) for r in rows], next_cursor=next_cursor
    )


@admin_router.post(
    "",
    response_model=StoreProductAdmin,
    status_code=status.HTTP_201_CREATED,
    summary="마트별 상품 연결",
    responses=error_responses({409: "이미 연결된 마트·상품 (CONFLICT)"}),
)
def admin_create_store_product(db: DB, body: StoreProductCreate) -> StoreProductAdmin:
    return StoreProductAdmin.model_validate(service.create(db, body))


@admin_router.patch(
    "/{store_product_id}",
    response_model=StoreProductAdmin,
    summary="마트별 상품 수정·비활성화",
    responses=error_responses({404: NOT_FOUND}),
)
def admin_update_store_product(
    db: DB, store_product_id: uuid.UUID, body: StoreProductUpdate
) -> StoreProductAdmin:
    return StoreProductAdmin.model_validate(service.update(db, store_product_id, body))
