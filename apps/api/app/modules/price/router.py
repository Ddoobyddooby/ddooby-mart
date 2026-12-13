"""가격 입력·정정·철회·조회 API (T08). 관리자 전용: /api/v1/admin/prices.

공개 가격 API는 T08 범위 밖(비교 T09·T23, 이력 T27). 첫 요청은 201, 같은 멱등 키의 같은 요청은 200.
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response, status

from app.core.errors import BAD_CURSOR, NOT_FOUND, error_responses
from app.core.pagination import CursorPage, PageParams, page_params
from app.db.connection import DB
from app.db.integrity import transient_errors
from app.modules.admin.actor import CurrentAdmin, admin_id
from app.modules.price import service
from app.modules.price.schemas import (
    PriceAdmin,
    PriceCorrect,
    PriceCreate,
    PriceDetail,
    PriceRevoke,
    PriceType,
)

public_router = APIRouter()
admin_router = APIRouter(prefix="/prices", tags=["admin-prices"])


@admin_router.get(
    "",
    response_model=CursorPage[PriceAdmin],
    summary="가격 목록(관리자)",
    responses=error_responses({400: BAD_CURSOR}),
)
def admin_list_prices(
    db: DB,
    paging: Annotated[PageParams, Depends(page_params)],
    store_product_id: Annotated[uuid.UUID | None, Query(description="마트별 상품 id")] = None,
    store_id: Annotated[uuid.UUID | None, Query(description="마트 id")] = None,
    product_id: Annotated[uuid.UUID | None, Query(description="상품 id")] = None,
    promotion_id: Annotated[uuid.UUID | None, Query(description="행사 id")] = None,
    state: Annotated[
        Literal["current", "all"], Query(description="current(기본): 철회·정정 안 된 기록만")
    ] = "current",
    price_type: Annotated[PriceType | None, Query(description="가격 유형")] = None,
) -> CursorPage[PriceAdmin]:
    filters = {
        "store_product_id": store_product_id,
        "store_id": store_id,
        "product_id": product_id,
        "promotion_id": promotion_id,
        "price_type": price_type,
    }
    rows, next_cursor = service.list_admin(db, filters, state, paging.cursor, paging.limit)
    return CursorPage(items=[PriceAdmin.model_validate(r) for r in rows], next_cursor=next_cursor)


@admin_router.get(
    "/{price_id}",
    response_model=PriceDetail,
    summary="가격 상세·정정 체인",
    responses=error_responses({404: NOT_FOUND}),
)
def admin_get_price(db: DB, price_id: uuid.UUID) -> PriceDetail:
    row, chain = service.get_detail(db, price_id)
    return PriceDetail.model_validate(
        {**row, "chain": [PriceAdmin.model_validate(r) for r in chain]}
    )


@admin_router.post(
    "",
    response_model=PriceAdmin,
    status_code=status.HTTP_201_CREATED,
    summary="가격 입력",
    responses={
        200: {"model": PriceAdmin, "description": "같은 멱등 키의 같은 요청(기존 기록)"},
        **error_responses(
            {
                409: "같은 날 같은 내용(duplicate_price)·멱등 키 내용 불일치"
                "(idempotency_mismatch)·일시 충돌(retry) (CONFLICT)",
            }
        ),
    },
)
def admin_create_price(
    db: DB, admin: CurrentAdmin, body: PriceCreate, response: Response
) -> PriceAdmin:
    with transient_errors():
        row, created = service.create(db, body, admin_id(db, admin), service.server_now())
    if not created:
        response.status_code = status.HTTP_200_OK
    return PriceAdmin.model_validate(row)


@admin_router.post(
    "/{price_id}/correct",
    response_model=PriceAdmin,
    status_code=status.HTTP_201_CREATED,
    summary="가격 정정(새 기록)",
    responses={
        200: {"model": PriceAdmin, "description": "같은 멱등 키의 같은 요청(기존 정정 기록)"},
        **error_responses(
            {
                404: "정정할 가격 기록 없음 (NOT_FOUND)",
                409: "철회·정정된 기록(revoked·superseded)·무변경(no_change)·같은 날 같은 내용"
                "(duplicate_price)·멱등 키 내용 불일치(idempotency_mismatch)·일시 충돌(retry)"
                " (CONFLICT)",
            }
        ),
    },
)
def admin_correct_price(
    db: DB, admin: CurrentAdmin, price_id: uuid.UUID, body: PriceCorrect, response: Response
) -> PriceAdmin:
    with transient_errors():
        row, created = service.correct(
            db, price_id, body, admin_id(db, admin), service.server_now()
        )
    if not created:
        response.status_code = status.HTTP_200_OK
    return PriceAdmin.model_validate(row)


@admin_router.post(
    "/{price_id}/revoke",
    response_model=PriceAdmin,
    summary="가격 철회",
    responses=error_responses(
        {
            404: NOT_FOUND,
            409: "이미 철회(already_revoked)·정정된 기록(superseded)·일시 충돌(retry) (CONFLICT)",
        }
    ),
)
def admin_revoke_price(
    db: DB, admin: CurrentAdmin, price_id: uuid.UUID, body: PriceRevoke
) -> PriceAdmin:
    with transient_errors():
        row = service.revoke(db, price_id, body.reason, admin_id(db, admin))
    return PriceAdmin.model_validate(row)
