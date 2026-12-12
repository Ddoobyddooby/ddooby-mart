import uuid
from datetime import datetime

from pydantic import BaseModel, StrictBool

from app.core.fields import CreateModel, GroupName, PatchModel


class ProductGroupPublic(BaseModel):
    id: uuid.UUID
    category_code: str
    name: str


class ProductGroupAdmin(BaseModel):
    id: uuid.UUID
    category_id: uuid.UUID
    category_code: str
    category_name: str
    name: str
    active: bool
    created_at: datetime
    updated_at: datetime


class ProductGroupCreate(CreateModel):
    category_id: uuid.UUID
    name: GroupName


class ProductGroupUpdate(PatchModel):
    # category_id는 생성 후 변경 불가 → 필드가 없으므로 보내면 422(extra forbid)
    name: GroupName | None = None
    active: StrictBool | None = None
