"""매칭 추천 API (T15, docs/api/contract.md 5.10절). 관리자 전용, 읽기만 한다."""

import uuid

from fastapi import APIRouter

from app.core.errors import NOT_FOUND, error_responses
from app.db.connection import AutocommitDB
from app.modules.matching import service
from app.modules.matching.schemas import Matches

public_router = APIRouter()
admin_router = APIRouter(prefix="/collections", tags=["admin-matching"])


@admin_router.get(
    "/{collection_id}/matches",
    response_model=Matches,
    summary="추출 후보 ↔ 기존 상품 매칭 추천(규칙 기반, 저장 없음, T15)",
    responses=error_responses(
        {404: NOT_FOUND, 409: "검수 대기(PENDING_REVIEW)가 아님 (not_reviewable)"}
    ),
)
def admin_get_matches(db: AutocommitDB, collection_id: uuid.UUID) -> Matches:
    return Matches.model_validate(service.matches(db, collection_id))
