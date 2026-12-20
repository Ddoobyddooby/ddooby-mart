"""가린 본 만들기와 JPEG 구조 확인 (T12, docs/api/contract.md 5.6절).

순수 함수: Storage·DB를 모른다.

- 좌표는 보기용 파생본(display, 회전 적용) 기준 0~1 정규화. 픽셀로 **바깥쪽 반올림**한다
  (x0·y0 floor, x1·y1 ceil, 이미지 경계로 자름). 계산은 받은 double 값 그대로의 정확한 유리수로
  해서 부동소수 오차로 덮는 범위가 줄지 않는다
- 검은 칠은 JPEG 인코드 **전에** 한다. 상자 안 원래 픽셀은 결과 어디에도 남지 않는다
- 결과 JPEG: 품질 85, 4:4:4(크로마 서브샘플링 없음 — 상자 가장자리 번짐을 줄인다,
  claude-main 결정 B),
  RGB ICC 프로필만 남기고 EXIF·XMP·GPS·COM 없음
- `check_jpeg`: 외부 전송 직전 바이트 확인. JFIF(APP0)·ICC(APP2)와 이미지 구조 마커만 허용
"""

import hashlib
import io
import math
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

from PIL import Image

from app.modules.collection import images

REDACTED_QUALITY = 85
# 합이 1을 이만큼 넘는 것까지 받고 경계로 자른다(x=0.7, width=0.3 같은 부동소수 합)
BOUND_EPSILON = 1e-9
MAX_BOXES = 50


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class Rendered:
    jpeg: bytes
    sha256: str


class SourceInvalid(Exception):
    """display 바이트를 가린 본의 원천으로 쓸 수 없다(서버가 만든 사본이 깨짐)."""


def pixel_rect(box: Box, width: int, height: int) -> tuple[int, int, int, int]:
    """(x0, y0, x1, y1), x1·y1은 끝을 포함하지 않는다. 바깥쪽 반올림, 경계로 자름, 최소 1픽셀."""
    x, y = Fraction(box.x), Fraction(box.y)
    x0 = max(0, math.floor(x * width))
    y0 = max(0, math.floor(y * height))
    x1 = min(width, math.ceil((x + Fraction(box.width)) * width))
    y1 = min(height, math.ceil((y + Fraction(box.height)) * height))
    # 검증된 상자(x < 1, width > 0)면 항상 1픽셀 이상이다. 그래도 덮는 범위가 0이 되지 않게
    x0, y0 = min(x0, width - 1), min(y0, height - 1)
    return x0, y0, max(x1, x0 + 1), max(y1, y0 + 1)


def render(display: bytes, boxes: Sequence[Box]) -> Rendered:
    """display JPEG에 상자를 검게 칠한 새 JPEG.

    디코드 차례는 부르는 쪽이 잡는다(`images.decode_turn`).
    """
    if not display.startswith(b"\xff\xd8\xff") or len(display) > images.MAX_BYTES:
        raise SourceInvalid
    try:
        source = Image.open(io.BytesIO(display), formats=["JPEG"])
    except images.DECODE_ERRORS:
        raise SourceInvalid from None
    with source:
        if source.width * source.height > images.MAX_PIXELS:
            raise SourceInvalid
        icc = images.rgb_icc(source.info.get("icc_profile"))
        try:
            rgb = source.convert("RGB")
        except images.DECODE_ERRORS:
            raise SourceInvalid from None
    # 새 이미지에 픽셀만 옮겨 info(EXIF 등)를 끊는다
    clean = Image.new("RGB", rgb.size)
    clean.paste(rgb)
    for box in boxes:
        clean.paste((0, 0, 0), pixel_rect(box, clean.width, clean.height))
    out = io.BytesIO()
    options: dict[str, object] = {
        "quality": REDACTED_QUALITY,
        "subsampling": 0,
        "optimize": True,
    }
    if icc is not None:
        options["icc_profile"] = icc
    clean.save(out, format="JPEG", **options)
    data = out.getvalue()
    return Rendered(data, hashlib.sha256(data).hexdigest())


# ───────────────────────────── JPEG 구조 확인 ─────────────────────────────

JpegProblem = Literal["not_jpeg", "metadata_present"]

_SOF = frozenset({0xC0, 0xC1, 0xC2})  # baseline·extended·progressive 허프만
_STRUCTURE = _SOF | {0xC4, 0xDB, 0xDD}  # DHT·DQT·DRI
_JFIF = b"JFIF\x00"
_ICC = b"ICC_PROFILE\x00"


def check_jpeg(data: bytes) -> JpegProblem | None:
    """허용한 마커만 있는 하나의 JPEG이면 None.

    허용: SOI, APP0(JFIF), APP2(ICC_PROFILE), DQT·DHT·SOF0~2·DRI,
    SOS(+엔트로피 데이터·RST), EOI.
    그 밖의 APPn(EXIF·XMP·IPTC 등)·COM은 `metadata_present`.
    구조가 깨졌거나 EOI 뒤에 바이트가 있으면
    `not_jpeg`(덧붙인 데이터에 무엇이 들었는지 모른다 — fail-closed).
    """
    if not data.startswith(b"\xff\xd8"):
        return "not_jpeg"
    pos, size, scanned = 2, len(data), False
    while True:
        if pos >= size or data[pos] != 0xFF:
            return "not_jpeg"
        while pos < size and data[pos] == 0xFF:  # 채움 바이트
            pos += 1
        if pos >= size:
            return "not_jpeg"
        marker = data[pos]
        pos += 1
        if marker == 0xD9:  # EOI
            return None if scanned and pos == size else "not_jpeg"
        if pos + 2 > size:
            return "not_jpeg"
        length = int.from_bytes(data[pos : pos + 2], "big")
        if length < 2 or pos + length > size:
            return "not_jpeg"
        payload = data[pos + 2 : pos + length]
        if marker == 0xE0:
            if not payload.startswith(_JFIF):
                return "metadata_present"
        elif marker == 0xE2:
            if not payload.startswith(_ICC):
                return "metadata_present"
        elif 0xE1 <= marker <= 0xEF or marker == 0xFE:
            return "metadata_present"
        elif marker not in _STRUCTURE and marker != 0xDA:
            return "not_jpeg"
        pos += length
        if marker == 0xDA:  # SOS: 엔트로피 데이터는 다음 마커(FF + 0이 아니고 RST가 아닌 값)까지
            scanned = True
            pos = _skip_entropy(data, pos)
            if pos < 0:
                return "not_jpeg"


def _skip_entropy(data: bytes, pos: int) -> int:
    size = len(data)
    while True:
        pos = data.find(b"\xff", pos)
        if pos < 0 or pos + 1 >= size:
            return -1
        following = data[pos + 1]
        if following == 0x00 or 0xD0 <= following <= 0xD7:  # 바이트 채움 · RST
            pos += 2
            continue
        if following == 0xFF:  # 채움 바이트: 다음 마커 앞
            pos += 1
            continue
        return pos
