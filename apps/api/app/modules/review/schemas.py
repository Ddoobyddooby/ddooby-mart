"""검수·공개 API 요청·응답 (T16·T17, docs/api/contract.md 5.12·5.13절)와 검수 이력(T19, 5.15).

품목 응답은 추출 결과와 같은 모양이다.
"""

import uuid
from datetime import date
from typing import Annotated, Any, ClassVar, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    StrictInt,
    ValidationInfo,
    field_validator,
)
from pydantic_core import PydanticCustomError

from app.core.barcode import Barcode
from app.core.fields import (
    CreateModel,
    PatchModel,
    ProductName,
    QuantityIn,
    ShortText,
    TimestampIn,
    UtcTimestamp,
    clean_text,
)
from app.modules.extraction.output import ITEM_FIELDS, MAX_INT32, MAX_ITEMS
from app.modules.extraction.schemas import ExtractedItem
from app.modules.price.schemas import (
    CONDITION_DESCRIPTION_MAX,
    Count,
    IdempotencyKey,
    PriceType,
    PriceWon,
)
from app.modules.product.schemas import PackCount, QuantityUnit
from app.modules.promotion.schemas import Title

Version = Annotated[
    StrictInt, Field(ge=1, le=MAX_INT32, description="화면이 본 품목 version. 다르면 409")
]


class ItemUpdate(PatchModel):
    """보낸 필드만 바꾼다(null = 비움). 보낸 필드는 불확실 표시(uncertain_fields)에서 빠진다."""

    NULLABLE: ClassVar[frozenset[str]] = frozenset({*ITEM_FIELDS, "matched_product_id"})

    version: Version
    product_name: ProductName | None = None
    brand: ShortText | None = None
    quantity: QuantityIn | None = None
    quantity_unit: QuantityUnit | None = None
    pack_count: PackCount | None = None
    barcode: Barcode | None = None
    price_type: PriceType | None = None
    sale_price: PriceWon | None = None
    regular_price: PriceWon | None = None
    buy_count: Count | None = None
    free_count: Count | None = None
    bundle_quantity: Annotated[StrictInt, Field(ge=2, le=99)] | None = None
    condition_description: (
        Annotated[
            str, AfterValidator(lambda v: clean_text(v, "조건 설명", CONDITION_DESCRIPTION_MAX))
        ]
        | None
    ) = None
    matched_product_id: uuid.UUID | None = Field(
        default=None, description="확정 상품. null이면 해제. 없거나 비활성이면 422 inactive"
    )


class ItemVersion(CreateModel):
    version: Version


class ItemRef(ItemVersion):
    item_id: uuid.UUID


def _unique_items[T: ItemRef](value: list[T]) -> list[T]:
    if len({ref.item_id for ref in value}) != len(value):
        raise ValueError("같은 품목을 두 번 보낼 수 없습니다")
    return value


class ApproveItem(ItemRef):
    product_id: uuid.UUID = Field(
        description="관리자가 화면에서 본 상품. 아직 확정 전이면 승인과 함께 확정한다"
    )


class ItemsApprove(CreateModel):
    items: Annotated[list[ApproveItem], AfterValidator(_unique_items)] = Field(
        min_length=1, max_length=MAX_ITEMS
    )


class ReviewedItems(BaseModel):
    items: list[ExtractedItem] = Field(description="요청한 품목 전부(item_no 순)")


# 다음 날 00:00 KST로 바꿔도 가격 기간의 허용 범위(2000~2099, UTC) 안이다
Day = Annotated[date, Field(ge=date(2000, 1, 2), le=date(2099, 12, 30))]


class ItemsPublish(CreateModel):
    """관측 일시·행사 기간은 문서에서 읽은 값을 관리자가 확인해 보낸다(서버가 추측하지 않는다)."""

    items: Annotated[list[ItemRef], AfterValidator(_unique_items)] = Field(
        min_length=1, max_length=MAX_ITEMS, description="공개할 승인 품목"
    )
    observed_at: TimestampIn = Field(
        description="관측 시각(오프셋 필수). 문서에 날짜만 있으면 그날 00:00+09:00"
    )
    starts_on: Day | None = Field(default=None, description="기간 첫날(KST)")
    ends_on: Day | None = Field(
        default=None,
        description="기간 마지막 날(KST, 그날 포함). 저장은 다음 날 00:00+09:00(종료 제외)",
    )
    promotion_title: Title | None = Field(
        default=None,
        description="PROMOTION 품목이 있으면 starts_on·ends_on과 함께 필수(없으면 422 missing)",
    )
    idempotency_key: IdempotencyKey

    @field_validator("ends_on")
    @classmethod
    def _not_before_start(cls, value: date | None, info: ValidationInfo) -> date | None:
        start = info.data.get("starts_on")
        if value is not None and start is not None and value < start:
            raise PydanticCustomError("range", "마지막 날은 첫날보다 빠를 수 없습니다")
        return value


class CollectionComplete(CreateModel):
    reject_items: Annotated[list[ItemRef], AfterValidator(_unique_items)] = Field(
        default_factory=list[ItemRef],
        max_length=MAX_ITEMS,
        description=(
            "완료와 함께 반려할 남은 품목(PENDING_REVIEW·HELD) 전부와 화면이 본 version. "
            "빠진 품목이 있으면 409 open_item"
        ),
    )


ReviewAction = Literal[
    "EDIT",
    "SELECT_PRODUCT",
    "HOLD",
    "REJECT",
    "APPROVE",
    "REOPEN",
    "COLLECTION_REJECT",
    "COLLECTION_COMPLETE",
]


class ReviewLog(BaseModel):
    id: uuid.UUID
    seq: int = Field(description="일어난 순서(같은 시각의 이력도 구분). 목록은 seq 최신순")
    item_id: uuid.UUID | None = Field(
        description="수집 반려·완료(COLLECTION_REJECT·COLLECTION_COMPLETE)는 null"
    )
    item_no: int | None
    item_name: str | None = Field(description="품목의 현재 product_name")
    admin_name: str
    action: ReviewAction
    before_values: dict[str, Any] = Field(description="바뀐 열의 이전 값(처음 고칠 때는 AI 원값)")
    after_values: dict[str, Any]
    product_names: dict[str, str | None] = Field(
        description="전/후 값의 matched_product_id에 나온 상품 id → 현재 이름(없으면 null)"
    )
    created_at: UtcTimestamp
