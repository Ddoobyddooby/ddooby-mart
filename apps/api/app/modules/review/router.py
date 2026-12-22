"""검수 API (T16, docs/api/contract.md 5.12절). 관리자 전용."""

import uuid

from fastapi import APIRouter

from app.core.errors import NOT_FOUND, error_responses
from app.db.connection import AutocommitDB
from app.modules.admin.actor import CurrentAdmin
from app.modules.extraction.schemas import ExtractedItem, Extraction
from app.modules.review import service
from app.modules.review.schemas import ApprovedItems, ItemsApprove, ItemUpdate, ItemVersion

public_router = APIRouter()
admin_router = APIRouter(prefix="/collections/{collection_id}", tags=["admin-review"])

ITEM_409 = (
    "수집이 PENDING_REVIEW가 아님 (not_reviewable), 품목이 그 사이 바뀜 (version_mismatch), "
    "지금 품목 상태에서 할 수 없음 (invalid_transition), 동시 요청 충돌 (retry)"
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
                "품목이 그 사이 바뀜 (version_mismatch), 동시 요청 충돌 (retry)"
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
    response_model=ApprovedItems,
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
) -> ApprovedItems:
    return ApprovedItems.model_validate(service.approve(db, admin, collection_id, body.items))


@admin_router.post(
    "/reject",
    response_model=Extraction,
    summary="수집 반려(PENDING_REVIEW → REJECTED, 되돌릴 수 없음, T16)",
    responses=error_responses(
        {
            404: NOT_FOUND,
            409: "수집이 PENDING_REVIEW가 아님 (not_reviewable), 동시 요청 충돌 (retry)",
        }
    ),
)
def admin_reject_collection(
    db: AutocommitDB, admin: CurrentAdmin, collection_id: uuid.UUID
) -> Extraction:
    return Extraction.model_validate(service.reject_collection(db, admin, collection_id))
