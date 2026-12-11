import uuid
from datetime import datetime

from pydantic import BaseModel, StrictBool

from app.core.fields import Code, CreateModel, Name, PatchModel


class RegionPublic(BaseModel):
    id: uuid.UUID
    code: str
    name: str


class RegionAdmin(RegionPublic):
    active: bool
    created_at: datetime
    updated_at: datetime


class RegionCreate(CreateModel):
    code: Code
    name: Name


class RegionUpdate(PatchModel):
    name: Name | None = None
    active: StrictBool | None = None
