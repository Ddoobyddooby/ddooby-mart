"""keyset pagination 도우미 (contract.md 4절). `limit + 1`개를 읽어 다음 페이지 유무를 안다."""

import uuid
from collections.abc import Sequence

from app.core.cursor import encode_cursor
from app.db.connection import Row


def page(rows: Sequence[Row], limit: int, kind: str) -> tuple[list[Row], str | None]:
    items = list(rows[:limit])
    if len(rows) <= limit or not items:
        return items, None
    last_id = items[-1]["id"]
    assert isinstance(last_id, uuid.UUID)
    return items, encode_cursor(kind, last_id)
