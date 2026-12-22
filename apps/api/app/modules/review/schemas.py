"""검수 API 요청·응답 (T16, docs/api/contract.md 5.12절). 품목 응답은 추출 결과와 같은 모양이다."""

import uuid
from typing import Annotated, ClassVar

from pydantic import AfterValidator, BaseModel, Field, StrictInt, field_validator

from app.core.barcode import Barcode
from app.core.fields import (
    CreateModel,
    PatchModel,
    ProductName,
    QuantityIn,
    ShortText,
    clean_text,
)
from app.modules.extraction.output import ITEM_FIELDS, MAX_INT32, MAX_ITEMS
from app.modules.extraction.schemas import ExtractedItem
from app.modules.price.schemas import CONDITION_DESCRIPTION_MAX, Count, PriceType, PriceWon
from app.modules.product.schemas import PackCount, QuantityUnit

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


class ApproveItem(ItemVersion):
    item_id: uuid.UUID
    product_id: uuid.UUID = Field(
        description="관리자가 화면에서 본 상품. 아직 확정 전이면 승인과 함께 확정한다"
    )


class ItemsApprove(CreateModel):
    items: list[ApproveItem] = Field(min_length=1, max_length=MAX_ITEMS)

    @field_validator("items")
    @classmethod
    def _unique(cls, value: list[ApproveItem]) -> list[ApproveItem]:
        if len({ref.item_id for ref in value}) != len(value):
            raise ValueError("같은 품목을 두 번 보낼 수 없습니다")
        return value


class ApprovedItems(BaseModel):
    items: list[ExtractedItem] = Field(description="요청한 품목 전부(item_no 순)")
