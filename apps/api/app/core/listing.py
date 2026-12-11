"""keyset pagination 도우미 (contract.md 4절). `limit + 1`개를 읽어 다음 페이지 유무를 안다."""

from collections.abc import Callable, Sequence

from app.core.cursor import encode_cursor


def page[T](
    rows: Sequence[T], limit: int, kind: str, key: Callable[[T], Sequence[object]]
) -> tuple[list[T], str | None]:
    items = list(rows[:limit])
    if len(rows) <= limit or not items:
        return items, None
    return items, encode_cursor(kind, key(items[-1]))
