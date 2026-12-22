"""행사 API. 공개: GET /api/v1/promotions(T21). 관리자: /api/v1/admin/promotions(T08)."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.core.errors import BAD_CURSOR, NOT_FOUND, error_responses
from app.core.fields import CODE_PATTERN
from app.core.pagination import CursorPage, PageParams, page_params
from app.db.connection import DB, Row
from app.db.integrity import transient_errors
from app.modules.admin.actor import CurrentAdmin, admin_id
from app.modules.promotion import service
from app.modules.promotion.schemas import (
    Offer,
    OfferPage,
    PeriodConfirm,
    PeriodConfirmed,
    PromotionAdmin,
    PromotionCreate,
    PromotionUpdate,
)

public_router = APIRouter(tags=["promotions"])
admin_router = APIRouter(prefix="/promotions", tags=["admin-promotions"])


def _offer(r: Row) -> Offer:
    return Offer.model_validate(
        {
            **r,
            "price_id": r["id"],
            "sale_price": Decimal(r["sale_price"]),
            "promotion": r["promotion_id"]
            and {"id": r["promotion_id"], "title": r["promotion_title"]},
            "store": {"id": r["store_id"], "name": r["store_name"]},
            "product": {**r, "id": r["product_id"], "name": r["product_name"]},
        }
    )


@public_router.get(
    "/promotions",
    response_model=OfferPage,
    summary="지금 유효한 행사 가격(종료 임박순)",
    responses=error_responses({400: BAD_CURSOR, 404: "없거나 비활성인 지역 (NOT_FOUND)"}),
)
def list_promotions(
    db: DB,
    paging: Annotated[PageParams, Depends(page_params)],
    region: Annotated[str, Query(pattern=CODE_PATTERN, description="지역 코드")],
) -> OfferPage:
    now = datetime.now(UTC)
    rows, next_cursor = service.list_public(db, region, now, paging.cursor, paging.limit)
    return OfferPage(items=[_offer(r) for r in rows], next_cursor=next_cursor, as_of=now)


@admin_router.get(
    "",
    response_model=CursorPage[PromotionAdmin],
    summary="행사 목록(관리자)",
    responses=error_responses({400: BAD_CURSOR}),
)
def admin_list_promotions(
    db: DB,
    paging: Annotated[PageParams, Depends(page_params)],
    store_id: Annotated[uuid.UUID | None, Query(description="마트 id")] = None,
    active: Annotated[bool | None, Query(description="활성 여부")] = None,
    current: Annotated[bool, Query(description="true: 지금 유효한 행사만(기간 불명 제외)")] = False,
) -> CursorPage[PromotionAdmin]:
    rows, next_cursor = service.list_admin(
        db, store_id, active, current, paging.cursor, paging.limit
    )
    return CursorPage(
        items=[PromotionAdmin.model_validate(r) for r in rows], next_cursor=next_cursor
    )


@admin_router.get(
    "/{promotion_id}",
    response_model=PromotionAdmin,
    summary="행사 상세",
    responses=error_responses({404: NOT_FOUND}),
)
def admin_get_promotion(db: DB, promotion_id: uuid.UUID) -> PromotionAdmin:
    return PromotionAdmin.model_validate(service.get(db, promotion_id))


@admin_router.post(
    "",
    response_model=PromotionAdmin,
    status_code=status.HTTP_201_CREATED,
    summary="행사 등록",
    responses=error_responses({409: "일시 충돌(retry) (CONFLICT)"}),
)
def admin_create_promotion(db: DB, body: PromotionCreate) -> PromotionAdmin:
    with transient_errors():
        return PromotionAdmin.model_validate(service.create(db, body))


@admin_router.patch(
    "/{promotion_id}",
    response_model=PromotionAdmin,
    summary="행사 수정",
    responses=error_responses({404: NOT_FOUND, 409: "일시 충돌(retry) (CONFLICT)"}),
)
def admin_update_promotion(
    db: DB, promotion_id: uuid.UUID, body: PromotionUpdate
) -> PromotionAdmin:
    with transient_errors():
        return PromotionAdmin.model_validate(service.update(db, promotion_id, body))


@admin_router.post(
    "/{promotion_id}/confirm-period",
    response_model=PeriodConfirmed,
    status_code=status.HTTP_201_CREATED,
    summary="기간 확정(새 행사로 대체)",
    responses={
        200: {"model": PeriodConfirmed, "description": "같은 멱등 키의 같은 요청(기존 결과)"},
        **error_responses(
            {
                404: "행사 없음 (NOT_FOUND)",
                409: "이미 확정한 행사(already_confirmed)·연결 가격의 철회·정정 경합"
                "(revoked·superseded)·멱등 키 내용 불일치(idempotency_mismatch)·일시 충돌(retry)"
                " (CONFLICT)",
            }
        ),
    },
)
def admin_confirm_period(
    db: DB,
    admin: CurrentAdmin,
    promotion_id: uuid.UUID,
    body: PeriodConfirm,
    response: Response,
) -> PeriodConfirmed:
    with transient_errors():
        row, count, created = service.confirm_period(db, promotion_id, body, admin_id(db, admin))
    if not created:
        response.status_code = status.HTTP_200_OK
    return PeriodConfirmed(promotion=PromotionAdmin.model_validate(row), corrected_count=count)
