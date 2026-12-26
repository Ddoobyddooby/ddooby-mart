"""로그인 시도 제한 요청·응답 (T05-F, docs/api/contract.md 5.21절). 422에 입력값을 싣지 않는다."""

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, IPvAnyAddress, StringConstraints

Purpose = Literal["PASSWORD", "TOTP"]


def _text_only(value: object) -> object:
    # IPvAnyAddress는 정수·불리언도 주소로 바꾼다(1 → 0.0.0.1). JSON 문자열만 받는다
    if not isinstance(value, str):
        raise ValueError("문자열이어야 합니다")
    return value


ClientIP = Annotated[IPvAnyAddress, BeforeValidator(_text_only)]


class LoginAttemptIn(BaseModel):
    purpose: Purpose
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=320)]
    # 필수(null 허용): 빠뜨린 호출을 "위치 모름"으로 받아 주지 않는다
    client_ip: ClientIP | None


class LoginAttemptAllowed(BaseModel):
    allowed: Literal[True] = True
    attempt_id: uuid.UUID


class LoginAttemptBlocked(BaseModel):
    allowed: Literal[False] = False
    retry_after_seconds: int
