import uuid
from datetime import datetime
from typing import ClassVar

from pydantic import BaseModel, Field, StrictBool

from app.core.fields import Address, CreateModel, Name, PatchModel, UtcTimestamp
from app.core.money import Won
from app.core.pagination import CursorPage
from app.modules.price_source.schemas import SourceType
from app.modules.promotion.schemas import OfferProduct, OfferUnitPrice


class StorePublic(BaseModel):
    id: uuid.UUID
    region_code: str
    name: str
    address: str | None


class StoreAdmin(BaseModel):
    id: uuid.UUID
    region_id: uuid.UUID
    region_code: str
    name: str
    address: str | None
    active: bool
    created_at: datetime
    updated_at: datetime


class StoreCreate(CreateModel):
    region_id: uuid.UUID
    name: Name
    address: Address | None = None


class StoreUpdate(PatchModel):
    NULLABLE: ClassVar[frozenset[str]] = frozenset({"address"})

    name: Name | None = None
    address: Address | None = None
    active: StrictBool | None = None


# ──────────────────────── 마트 일반가(T26, contract 5.19절 (3)) ────────────────────────


class StoreRegularPrice(BaseModel):
    """한 상품의 이 마트 대표 일반가(5.4 EXACT·REGULAR). 5.17 REGULAR 묶음의 이 마트 가격과 같다."""

    price_id: uuid.UUID
    sale_price: Won = Field(description="1개 값(규격은 product의 가격 기록 값)")
    unit_price: OfferUnitPrice = Field(
        description="기준량당 금액. 비교 값을 낼 수 없는 기록은 싣지 않으므로 늘 있다"
    )
    observed_at: UtcTimestamp
    display_until: UtcTimestamp = Field(
        description="이 시각부터 보여 주지 않는다(제외). 관측 168시간 초과와 기록 종료 중 빠른 쪽"
    )
    source_type: SourceType
    product: OfferProduct


class StorePricePage(CursorPage[StoreRegularPrice]):
    as_of: UtcTimestamp = Field(description="유효 여부를 판정한 서버 시각")
