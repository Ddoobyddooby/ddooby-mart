"""공개 상품 가격 비교(계약 5.17)."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.core.fields import QuantityOut, UtcTimestamp
from app.core.money import DecimalStr, Won
from app.modules.comparison.model import Freshness, PriceType, SampleStatus, ValueKind
from app.modules.price_source.schemas import SourceType
from app.modules.product.schemas import QuantityUnit, RegularSummary, SearchProductFields
from app.modules.promotion.schemas import OfferConditions


class StorePrice(BaseModel):
    price_id: UUID
    store_id: UUID
    store_name: str
    price_type: PriceType
    sale_price: Won
    regular_price: Won | None
    discount_rate: DecimalStr | None
    value: DecimalStr | None
    quantity: QuantityOut
    quantity_unit: QuantityUnit
    pack_count: int
    buy_count: int | None
    free_count: int | None
    conditions: OfferConditions
    observed_at: UtcTimestamp
    freshness: Freshness
    valid_from: UtcTimestamp | None
    valid_until: UtcTimestamp | None
    source_type: SourceType
    representative: bool


class PriceGroup(BaseModel):
    bucket: PriceType
    sample: SampleStatus
    store_count: int
    value: DecimalStr | None
    lowest: DecimalStr | None
    highest: DecimalStr | None
    average: DecimalStr | None
    average_sale_price: Won | None
    prices: list[StorePrice]


class RelatedProduct(SearchProductFields):
    regular: RegularSummary
    value: DecimalStr | None
    differs: list[Literal["brand", "origin", "grade", "variety", "storage"]]
    comparable: bool


class RelatedProducts(BaseModel):
    total: int
    items: list[RelatedProduct]


class ProductPrices(BaseModel):
    as_of: UtcTimestamp
    refresh_at: UtcTimestamp | None
    value_kind: ValueKind
    base_quantity: QuantityOut
    base_unit: QuantityUnit
    groups: list[PriceGroup]
    past: list[StorePrice]
    unit: RelatedProducts
    similar: RelatedProducts
