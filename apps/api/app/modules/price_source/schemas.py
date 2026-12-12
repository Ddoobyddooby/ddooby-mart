"""가격 출처 스키마 (T08, docs/api/contract.md 가격 절). 출처는 수정·삭제하지 않는다(T04 권한)."""

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from app.core.fields import CreateModel, LabelText, UtcTimestamp

SourceType = Literal["MANUAL", "BULK_IMPORT", "FLYER", "RECEIPT", "PRICE_TAG"]
STORE_REQUIRED_TYPES = frozenset({"FLYER", "RECEIPT", "PRICE_TAG"})


class PriceSourceCreate(CreateModel):
    source_type: SourceType
    label: LabelText = Field(description="공백을 정리한 1~200자. 예: 12월 2주 전단지")
    store_id: uuid.UUID | None = Field(
        default=None,
        description="전단지·영수증·가격표는 필수. 직접 입력·일괄 입력은 생략하면 공유 출처",
    )


class PriceSourceAdmin(BaseModel):
    id: uuid.UUID
    source_type: SourceType
    label: str
    store_id: uuid.UUID | None
    store_name: str | None
    created_by_name: str | None
    created_at: UtcTimestamp
