"""AI 추출 API (T13·T14a, docs/api/contract.md 5.7·5.8절).

관리자 전용: /api/v1/admin/collections/{id}/extraction(·/retry·/revert), /api/v1/admin/ai-usage,
/api/v1/admin/extraction-attempts(T19, 5.15).
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.config import Settings, get_settings
from app.core.errors import (
    BAD_CURSOR,
    DEFAULT_MESSAGES,
    NOT_FOUND,
    AppError,
    error_responses,
    register_error_codes,
)
from app.core.pagination import CursorPage, PageParams, page_params
from app.db.connection import AutocommitDB, ConnectorDep
from app.modules.collection.storage import StorageDep
from app.modules.extraction import service
from app.modules.extraction.budget import budget_for, key_fingerprint
from app.modules.extraction.provider import MockExtractor, OpenAIExtractor
from app.modules.extraction.schemas import (
    AiUsage,
    AttemptLog,
    AttemptOutcomeFilter,
    AttemptRef,
    Extraction,
)
from app.modules.extraction.service import Setup

logger = logging.getLogger(__name__)

register_error_codes("AI_UNAVAILABLE")

public_router = APIRouter()
admin_router = APIRouter(prefix="/collections", tags=["admin-extraction"])
usage_router = APIRouter(prefix="/ai-usage", tags=["admin-extraction"])
attempts_router = APIRouter(prefix="/extraction-attempts", tags=["admin-extraction"])

MOCK_MODEL = "mock"

__all__ = ["Setup", "get_setup"]


def get_setup(settings: Annotated[Settings, Depends(get_settings)]) -> Setup:
    """기본(`disabled`)은 꺼짐. Mock은 `AI_PROVIDER=mock`을 명시할 때만.

    운영에서 설정을 빠뜨려도 가짜 후보가 생기지 않게 한다.

    실제 OpenAI는 `AI_PROVIDER=openai` + 키 + 기본 모델 + 유효한 월 예산 + 모든 모델의 단가가 있을
    때만(T14a — 예산 없이 무제한으로 부르지 않는다). 꺼짐·설정 부족이면 수집 상태를 바꾸기 전에 503
    `AI_UNAVAILABLE`(실호출 0회). Mock은 비용 회계를 하지 않는다(테스트는 Setup에 예산을 넣는다).
    """
    if settings.ai_provider == "disabled":
        logger.warning("ai_disabled")
        raise AppError(503, "AI_UNAVAILABLE", DEFAULT_MESSAGES[503])
    if settings.ai_provider == "openai":
        if settings.openai_api_key is None or settings.ai_extraction_model is None:
            logger.warning("ai_not_configured")
            raise AppError(503, "AI_UNAVAILABLE", DEFAULT_MESSAGES[503])
        models = service.Models(settings.ai_extraction_model, settings.ai_fallback_model)
        budget = budget_for(settings.ai_monthly_budget_usd, models.chain())
        if budget is None:
            logger.warning("ai_budget_invalid")
            raise AppError(503, "AI_UNAVAILABLE", DEFAULT_MESSAGES[503])
        key = settings.openai_api_key.get_secret_value()
        return Setup(OpenAIExtractor(key), models, budget, key_fingerprint(key))
    return Setup(MockExtractor(), service.Models(MOCK_MODEL, None))


SetupDep = Annotated[Setup, Depends(get_setup)]

START_409 = (
    "UPLOADED가 아님·이미 처리 중·처리 끝남·동시 시작에서 짐 (not_extractable), "
    "가림 안 된 영수증 등 AI로 보낼 수 없음 (not_ai_ready), 시도 3회 소진 (attempts_exhausted), "
    "이번 달 비용 한도 (budget_exceeded), 동시 요청 충돌 (retry)"
)
RETRY_409 = (
    "FAILED가 아님·재시도 불가 사유 (not_retryable), 관문 차단 사유 (revert_required), "
    "요청이 본 시도와 현재 시도가 다름 (attempt_mismatch), "
    "auth_error인데 키가 그대로 (key_unchanged), 시도 3회 소진 (attempts_exhausted), "
    "이번 달 비용 한도 (budget_exceeded), 동시 요청 충돌 (retry)"
)
AI_503 = "Storage·AI 설정 없음 (STORAGE_UNAVAILABLE·AI_UNAVAILABLE), DB 장애"


@admin_router.post(
    "/{collection_id}/extraction",
    response_model=Extraction,
    summary="AI 추출 실행(검수 전 후보 생성, T13)",
    responses=error_responses(
        {
            404: NOT_FOUND,
            409: START_409,
            503: AI_503,
        }
    ),
)
def admin_start_extraction(
    connect: ConnectorDep, storage: StorageDep, setup: SetupDep, collection_id: uuid.UUID
) -> Extraction:
    return Extraction.model_validate(service.start(connect, storage, setup, collection_id))


@admin_router.post(
    "/{collection_id}/extraction/retry",
    response_model=Extraction,
    summary="AI 추출 재시도(FAILED → PROCESSING, 수동, T14a)",
    responses=error_responses({404: NOT_FOUND, 409: RETRY_409, 503: AI_503}),
)
def admin_retry_extraction(
    connect: ConnectorDep,
    storage: StorageDep,
    setup: SetupDep,
    collection_id: uuid.UUID,
    body: AttemptRef,
) -> Extraction:
    return Extraction.model_validate(
        service.retry(connect, storage, setup, collection_id, body.attempt_id)
    )


@admin_router.post(
    "/{collection_id}/extraction/revert",
    response_model=Extraction,
    summary="관문 차단 실패 되돌리기(FAILED → UPLOADED, 시도 차감 없음, T14a)",
    responses=error_responses(
        {
            404: NOT_FOUND,
            409: (
                "관문 차단 사유의 FAILED가 아님 (not_revertible), "
                "요청이 본 시도와 현재 시도가 다름 (attempt_mismatch), 동시 요청 충돌 (retry)"
            ),
        }
    ),
)
def admin_revert_extraction(
    connect: ConnectorDep, collection_id: uuid.UUID, body: AttemptRef
) -> Extraction:
    return Extraction.model_validate(service.revert(connect, collection_id, body.attempt_id))


@admin_router.get(
    "/{collection_id}/extraction",
    response_model=Extraction,
    summary="AI 추출 상태·결과(검수 오류 포함, T13)",
    responses=error_responses({404: NOT_FOUND}),
)
def admin_get_extraction(db: AutocommitDB, collection_id: uuid.UUID) -> Extraction:
    return Extraction.model_validate(service.get(db, collection_id))


@usage_router.get(
    "",
    response_model=AiUsage,
    summary="월(KST) AI 비용 예약·사용·한도·모델별·시도 수(T14a·T19)",
    responses=error_responses({422: "형식이 YYYY-MM이 아님·아직 오지 않은 달 (VALIDATION_ERROR)"}),
)
def admin_get_ai_usage(
    db: AutocommitDB,
    settings: Annotated[Settings, Depends(get_settings)],
    month: Annotated[
        str | None,
        Query(
            pattern=r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])$",
            description="KST 달력 월 YYYY-MM. 생략하면 이번 달, 미래 달은 422",
        ),
    ] = None,
) -> AiUsage:
    budget = (
        budget_for(
            settings.ai_monthly_budget_usd,
            service.Models(settings.ai_extraction_model, settings.ai_fallback_model).chain(),
        )
        if settings.ai_provider == "openai" and settings.ai_extraction_model
        else None
    )
    return AiUsage.model_validate(service.usage(db, budget, month))


@attempts_router.get(
    "",
    response_model=CursorPage[AttemptLog],
    summary="AI 추출 시도 기록(시작 시각·id 최신순, T19)",
    responses=error_responses({400: BAD_CURSOR}),
)
def admin_list_extraction_attempts(
    db: AutocommitDB,
    paging: Annotated[PageParams, Depends(page_params)],
    outcome: Annotated[
        AttemptOutcomeFilter | None,
        Query(description="PENDING_REVIEW · FAILED · RUNNING(처리 중). 생략하면 전부"),
    ] = None,
) -> CursorPage[AttemptLog]:
    rows, next_cursor = service.list_attempts(db, outcome, paging.cursor, paging.limit)
    return CursorPage(items=[AttemptLog.model_validate(r) for r in rows], next_cursor=next_cursor)
