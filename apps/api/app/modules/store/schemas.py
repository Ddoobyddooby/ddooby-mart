import uuid
from datetime import datetime
from typing import ClassVar

from pydantic import BaseModel, StrictBool

from app.core.fields import Address, CreateModel, Name, PatchModel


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
