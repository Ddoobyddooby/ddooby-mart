import uuid
from datetime import datetime

from pydantic import BaseModel, StrictBool

from app.core.fields import (
    BaseQuantityIn,
    BaseUnit,
    Code,
    CreateModel,
    Name,
    PatchModel,
    QuantityOut,
    SortOrder,
)


class CategoryPublic(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    base_quantity: QuantityOut
    base_unit: BaseUnit
    sort_order: int


class CategoryAdmin(CategoryPublic):
    active: bool
    created_at: datetime
    updated_at: datetime


class CategoryCreate(CreateModel):
    code: Code
    name: Name
    base_quantity: BaseQuantityIn
    base_unit: BaseUnit
    sort_order: SortOrder = 0


class CategoryUpdate(PatchModel):
    # code·base_unit은 생성 후 변경 불가 → 필드가 없으므로 보내면 422(extra forbid)
    name: Name | None = None
    base_quantity: BaseQuantityIn | None = None
    sort_order: SortOrder | None = None
    active: StrictBool | None = None
