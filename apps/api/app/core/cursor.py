"""목록 커서 인코딩 (docs/api/contract.md 4절, T06).

커서 = base64url(JSON {"k": <목록 종류>, "v": [정렬 키..., id]}), 패딩 없음.
- 불투명 값이다. 클라이언트는 받은 그대로 넘긴다
- 서명하지 않는다: 값을 바꿔도 "어디서부터 보여 줄지"만 달라지고, 필터·권한(활성만 등)은 서버가 매번
  다시 적용하므로 볼 수 없는 행이 드러나지 않는다
- 종류(`k`)가 다르거나 모양·타입이 틀리면 400 `BAD_REQUEST`
"""

import base64
import binascii
import json
import uuid
from collections.abc import Sequence
from typing import Literal, cast

from app.core.errors import AppError

KeyType = Literal["str", "int", "uuid"]

_INVALID_MESSAGE = "잘못된 커서입니다."


def invalid_cursor() -> AppError:
    return AppError(400, "BAD_REQUEST", _INVALID_MESSAGE)


def encode_cursor(kind: str, values: Sequence[object]) -> str:
    payload = [str(v) if isinstance(v, uuid.UUID) else v for v in values]
    raw = json.dumps({"k": kind, "v": payload}, ensure_ascii=False, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).rstrip(b"=").decode()


def decode_cursor(cursor: str, kind: str, types: Sequence[KeyType]) -> list[object]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data: object = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, binascii.Error, UnicodeError):
        raise invalid_cursor() from None
    if not isinstance(data, dict):
        raise invalid_cursor()
    fields = cast(dict[str, object], data)
    values = fields.get("v")
    if fields.get("k") != kind or not isinstance(values, list):
        raise invalid_cursor()
    items = cast(list[object], values)
    if len(items) != len(types):
        raise invalid_cursor()
    out: list[object] = []
    for value, expected in zip(items, types, strict=True):
        if (expected == "str" and isinstance(value, str) and len(value) <= 300) or (
            expected == "int" and isinstance(value, int) and not isinstance(value, bool)
        ):
            out.append(value)
        elif expected == "uuid" and isinstance(value, str):
            try:
                out.append(uuid.UUID(value))
            except ValueError:
                raise invalid_cursor() from None
        else:
            raise invalid_cursor()
    return out
