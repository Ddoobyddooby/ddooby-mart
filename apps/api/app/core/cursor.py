"""목록 커서 인코딩 (docs/api/contract.md 4절, T06 리뷰 2차).

커서 = base64url(JSON {"k": <목록 종류>, "v": [발급 시점의 정렬 키..., id]}), 패딩 없음.
- 표준 keyset: 마지막 행의 정렬 키를 발급 시점 값 그대로 담는다. 그 행의 이름이 나중에 바뀌거나 행이
  없어져도 경계는 그대로라 바뀌지 않은 행을 건너뛰지 않는다(T06 리뷰 2차 S2-R1)
- 길이 상한 CURSOR_MAX(2048자, T07에서 1024 → 2048). 계산은 contract.md 4절:
  API 규칙을 통과한 상품 이름(200자, 4바이트 문자)이면 최악 약 1160자,
  DB 직접 입력 제어 문자 이름이면 약 1690자다
- 불투명 값이다. 클라이언트는 받은 그대로 넘긴다
- 서명하지 않는다: 값을 바꿔도 "어디서부터 보여 줄지"만 달라지고, 필터·권한(활성만 등)은 서버가 매번
  다시 적용하므로 볼 수 없는 행이 드러나지 않는다.
  커서로 DB 행을 조회하지 않으므로 id 존재 여부도 드러나지 않는다
- 상한 초과, 종류(`k`)·개수·타입 불일치, NUL·짝 없는 서로게이트, 범위 밖 정렬 순서는
  400 `BAD_REQUEST`
"""

import base64
import binascii
import json
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal, cast

from app.core.errors import AppError
from app.core.fields import SORT_ORDER_MAX

CURSOR_MAX = 2048
STR_MAX = 300  # 정렬 키 문자열 최대(상품 이름 200자, DB 정규형 제약으로 보장) + 여유
SEQ_MAX = 2**63 - 1  # bigint identity(T19 검수 이력 seq)

KeyType = Literal["str", "sort_order", "uuid", "timestamp", "timestamp_or_null", "seq"]

_INVALID_MESSAGE = "잘못된 커서입니다."


def invalid_cursor() -> AppError:
    return AppError(400, "BAD_REQUEST", _INVALID_MESSAGE)


def _encode(value: object) -> object:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        # 시각 키(T08): 시간대가 있는 ISO 8601. 마이크로초까지 그대로 둔다
        # (같은 시각의 순서는 id가 정한다)
        return value.astimezone(UTC).isoformat()
    return value


def encode_cursor(kind: str, values: Sequence[object]) -> str:
    payload = [_encode(v) for v in values]
    raw = json.dumps({"k": kind, "v": payload}, ensure_ascii=False, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).rstrip(b"=").decode()


def _check(value: object, expected: KeyType) -> object:
    if expected == "str" and isinstance(value, str):
        # NUL과 짝 없는 서로게이트(U+D800~DFFF)는 DB로 보낼 수 없어 500이 된다(T06 리뷰 RR2-1)
        if len(value) <= STR_MAX and not any(
            ch == "\x00" or "\ud800" <= ch <= "\udfff" for ch in value
        ):
            return value
    elif expected == "sort_order" and isinstance(value, int) and not isinstance(value, bool):
        if 0 <= value <= SORT_ORDER_MAX:
            return value
    elif expected == "seq" and isinstance(value, int) and not isinstance(value, bool):
        if 0 <= value <= SEQ_MAX:
            return value
    elif expected == "uuid" and isinstance(value, str):
        try:
            return uuid.UUID(value)
        except ValueError:
            pass
    elif expected == "timestamp_or_null" and value is None:
        return None
    elif (
        expected in ("timestamp", "timestamp_or_null")
        and isinstance(value, str)
        and len(value) <= 40
    ):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            pass
        else:
            if parsed.tzinfo is not None:
                return parsed
    raise invalid_cursor()


def decode_cursor(cursor: str, kind: str, types: Sequence[KeyType]) -> list[object]:
    if len(cursor) > CURSOR_MAX:
        raise invalid_cursor()
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data: object = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, binascii.Error, UnicodeError):
        raise invalid_cursor() from None
    if not isinstance(data, dict):
        raise invalid_cursor()
    fields = cast(dict[str, object], data)
    values = fields.get("v")
    if set(fields) != {"k", "v"} or fields["k"] != kind or not isinstance(values, list):
        raise invalid_cursor()
    items = cast(list[object], values)
    if len(items) != len(types):
        raise invalid_cursor()
    return [_check(value, expected) for value, expected in zip(items, types, strict=True)]
