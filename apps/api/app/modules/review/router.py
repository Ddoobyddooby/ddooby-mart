"""검수·공개 API (T16·T17, docs/api/contract.md 5.12·5.13절), 검수 이력 조회(T19, 5.15).

관리자 전용.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.errors import BAD_CURSOR, NOT_FOUND, error_responses
from app.core.pagination import CursorPage, PageParams, page_params
from app.db.connection import AutocommitDB
from app.modules.admin.actor import CurrentAdmin
from app.modules.extraction.schemas import ExtractedItem, Extraction
from app.modules.price.service import server_now
from app.modules.review import service
from app.modules.review.schemas import (
    CollectionComplete,
    ItemsApprove,
    ItemsPublish,
    ItemUpdate,
    ItemVersion,
    ReviewedItems,
    ReviewLog,
)

public_router = APIRouter()
admin_router = APIRouter(prefix="/collections/{collection_id}", tags=["admin-review"])

ITEM_409 = (
    "수집이 PENDING_REVIEW가 아님 (not_reviewable), 품목이 그 사이 바뀜 (version_mismatch), "
    "지금 품목 상태에서 할 수 없음 (invalid_transition), 이미 공개한 품목 (published), "
    "동시 요청 충돌 (retry)"
)
ITEM_ERRORS = error_responses({404: NOT_FOUND, 409: ITEM_409})


@admin_router.patch(
    "/items/{item_id}",
    response_model=ExtractedItem,
    summary="품목 값 수정·상품 확정/해제(T16)",
    responses=ITEM_ERRORS,
)
def admin_update_item(
    db: AutocommitDB,
    admin: CurrentAdmin,
    collection_id: uuid.UUID,
    item_id: uuid.UUID,
    body: ItemUpdate,
) -> ExtractedItem:
    return ExtractedItem.model_validate(service.edit(db, admin, collection_id, item_id, body))


@admin_router.post(
    "/items/{item_id}/hold",
    response_model=ExtractedItem,
    summary="품목 보류(T16)",
    responses=ITEM_ERRORS,
)
def admin_hold_item(
    db: AutocommitDB,
    admin: CurrentAdmin,
    collection_id: uuid.UUID,
    item_id: uuid.UUID,
    body: ItemVersion,
) -> ExtractedItem:
    return ExtractedItem.model_validate(
        service.transition(db, admin, collection_id, item_id, body.version, "hold")
    )


@admin_router.post(
    "/items/{item_id}/reject",
    response_model=ExtractedItem,
    summary="품목 반려(T16)",
    responses=ITEM_ERRORS,
)
def admin_reject_item(
    db: AutocommitDB,
    admin: CurrentAdmin,
    collection_id: uuid.UUID,
    item_id: uuid.UUID,
    body: ItemVersion,
) -> ExtractedItem:
    return ExtractedItem.model_validate(
        service.transition(db, admin, collection_id, item_id, body.version, "reject")
    )


@admin_router.post(
    "/items/{item_id}/reopen",
    response_model=ExtractedItem,
    summary="품목 되돌리기: 보류·반려·승인 → 검수 대기(T16)",
    responses=error_responses(
        {
            404: NOT_FOUND,
            409: (
                "수집이 PENDING_REVIEW가 아님 (not_reviewable), "
                "품목이 그 사이 바뀜 (version_mismatch), 이미 공개한 품목 (published), "
                "동시 요청 충돌 (retry)"
            ),
        }
    ),
)
def admin_reopen_item(
    db: AutocommitDB,
    admin: CurrentAdmin,
    collection_id: uuid.UUID,
    item_id: uuid.UUID,
    body: ItemVersion,
) -> ExtractedItem:
    return ExtractedItem.model_validate(
        service.transition(db, admin, collection_id, item_id, body.version, "reopen")
    )


@admin_router.post(
    "/items/approve",
    response_model=ReviewedItems,
    summary="품목 상품 확정·승인(부분·일괄, 전부 아니면 전무. 공개가 아니다, T16)",
    responses=error_responses(
        {
            404: NOT_FOUND,
            409: (
                "수집이 PENDING_REVIEW가 아님 (not_reviewable), 동시 요청 충돌 (retry), "
                "또는 승인할 수 없는 품목이 있음 — details에 품목마다 item_id와 이유 "
                "(item_not_found·version_mismatch·invalid_transition·승인을 막는 오류 type)"
            ),
        }
    ),
)
def admin_approve_items(
    db: AutocommitDB, admin: CurrentAdmin, collection_id: uuid.UUID, body: ItemsApprove
) -> ReviewedItems:
    return ReviewedItems.model_validate(service.approve(db, admin, collection_id, body.items))


@admin_router.post(
    "/reject",
    response_model=Extraction,
    summary="수집 반려(PENDING_REVIEW → REJECTED, 되돌릴 수 없음, T16)",
    responses=error_responses(
        {
            404: NOT_FOUND,
            409: (
                "수집이 PENDING_REVIEW가 아님 (not_reviewable), "
                "공개한 품목이 있음 (published, details에 item_id), 동시 요청 충돌 (retry)"
            ),
        }
    ),
)
def admin_reject_collection(
    db: AutocommitDB, admin: CurrentAdmin, collection_id: uuid.UUID
) -> Extraction:
    return Extraction.model_validate(service.reject_collection(db, admin, collection_id))


@admin_router.post(
    "/items/publish",
    response_model=ReviewedItems,
    summary="승인 품목 공개(가격 기록 생성, 부분·일괄, 전부 아니면 전무, T17)",
    responses=error_responses(
        {
            404: NOT_FOUND,
            409: (
                "수집이 PENDING_REVIEW가 아님 (not_reviewable), 같은 멱등 키의 다른 본문 "
                "(idempotency_mismatch), 동시 요청 충돌 (retry), 또는 공개할 수 없는 품목이 있음 — "
                "details에 품목마다 item_id와 이유 (item_not_found·published·version_mismatch·"
                "invalid_transition·spec_mismatch·inactive·incompatible_unit·ea_pack·"
                "duplicate_price 등)"
            ),
        }
    ),
)
def admin_publish_items(
    db: AutocommitDB, admin: CurrentAdmin, collection_id: uuid.UUID, body: ItemsPublish
) -> ReviewedItems:
    return ReviewedItems.model_validate(
        service.publish(db, admin, collection_id, body, server_now())
    )


@admin_router.post(
    "/complete",
    response_model=Extraction,
    summary="검수 완료(PENDING_REVIEW → COMPLETED, 남은 품목 반려 포함, 되돌릴 수 없음, T17)",
    responses=error_responses(
        {
            404: NOT_FOUND,
            409: (
                "수집이 PENDING_REVIEW가 아님 (not_reviewable), 동시 요청 충돌 (retry), 또는 "
                "완료할 수 없음 — details에 품목마다 item_id와 이유 (open_item·unpublished_item·"
                "item_not_found·version_mismatch·invalid_transition)"
            ),
        }
    ),
)
def admin_complete_collection(
    db: AutocommitDB, admin: CurrentAdmin, collection_id: uuid.UUID, body: CollectionComplete
) -> Extraction:
    return Extraction.model_validate(service.complete(db, admin, collection_id, body.reject_items))


@admin_router.get(
    "/review-logs",
    response_model=CursorPage[ReviewLog],
    summary="수집의 검수 이력(seq 최신순, T19)",
    responses=error_responses({400: BAD_CURSOR, 404: NOT_FOUND}),
)
def admin_list_review_logs(
    db: AutocommitDB,
    paging: Annotated[PageParams, Depends(page_params)],
    collection_id: uuid.UUID,
) -> CursorPage[ReviewLog]:
    rows, next_cursor = service.list_logs(db, collection_id, paging.cursor, paging.limit)
    return CursorPage(items=[ReviewLog.model_validate(r) for r in rows], next_cursor=next_cursor)
