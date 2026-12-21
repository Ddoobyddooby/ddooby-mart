"""AI 추출 API (T13, docs/api/contract.md 5.7절).

관리자 전용: /api/v1/admin/collections/{id}/extraction.
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.core.errors import (
    DEFAULT_MESSAGES,
    NOT_FOUND,
    AppError,
    error_responses,
    register_error_codes,
)
from app.db.connection import AutocommitDB
from app.modules.collection.storage import StorageDep
from app.modules.extraction import service
from app.modules.extraction.provider import DocumentExtractor, MockExtractor, OpenAIExtractor
from app.modules.extraction.schemas import Extraction

logger = logging.getLogger(__name__)

register_error_codes("AI_UNAVAILABLE")

public_router = APIRouter()
admin_router = APIRouter(prefix="/collections", tags=["admin-extraction"])

MOCK_MODEL = "mock"


class Setup:
    def __init__(self, extractor: DocumentExtractor, models: service.Models) -> None:
        self.extractor = extractor
        self.models = models


def get_setup(settings: Annotated[Settings, Depends(get_settings)]) -> Setup:
    """기본(`disabled`)은 꺼짐. Mock은 `AI_PROVIDER=mock`을 명시할 때만.

    운영에서 설정을 빠뜨려도 가짜 후보가 생기지 않게 한다.

    실제 OpenAI는 `AI_PROVIDER=openai` + 키 + 기본 모델이 모두 있을 때만.
    꺼짐·설정 부족이면 수집 상태를 바꾸기 전에 503 `AI_UNAVAILABLE`(실호출 0회).
    """
    if settings.ai_provider == "disabled":
        logger.warning("ai_disabled")
        raise AppError(503, "AI_UNAVAILABLE", DEFAULT_MESSAGES[503])
    if settings.ai_provider == "openai":
        if settings.openai_api_key is None or settings.ai_extraction_model is None:
            logger.warning("ai_not_configured")
            raise AppError(503, "AI_UNAVAILABLE", DEFAULT_MESSAGES[503])
        return Setup(
            OpenAIExtractor(settings.openai_api_key.get_secret_value()),
            service.Models(settings.ai_extraction_model, settings.ai_fallback_model),
        )
    return Setup(MockExtractor(), service.Models(MOCK_MODEL, None))


SetupDep = Annotated[Setup, Depends(get_setup)]

START_409 = (
    "UPLOADED가 아님·이미 처리 중·처리 끝남·동시 시작에서 짐 (not_extractable), "
    "가림 안 된 영수증 등 AI로 보낼 수 없음 (not_ai_ready), 동시 요청 충돌 (retry)"
)


@admin_router.post(
    "/{collection_id}/extraction",
    response_model=Extraction,
    summary="AI 추출 실행(검수 전 후보 생성, T13)",
    responses=error_responses(
        {
            404: NOT_FOUND,
            409: START_409,
            503: "Storage·AI 설정 없음 (STORAGE_UNAVAILABLE·AI_UNAVAILABLE), DB 장애",
        }
    ),
)
def admin_start_extraction(
    db: AutocommitDB, storage: StorageDep, setup: SetupDep, collection_id: uuid.UUID
) -> Extraction:
    return Extraction.model_validate(
        service.start(db, storage, setup.extractor, setup.models, collection_id)
    )


@admin_router.get(
    "/{collection_id}/extraction",
    response_model=Extraction,
    summary="AI 추출 상태·결과(검수 오류 포함, T13)",
    responses=error_responses({404: NOT_FOUND}),
)
def admin_get_extraction(db: AutocommitDB, collection_id: uuid.UUID) -> Extraction:
    return Extraction.model_validate(service.get(db, collection_id))
