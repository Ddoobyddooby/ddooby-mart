"""마트 API.

공개: GET /api/v1/stores, /stores/{id}(활성 마트 + 활성 지역만), /stores/{id}/prices(T26).
관리자: /admin/stores.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.errors import BAD_CURSOR, NOT_FOUND, error_responses
from app.core.fields import CODE_PATTERN
from app.core.pagination import CursorPage, PageParams, page_params
from app.db.connection import DB
from app.modules.store import service
from app.modules.store.schemas import (
    StoreAdmin,
    StoreCreate,
    StorePricePage,
    StorePublic,
    StoreRegularPrice,
    StoreUpdate,
)

public_router = APIRouter(tags=["stores"])
admin_router = APIRouter(prefix="/stores", tags=["admin-stores"])


@public_router.get("/stores", response_model=CursorPage[StorePublic], summary="마트 목록")
def list_stores(
    db: DB,
    paging: Annotated[PageParams, Depends(page_params)],
    region: Annotated[str | None, Query(pattern=CODE_PATTERN, description="지역 코드")] = None,
) -> CursorPage[StorePublic]:
    rows, next_cursor = service.list_public(db, region, paging.cursor, paging.limit)
    return CursorPage(items=[StorePublic.model_validate(r) for r in rows], next_cursor=next_cursor)


@public_router.get("/stores/{store_id}", response_model=StorePublic, summary="마트 상세")
def get_store(db: DB, store_id: uuid.UUID) -> StorePublic:
    return StorePublic.model_validate(service.get_public(db, store_id))


@public_router.get(
    "/stores/{store_id}/prices",
    response_model=StorePricePage,
    summary="한 마트의 현재 일반가(상품마다 대표 1건, 카테고리·상품 이름순)",
    responses=error_responses(
        {
            400: "잘못된 커서: 길이 초과·해석 실패·다른 목록이나 다른 마트의 커서 (BAD_REQUEST)",
            404: "없거나 비활성인 마트, 비활성 지역의 마트 (NOT_FOUND)",
        }
    ),
)
def store_prices(
    db: DB, store_id: uuid.UUID, paging: Annotated[PageParams, Depends(page_params)]
) -> StorePricePage:
    now = datetime.now(UTC)
    rows, next_cursor = service.regular_prices(db, store_id, now, paging.cursor, paging.limit)
    return StorePricePage(
        as_of=now,
        items=[StoreRegularPrice.model_validate(r) for r in rows],
        next_cursor=next_cursor,
    )


@admin_router.get(
    "",
    response_model=CursorPage[StoreAdmin],
    summary="마트 목록(관리자)",
    responses=error_responses({400: BAD_CURSOR}),
)
def admin_list_stores(
    db: DB,
    paging: Annotated[PageParams, Depends(page_params)],
    active: Annotated[bool | None, Query(description="활성 여부 필터")] = None,
    region_id: Annotated[uuid.UUID | None, Query(description="지역 id 필터")] = None,
) -> CursorPage[StoreAdmin]:
    rows, next_cursor = service.list_admin(db, active, region_id, paging.cursor, paging.limit)
    return CursorPage(items=[StoreAdmin.model_validate(r) for r in rows], next_cursor=next_cursor)


@admin_router.post(
    "",
    response_model=StoreAdmin,
    status_code=status.HTTP_201_CREATED,
    summary="마트 추가",
    responses=error_responses({409: "같은 지역에 같은 이름의 마트 (CONFLICT)"}),
)
def admin_create_store(db: DB, body: StoreCreate) -> StoreAdmin:
    return StoreAdmin.model_validate(service.create(db, body))


@admin_router.patch(
    "/{store_id}",
    response_model=StoreAdmin,
    summary="마트 수정·비활성화",
    responses=error_responses({404: NOT_FOUND, 409: "같은 지역에 같은 이름의 마트 (CONFLICT)"}),
)
def admin_update_store(db: DB, store_id: uuid.UUID, body: StoreUpdate) -> StoreAdmin:
    return StoreAdmin.model_validate(service.update(db, store_id, body))
