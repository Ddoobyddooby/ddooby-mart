"""가격 출처 API (T08). 관리자 전용: /api/v1/admin/price-sources. 수정·삭제 없음."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.errors import BAD_CURSOR, NOT_FOUND, error_responses
from app.core.pagination import CursorPage, PageParams, page_params
from app.db.connection import DB
from app.modules.admin.actor import CurrentAdmin, admin_id
from app.modules.price_source import service
from app.modules.price_source.schemas import PriceSourceAdmin, PriceSourceCreate, SourceType
from app.modules.region.service import not_found

public_router = APIRouter()
admin_router = APIRouter(prefix="/price-sources", tags=["admin-price-sources"])


@admin_router.get(
    "",
    response_model=CursorPage[PriceSourceAdmin],
    summary="출처 목록(관리자)",
    responses=error_responses({400: BAD_CURSOR}),
)
def admin_list_price_sources(
    db: DB,
    paging: Annotated[PageParams, Depends(page_params)],
    store_id: Annotated[uuid.UUID | None, Query(description="마트 id")] = None,
    source_type: Annotated[SourceType | None, Query(description="출처 유형")] = None,
    include_shared: Annotated[
        bool,
        Query(description="true: 공유 출처(마트 없음)도 함께. store_id 없이 true면 공유 출처만"),
    ] = False,
) -> CursorPage[PriceSourceAdmin]:
    rows, next_cursor = service.list_admin(
        db, store_id, include_shared, source_type, paging.cursor, paging.limit
    )
    return CursorPage(
        items=[PriceSourceAdmin.model_validate(r) for r in rows], next_cursor=next_cursor
    )


@admin_router.get(
    "/{source_id}",
    response_model=PriceSourceAdmin,
    summary="출처 상세(관리자)",
    responses=error_responses({404: NOT_FOUND}),
)
def admin_get_price_source(db: DB, source_id: uuid.UUID) -> PriceSourceAdmin:
    row = service.get(db, source_id)
    if row is None:
        raise not_found()
    return PriceSourceAdmin.model_validate(row)


@admin_router.post(
    "",
    response_model=PriceSourceAdmin,
    status_code=status.HTTP_201_CREATED,
    summary="출처 등록",
)
def admin_create_price_source(
    db: DB, admin: CurrentAdmin, body: PriceSourceCreate
) -> PriceSourceAdmin:
    return PriceSourceAdmin.model_validate(service.create(db, body, admin_id(db, admin)))
