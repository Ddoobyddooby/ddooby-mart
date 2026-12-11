"""목록 pagination 초안 (docs/api/contract.md 4절). 커서 방식.

요청: `?limit=20&cursor=<불투명 문자열>`
응답: `{"items": [...], "next_cursor": "<문자열>" | null}`

- `cursor`는 서버가 만든 불투명 값이다. 클라이언트는 해석·조립하지 않고 받은 그대로 넘긴다.
- `next_cursor`가 null이면 마지막 페이지다.
- 전체 개수(total)는 기본으로 주지 않는다. 필요한 관리자 목록에서만 별도로 정한다(T06 이후).
"""

from typing import Annotated

from fastapi import Query
from pydantic import BaseModel, Field

DEFAULT_LIMIT = 20
MAX_LIMIT = 100


class PageParams(BaseModel):
    limit: int
    cursor: str | None


def page_params(
    limit: Annotated[
        int, Query(ge=1, le=MAX_LIMIT, description=f"한 번에 받을 개수 (1~{MAX_LIMIT})")
    ] = DEFAULT_LIMIT,
    cursor: Annotated[
        str | None,
        Query(
            description="이전 응답의 next_cursor. 2048자 초과·해석 실패는 400(app/core/cursor.py)"
        ),
    ] = None,
) -> PageParams:
    return PageParams(limit=limit, cursor=cursor)


class CursorPage[T](BaseModel):
    items: list[T]
    next_cursor: str | None = Field(default=None, description="다음 페이지 커서. null이면 끝")
