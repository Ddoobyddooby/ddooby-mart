"""keyset pagination 도우미 (contract.md 4절). `limit + 1`개를 읽어 다음 페이지 유무를 안다."""

import logging
from collections.abc import Callable, Sequence

from app.core.cursor import CURSOR_MAX, encode_cursor
from app.core.errors import DEFAULT_MESSAGES, AppError
from app.db.connection import Row

logger = logging.getLogger(__name__)


def page(
    rows: Sequence[Row], limit: int, kind: str, key: Callable[[Row], Sequence[object]]
) -> tuple[list[Row], str | None]:
    items = list(rows[:limit])
    if len(rows) <= limit or not items:
        return items, None
    cursor = encode_cursor(kind, key(items[-1]))
    if len(cursor) > CURSOR_MAX:
        # DB 정규형 제약(T06 리뷰 4차)으로 이론상 생기지 않는다.
        # 다음 쪽이 400이 되는 커서를 내주지 않고 원인이 드러나게 남긴다.
        # 정렬 키 값(이름)은 로그에 넣지 않는다
        logger.error("cursor_over_limit kind=%s length=%d max=%d", kind, len(cursor), CURSOR_MAX)
        raise AppError(500, "INTERNAL_ERROR", DEFAULT_MESSAGES[500])
    return items, cursor
