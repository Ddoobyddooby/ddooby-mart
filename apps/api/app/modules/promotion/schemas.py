"""행사 스키마 (T08, docs/api/contract.md 가격 절).

기간: 시작 포함·종료 제외. "기간 모름" = 둘 다 null. 한쪽만 있는 기간도 허용한다(보완 1-3).
마트·출처·기간은 만든 뒤 바꾸지 않는다(T04).
기간 불명 행사는 기간 확정(confirm-period)으로 대체한다.
"""

import uuid
from typing import Annotated, ClassVar, Literal

from pydantic import AfterValidator, BaseModel, Field, StrictBool

from app.core.fields import (
    CreateModel,
    PatchModel,
    QuantityOut,
    TimestampIn,
    UtcTimestamp,
    clean_text,
)
from app.core.money import DecimalStr, Won
from app.core.pagination import CursorPage
from app.modules.price.schemas import IdempotencyKey
from app.modules.price_source.schemas import SourceType
from app.modules.product.schemas import QuantityUnit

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


# ───────────────────────────── 공개(T21, contract 5.14절) ─────────────────────────────

OfferType = Literal["PROMOTION", "MEMBER", "CARD", "BULK", "MULTIBUY", "CLEARANCE"]


class OfferUnitPrice(BaseModel):
    value: DecimalStr = Field(description="기준량당 금액(소수 2자리)")
    base_quantity: QuantityOut
    base_unit: QuantityUnit


class OfferConditions(BaseModel):
    description: str | None = None
    card_issuer: str | None = None
    bundle_quantity: int | None = None
    purchase_limit: int | None = None


class OfferPromotion(BaseModel):
    id: uuid.UUID
    title: str


class OfferStore(BaseModel):
    id: uuid.UUID
    name: str


class OfferProduct(BaseModel):
    id: uuid.UUID
    name: str
    brand: str | None
    origin: str | None
    category_code: str
    quantity: QuantityOut = Field(description="가격 기록의 규격(상품 규격이 아니라)")
    quantity_unit: QuantityUnit
    pack_count: int


class Offer(BaseModel):
    """행사 가격 1건. 관리자 자유 입력(출처 label·행사 설명)과 작성자는 넣지 않는다."""

    price_id: uuid.UUID
    price_type: OfferType
    sale_price: Won = Field(
        description="BULK는 묶음 전체, MULTIBUY는 buy_count개 값, 그 밖에는 1개 값"
    )
    unit_price: OfferUnitPrice | None = Field(description="환산할 수 없으면 null")
    buy_count: int | None
    free_count: int | None
    conditions: OfferConditions
    valid_from: UtcTimestamp = Field(description="시작(포함). 행사 기간과 기록 기간의 교집합")
    valid_until: UtcTimestamp = Field(description="종료(제외)")
    display_until: UtcTimestamp = Field(
        description="이 시각부터 보여 주지 않는다(제외). 행사 종료와 관측 168시간 초과 중 빠른 쪽"
    )
    observed_at: UtcTimestamp
    source_type: SourceType
    promotion: OfferPromotion | None = Field(description="PROMOTION만 있다")
    store: OfferStore
    product: OfferProduct


class OfferPage(CursorPage[Offer]):
    as_of: UtcTimestamp = Field(description="유효 여부를 판정한 서버 시각")


# ──────────────────────── 공개 행사 상세(T26, contract 5.19절 (2)) ────────────────────────


class PublicPromotion(BaseModel):
    """행사 1건. 설명(관리자 자유 입력)·출처·전단지 이미지는 내지 않는다."""

    id: uuid.UUID
    title: str
    valid_from: UtcTimestamp = Field(description="시작(포함)")
    valid_until: UtcTimestamp = Field(
        description="종료(제외). 화면은 이 시각부터 행사 전체를 숨기고 다시 조회한다"
    )
    store: OfferStore


class PromotionDetail(CursorPage[Offer]):
    as_of: UtcTimestamp = Field(description="유효 여부를 판정한 서버 시각")
    promotion: PublicPromotion
