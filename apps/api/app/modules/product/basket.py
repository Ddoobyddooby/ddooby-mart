"""장바구니 마트별 총액(계약 5.22). 가격 판정은 5.4, 판매 조건은 5.14, 지난 일반가는 5.17 규칙."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictInt
from pydantic_core import PydanticCustomError

from app.core.fields import CODE_PATTERN, QuantityOut, UtcTimestamp
from app.core.money import Won
from app.modules.comparison.model import Freshness, PriceType
from app.modules.price_source.schemas import SourceType
from app.modules.product.schemas import QuantityUnit
from app.modules.promotion.schemas import OfferConditions

ITEMS_MAX = 50
QUANTITY_MAX = 99

ItemStatus = Literal["OK", "UNAVAILABLE", "NO_QUANTITY"]


class BasketRequestItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: UUID
    quantity: Annotated[StrictInt, Field(ge=1, le=QUANTITY_MAX, description="담은 수량")]


def _unique(items: list[BasketRequestItem]) -> list[BasketRequestItem]:
    # 오류 문구에 상품 id를 넣지 않는다(담은 상품은 응답 오류·로그에 남기지 않는다)
    if len({item.product_id for item in items}) != len(items):
        raise PydanticCustomError("duplicate_product", "같은 상품은 한 번만 담을 수 있습니다")
    return items


class BasketRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    region: Annotated[str, Field(pattern=CODE_PATTERN, description="지역 코드")]
    items: Annotated[
        list[BasketRequestItem],
        Field(min_length=1, max_length=ITEMS_MAX, description="같은 상품은 한 번만"),
        AfterValidator(_unique),
    ]


class BasketProduct(BaseModel):
    name: str
    brand: str | None
    origin: str | None
    category_code: str
    quantity: QuantityOut | None = Field(description="NO_QUANTITY면 null")
    quantity_unit: QuantityUnit | None
    pack_count: int


class BasketItem(BaseModel):
    product_id: UUID
    status: ItemStatus = Field(
        description="UNAVAILABLE: 없거나 비활성인 상품, NO_QUANTITY: 규격이 없는 상품."
        " OK가 아니면 모든 마트에서 가격 없음"
    )
    product: BasketProduct | None = Field(description="UNAVAILABLE이면 null")


class BasketPrice(BaseModel):
    price_id: UUID
    price_type: Literal["REGULAR", "PROMOTION"]
    sale_price: Won = Field(description="1개 값")
    subtotal: Won = Field(description="sale_price x 수량")
    observed_at: UtcTimestamp
    freshness: Freshness
    valid_until: UtcTimestamp | None = Field(description="종료(제외)")
    source_type: SourceType


class BasketPast(BaseModel):
    price_id: UUID
    sale_price: Won
    observed_at: UtcTimestamp


class BasketOffer(BaseModel):
    price_id: UUID
    price_type: PriceType = Field(
        description="REGULAR·PROMOTION은 구매 수량 제한(purchase_limit)을 넘거나"
        " 조건 설명(description)이 있어 합계에 쓰지 않은 가격"
    )
    sale_price: Won = Field(
        description="BULK는 묶음 전체, MULTIBUY는 buy_count개 값, 그 밖에는 1개 값"
    )
    buy_count: int | None
    free_count: int | None
    conditions: OfferConditions
    valid_until: UtcTimestamp | None = Field(description="종료(제외)")


class BasketLine(BaseModel):
    product_id: UUID
    quantity: int
    price: BasketPrice | None = Field(description="합계에 쓴 가격. 없으면 null(0원이 아니다)")
    past: BasketPast | None = Field(description="price가 null일 때만. 7일이 넘은 일반가(참고용)")
    offers: list[BasketOffer] = Field(description="합계에 넣지 않은 현재 가격")


class BasketStore(BaseModel):
    store_id: UUID
    store_name: str
    complete: bool = Field(description="담은 상품 모두에 price가 있다")
    priced_count: int
    total: Won | None = Field(
        description="price가 있는 상품의 subtotal 합. complete가 아니면 부분 합계, 0개면 null"
    )
    lowest: bool = Field(description="complete인 마트가 2곳 이상일 때 가장 낮은 total(동률 모두)")
    difference: Won | None = Field(
        description="가장 낮은 total과의 차이. complete가 아니거나 1곳뿐이면 null"
    )
    oldest_observed_at: UtcTimestamp | None = Field(
        description="합계에 쓴 가격의 가장 이른 관측 시각"
    )
    lines: list[BasketLine] = Field(description="요청한 상품 전부, 요청 순서")


class BasketComparison(BaseModel):
    as_of: UtcTimestamp
    refresh_at: UtcTimestamp | None = Field(
        description="price·offers 중 가장 먼저 쓸 수 없게 되는 시각과,"
        " 담은 상품의 시작 전 가격이 시작되는 시각 중 이른 것"
    )
    item_count: int
    items: list[BasketItem] = Field(description="요청 순서")
    stores: list[BasketStore] = Field(
        description="complete인 마트(total 낮은 순), 그다음 priced_count가 많은 순"
    )
    stores_without_prices: int = Field(
        description="price·past·offers가 하나도 없는 활성 마트 수(stores에 없다)"
    )
