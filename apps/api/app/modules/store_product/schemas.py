import uuid
from datetime import datetime
from typing import ClassVar

from pydantic import BaseModel, Field, StrictBool

from app.core.fields import CreateModel, LabelText, PatchModel


class StoreProductAdmin(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    store_name: str
    region_code: str
    store_effective_active: bool = Field(description="마트·지역 모두 활성")
    product_id: uuid.UUID
    product_name: str
    store_label: str | None
    active: bool
    effective_active: bool = Field(
        description="마트별 상품·마트·지역·상품·상품군·카테고리 모두 활성(T08 가격 입력 가능 조건)"
    )
    created_at: datetime
    updated_at: datetime


class StoreProductCreate(CreateModel):
    store_id: uuid.UUID
    product_id: uuid.UUID
    store_label: LabelText | None = Field(default=None, description="마트에서 쓰는 표기")


class StoreProductUpdate(PatchModel):
    # store_id·product_id는 변경 불가 → 필드가 없으므로 보내면 422(extra forbid)
    NULLABLE: ClassVar[frozenset[str]] = frozenset({"store_label"})

    store_label: LabelText | None = None
    active: StrictBool | None = None
