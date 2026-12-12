"""행사 스키마 (T08, docs/api/contract.md 가격 절).

기간: 시작 포함·종료 제외. "기간 모름" = 둘 다 null. 한쪽만 있는 기간도 허용한다(보완 1-3).
마트·출처·기간은 만든 뒤 바꾸지 않는다(T04).
기간 불명 행사는 기간 확정(confirm-period)으로 대체한다.
"""

import uuid
from typing import Annotated, ClassVar

from pydantic import AfterValidator, BaseModel, Field, StrictBool

from app.core.fields import CreateModel, PatchModel, TimestampIn, UtcTimestamp, clean_text
from app.modules.price.schemas import IdempotencyKey

TITLE_MAX = 200
DESCRIPTION_MAX = 1000

Title = Annotated[str, AfterValidator(lambda v: clean_text(v, "제목", TITLE_MAX))]
Description = Annotated[str, AfterValidator(lambda v: clean_text(v, "설명", DESCRIPTION_MAX))]


class PromotionCreate(CreateModel):
    store_id: uuid.UUID
    source_id: uuid.UUID = Field(description="같은 마트 출처 또는 공유 출처")
    title: Title
    description: Description | None = None
    valid_from: TimestampIn | None = Field(default=None, description="시작(포함)")
    valid_until: TimestampIn | None = Field(
        default=None, description='종료(제외). "13일까지" → 14일 00:00+09:00'
    )


class PromotionUpdate(PatchModel):
    NULLABLE: ClassVar[frozenset[str]] = frozenset({"description"})

    title: Title | None = None
    description: Description | None = None
    active: StrictBool | None = None


class PeriodConfirm(CreateModel):
    valid_from: TimestampIn
    valid_until: TimestampIn
    idempotency_key: IdempotencyKey


class PromotionAdmin(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    store_name: str
    source_id: uuid.UUID
    source_type: str
    source_label: str
    title: str
    description: str | None
    valid_from: UtcTimestamp | None
    valid_until: UtcTimestamp | None
    active: bool
    replaces_id: uuid.UUID | None = Field(description="기간 확정으로 대체한 기존 행사")
    replaced_by_id: uuid.UUID | None = Field(description="이 행사를 대체한 새 행사(기간 확정)")
    current_price_count: int = Field(description="연결된 현재 가격 수(철회·정정 제외)")
    created_at: UtcTimestamp
    updated_at: UtcTimestamp


class PeriodConfirmed(BaseModel):
    promotion: PromotionAdmin
    corrected_count: int = Field(description="새 행사·새 기간으로 정정한 가격 수")
