"""목록 커서 인코딩 (docs/api/contract.md 4절, T06 리뷰 1차).

커서 = base64url(JSON {"k": <목록 종류>, "id": <마지막 행 id>}), 패딩 없음.
- 정렬 키 값(이름 등)은 넣지 않는다. 서버가 id로 그 행의 정렬 키를 다시 읽어 keyset 비교한다.
  그래서 길이가 데이터와 무관하게 고정 상한 안이고(가장 긴 종류 "admin-categories"로 약 90자,
  계약 상한 512자), 커서·로그에 이름 같은 데이터가 남지 않는다
- 불투명 값이다. 클라이언트는 받은 그대로 넘긴다
- 서명하지 않는다: 값을 바꿔도 "어디서부터 보여 줄지"만 달라지고, 필터·권한(활성만 등)은 서버가 매번
  다시 적용하므로 볼 수 없는 행이 드러나지 않는다
- 종류(`k`)가 다르거나 모양·타입이 틀리거나, 가리키는 행이 그 목록의 표에 없으면 400 `BAD_REQUEST`
"""

import base64
import binascii
import json
import uuid
from typing import cast

from app.core.errors import AppError

_INVALID_MESSAGE = "잘못된 커서입니다."


def invalid_cursor() -> AppError:
    return AppError(400, "BAD_REQUEST", _INVALID_MESSAGE)


def encode_cursor(kind: str, row_id: uuid.UUID) -> str:
    raw = json.dumps({"k": kind, "id": str(row_id)}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).rstrip(b"=").decode()


def decode_cursor(cursor: str, kind: str) -> uuid.UUID:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data: object = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, binascii.Error, UnicodeError):
        raise invalid_cursor() from None
    if not isinstance(data, dict):
        raise invalid_cursor()
    fields = cast(dict[str, object], data)
    row_id = fields.get("id")
    if fields.get("k") != kind or not isinstance(row_id, str) or len(fields) != 2:
        raise invalid_cursor()
    try:
        return uuid.UUID(row_id)
    except ValueError:
        raise invalid_cursor() from None
