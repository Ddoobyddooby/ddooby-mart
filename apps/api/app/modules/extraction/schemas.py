"""AI 추출 API 응답 (T13·T14a, docs/api/contract.md 5.7.5·5.8절).

금액은 숫자 문자열(Won), 범위 밖 값도 그대로.
"""

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from app.core.fields import UtcTimestamp
from app.core.money import DecimalStr, Won
from app.modules.collection.ai_input import BlockReason
from app.modules.collection.schemas import CollectionStatus
from app.modules.extraction.output import ItemField
from app.modules.extraction.provider import FailureReason
from app.modules.price.schemas import PriceType

ExtractionFailure = (
    FailureReason | Literal["invalid_structure", "no_items", "save_failed", "expired"] | BlockReason
)


class ReviewError(BaseModel):
    field: str = Field(description="검수 오류가 난 필드")
    type: str = Field(
        description=(
            "missing · out_of_range · below_sale · not_allowed · unknown_unit · invalid_format · "
            "range · 바코드 검사 type"
        )
    )


class ExtractedDocument(BaseModel):
    store_name: str | None
    observed_at: str | None = Field(description="문서에서 읽은 관측 일시 원문")
    promotion_start: str | None
    promotion_end: str | None = Field(description="행사 마지막 날(적힌 그대로)")
    review_errors: list[ReviewError]


class ExtractedItem(BaseModel):
    id: uuid.UUID
    item_no: int = Field(description="추출 순서(1부터)")
    status: Literal["PENDING_REVIEW"] = Field(description="모두 검수 전 후보(BR-005)")
    product_name: str | None = Field(description="이미지에 적힌 상품명 원문")
    brand: str | None
    quantity: DecimalStr | None
    quantity_unit: str | None = Field(description="모델이 적은 그대로(알 수 없는 단위면 검수 오류)")
    pack_count: int | None
    barcode: str | None
    price_type: PriceType | None
    sale_price: Won | None = Field(description="범위 밖(0·음수 포함)도 그대로. null은 판독 불가")
    regular_price: Won | None
    buy_count: int | None
    free_count: int | None
    bundle_quantity: int | None
    condition_description: str | None
    evidence_images: list[int] = Field(description="근거 이미지 번호(position)")
    uncertain_fields: list[ItemField]
    review_errors: list[ReviewError]


class ExtractionAttempt(BaseModel):
    id: uuid.UUID
    started_at: UtcTimestamp
    finished_at: UtcTimestamp | None = Field(description="끝나지 않았으면(처리 중·결과 불명) null")
    called: bool = Field(description="외부 호출까지 감(시도 한도 3회에 센다)")
    outcome: Literal["PENDING_REVIEW", "FAILED"] | None
    failure_reason: ExtractionFailure | None
    extraction_model: str | None


class Extraction(BaseModel):
    collection_id: uuid.UUID
    status: CollectionStatus
    failure_reason: ExtractionFailure | None = Field(
        description="FAILED 사유(열거 값). AI 장애·응답 사유 또는 외부 전송 관문 차단 사유"
    )
    extraction_model: str | None = Field(
        description="채택한 결과의 모델(실패면 마지막으로 부른 모델, 부르기 전에 막혔으면 null)"
    )
    processing_started_at: UtcTimestamp | None
    processed_at: UtcTimestamp | None
    current_attempt_id: uuid.UUID | None = Field(
        description="현재(또는 마지막) 시도. 재시도·되돌리기 요청의 attempt_id로 그대로 보낸다"
    )
    attempts_used: int = Field(
        description="외부 호출까지 간 시도 수(관문 차단·되돌리기는 세지 않음)"
    )
    attempts_limit: int = Field(description="수집당 시도 한도(3)")
    attempts: list[ExtractionAttempt] = Field(description="시도 기록(오래된 순). 이전 사유·모델")
    document: ExtractedDocument | None = Field(description="PENDING_REVIEW일 때만")
    items: list[ExtractedItem]


class AttemptRef(BaseModel):
    attempt_id: uuid.UUID | None = Field(
        description=(
            "요청이 본 현재 시도(추출 상태의 current_attempt_id, 없으면 null). 잠금 안의 현재 "
            "시도와 다르면 409 attempt_mismatch"
        )
    )


class AiUsage(BaseModel):
    month: str = Field(description="KST 달력 월 YYYY-MM")
    budget_micro: int | None = Field(
        description="월 한도(micro-USD). OpenAI 경로의 유효한 설정이 없으면 null(그때 실호출 503)"
    )
    reserved_micro: int = Field(description="정산 전 예약 합계(결과 불명·만료 시도 포함)")
    used_micro: int = Field(description="정산한 사용액")
