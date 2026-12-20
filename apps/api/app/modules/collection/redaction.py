"""가린 본 만들기와 JPEG 구조 확인 (T12, docs/api/contract.md 5.6절).

순수 함수: Storage·DB를 모른다.

- 좌표는 보기용 파생본(display, 회전 적용) 기준 0~1 정규화. 픽셀로 **바깥쪽 반올림**한다
  (x0·y0 floor, x1·y1 ceil, 이미지 경계로 자름). 계산은 받은 double 값 그대로의 정확한 유리수로
  해서 부동소수 오차로 덮는 범위가 줄지 않는다
- 검은 칠은 JPEG 인코드 **전에** 한다. 상자 안 원래 픽셀은 결과 어디에도 남지 않는다
- 결과 JPEG: 품질 85, 4:4:4(크로마 서브샘플링 없음 — 상자 가장자리 번짐을 줄인다,
  claude-main 결정 B). **ICC 프로필을 넣지 않는다**: display에 원본 유래 RGB ICC가 있으면 sRGB로
  색 변환한 뒤 프로필 없이 저장한다(ICC 안의 임의 바이트가 가린 본에 남지 않게, T12 리뷰 S1-1).
  EXIF·XMP·GPS·COM도 없다
- `parse_jpeg`: 외부 전송 직전 바이트 확인. 서버 인코더가 쓰는 모양만 허용(T12 리뷰 S2-2)
- `strip_for_ai`: 확인을 통과한 바이트에서 ICC(APP2)를 무손실로 뺀다(T11 display의 원본 유래 ICC)
"""

import hashlib
import io
import math
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

from PIL import Image, ImageCms, ImageFile

from app.modules.collection import images

REDACTED_QUALITY = 85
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
    if icc is not None:
        rgb = _to_srgb(rgb, icc)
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
    clean.save(out, format="JPEG", **options)  # ICC·EXIF 없음
    data = out.getvalue()
    return Rendered(data, hashlib.sha256(data).hexdigest())


_SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]


def _to_srgb(image: Image.Image, icc: bytes) -> Image.Image:
    """원본 유래 RGB ICC 기준 픽셀을 sRGB로 바꾼다.

    프로필을 읽지 못하면 픽셀 그대로 둔다(색만 조금 달라진다 — 개인정보와 무관). 프로필 바이트는
    어느 경우에도 결과에 넣지 않는다.
    """
    try:
        converted = ImageCms.profileToProfile(  # pyright: ignore[reportUnknownMemberType]
            image, ImageCms.ImageCmsProfile(io.BytesIO(icc)), _SRGB, outputMode="RGB"
        )
    except (ImageCms.PyCMSError, OSError, ValueError, TypeError):
        return image
    return converted if isinstance(converted, Image.Image) else image


# ───────────────────────────── JPEG 구조 확인 ─────────────────────────────

JpegProblem = Literal["not_jpeg", "metadata_present"]

_SOF = frozenset({0xC0, 0xC1, 0xC2})  # baseline·extended·progressive 허프만(8비트)
_DHT, _DQT, _DRI, _SOS, _EOI, _APP0, _APP2, _COM = 0xC4, 0xDB, 0xDD, 0xDA, 0xD9, 0xE0, 0xE2, 0xFE
_JFIF = b"JFIF\x00"
_ICC = b"ICC_PROFILE\x00"


class _Bad(Exception):
    def __init__(self, problem: JpegProblem) -> None:
        super().__init__(problem)
        self.problem: JpegProblem = problem


@dataclass(frozen=True)
class JpegInfo:
    width: int
    height: int
    # 외부 전송용으로 남길 바이트 구간(SOI·EOI 제외, ICC APP2 제외)
    kept: tuple[tuple[int, int], ...]


def parse_jpeg(data: bytes) -> JpegInfo | JpegProblem:
    """서버 인코더(Pillow)가 쓰는 모양의 JPEG 하나이면 `JpegInfo`, 아니면 문제 종류.

    허용(T12 리뷰 S2-2·S3-1 — 마커 이름만이 아니라 내용·길이까지 본다):
    - SOI로 시작, EOI로 끝(뒤에 바이트 없음)
    - APP0: 첫 SOF 앞에 한 번, JFIF 정확히 16바이트(썸네일 0x0)
    - APP2: 첫 SOS 앞, ICC_PROFILE 조각. 순번 1..n이 한 번씩,
      이어 붙인 크기 = 프로필 머리의 선언 크기, 서명 `acsp`
    - DQT·DHT: 표 길이의 합 = 세그먼트 길이. DRI: 길이 4
    - SOF0~2: 정확히 한 번, SOS 앞. 8비트, 크기 > 0, 성분 1·3개, 길이 일치
    - SOS: SOF 뒤, 길이 일치, 엔트로피 데이터가 있다. 스캔 사이에는 DHT·DQT·DRI·SOS만
    그 밖의 APPn(EXIF·XMP·IPTC 등)·COM은 `metadata_present`, 나머지 어긋남은 `not_jpeg`.
    """
    try:
        return _parse(data)
    except _Bad as bad:
        return bad.problem


def check_jpeg(data: bytes) -> JpegProblem | None:
    parsed = parse_jpeg(data)
    return None if isinstance(parsed, JpegInfo) else parsed


def strip_for_ai(data: bytes, info: JpegInfo) -> bytes:
    """`parse_jpeg`를 통과한 바이트에서 ICC(APP2)를 뺀 JPEG. 영상 데이터는 그대로(무손실)."""
    return b"\xff\xd8" + b"".join(data[a:b] for a, b in info.kept) + b"\xff\xd9"


def _parse(data: bytes) -> JpegInfo:
    if not data.startswith(b"\xff\xd8"):
        raise _Bad("not_jpeg")
    size, pos = len(data), 2
    kept: list[tuple[int, int]] = []
    icc: dict[int, bytes] = {}
    icc_count: int | None = None
    frame: _Frame | None = None
    scanned_ids: set[int] = set()
    entropy_bytes = 0  # 채움(FF FF…)·RST를 뺀 실제 엔트로피 데이터 바이트 수(FF 00은 1바이트)
    seen_app0 = scanned = False
    while True:
        if pos + 2 > size or data[pos] != 0xFF:
            raise _Bad("not_jpeg")
        start, marker = pos, data[pos + 1]
        pos += 2
        if marker == _EOI:
            if not scanned or pos != size:
                raise _Bad("not_jpeg")
            if icc and (icc_count is None or set(icc) != set(range(1, icc_count + 1))):
                raise _Bad("metadata_present")
            if icc:
                _check_icc(b"".join(icc[i] for i in sorted(icc)))
            if frame is None or scanned_ids != set(frame.ids):
                raise _Bad("not_jpeg")  # 스캔되지 않은 성분 = 그 성분 영상 없음
            if entropy_bytes * 8 < frame.min_bits():
                raise _Bad("not_jpeg")  # 블록마다 필요한 최소 비트도 없다 = 영상 데이터 없음
            return JpegInfo(frame.width, frame.height, tuple(kept))
        if (0xE0 <= marker <= 0xEF or marker == _COM) and (marker not in (_APP0, _APP2) or scanned):
            raise _Bad("metadata_present")
        if pos + 2 > size:
            raise _Bad("not_jpeg")
        length = int.from_bytes(data[pos : pos + 2], "big")
        if length < 2 or pos + length > size:
            raise _Bad("not_jpeg")
        payload = data[pos + 2 : pos + length]
        pos += length
        if marker == _APP0:
            if seen_app0 or frame is not None or not _jfif_ok(payload):
                raise _Bad("metadata_present")
            seen_app0 = True
        elif marker == _APP2:
            if not payload.startswith(_ICC) or len(payload) < len(_ICC) + 3:
                raise _Bad("metadata_present")
            seq, count = payload[len(_ICC)], payload[len(_ICC) + 1]
            if seq == 0 or seq > count or seq in icc or icc_count not in (None, count):
                raise _Bad("metadata_present")
            icc[seq], icc_count = payload[len(_ICC) + 2 :], count
            continue  # 외부 전송본에서 뺀다
        elif marker == _DQT:
            _check_dqt(payload)
        elif marker == _DHT:
            _check_dht(payload)
        elif marker == _DRI:
            if len(payload) != 2:
                raise _Bad("not_jpeg")
        elif marker in _SOF:
            if frame is not None or scanned:
                raise _Bad("not_jpeg")
            frame = _check_sof(payload, marker)
        elif marker == _SOS:
            if frame is None:
                raise _Bad("not_jpeg")
            components = payload[0] if payload else 0
            if not 1 <= components <= len(frame.ids) or len(payload) != 1 + 2 * components + 3:
                raise _Bad("not_jpeg")
            ids = {payload[1 + 2 * i] for i in range(components)}
            if len(ids) != components or not ids <= set(frame.ids):
                raise _Bad("not_jpeg")
            scanned_ids |= ids
            end, count = _skip_entropy(data, pos)
            if end < 0 or count == 0:  # 영상 데이터 없음(채움·RST만인 스캔 포함)
                raise _Bad("not_jpeg")
            entropy_bytes += count
            kept.append((start, end))
            pos, scanned = end, True
            continue
        else:
            raise _Bad("not_jpeg")
        kept.append((start, pos))


def _jfif_ok(payload: bytes) -> bool:
    # JFIF\0 + 버전 2 + 단위 1 + 밀도 4 + 썸네일 크기 2(0x0) = 14바이트(세그먼트 길이 16)
    return len(payload) == 14 and payload.startswith(_JFIF) and payload[12:14] == b"\x00\x00"


def _check_icc(profile: bytes) -> None:
    if (
        len(profile) < 128
        or int.from_bytes(profile[:4], "big") != len(profile)
        or profile[36:40] != b"acsp"
    ):
        raise _Bad("metadata_present")


def _check_dqt(payload: bytes) -> None:
    i = 0
    while i < len(payload):
        precision, table = payload[i] >> 4, payload[i] & 0x0F
        if precision > 1 or table > 3:
            raise _Bad("not_jpeg")
        i += 1 + 64 * (precision + 1)
    if i != len(payload) or not payload:
        raise _Bad("not_jpeg")


def _check_dht(payload: bytes) -> None:
    i = 0
    while i < len(payload):
        kind, table = payload[i] >> 4, payload[i] & 0x0F
        if kind > 1 or table > 3 or i + 17 > len(payload):
            raise _Bad("not_jpeg")
        count = sum(payload[i + 1 : i + 17])
        if count > 256:
            raise _Bad("not_jpeg")
        i += 17 + count
    if i != len(payload) or not payload:
        raise _Bad("not_jpeg")


@dataclass(frozen=True)
class _Frame:
    width: int
    height: int
    progressive: bool
    ids: tuple[int, ...]
    sampling: tuple[tuple[int, int], ...]  # 성분별 (H, V)

    def min_bits(self) -> int:
        """유효한 엔트로피 데이터의 하한(비트).

        허프만 부호는 1비트 이상이다. 순차(baseline·extended)는 블록마다 DC 부호 + AC(EOB) 부호가
        있어 2비트 이상, progressive는 DC 첫 스캔만으로도 블록마다 1비트 이상이다. 블록 수는
        MCU 채움 없이 센다(하한이라 작게 잡는다). T12 재리뷰 1 S2-2: 채움·RST·한두 바이트만 있는
        스캔을 Pillow가 회색 영상으로 복구해 크기 대조를 통과하던 것을 막는다.
        """
        h_max = max(h for h, _ in self.sampling)
        v_max = max(v for _, v in self.sampling)
        blocks = sum(
            math.ceil(math.ceil(self.width * h / h_max) / 8)
            * math.ceil(math.ceil(self.height * v / v_max) / 8)
            for h, v in self.sampling
        )
        return blocks * (1 if self.progressive else 2)


def _check_sof(payload: bytes, marker: int) -> _Frame:
    if len(payload) < 6:
        raise _Bad("not_jpeg")
    precision = payload[0]
    height = int.from_bytes(payload[1:3], "big")
    width = int.from_bytes(payload[3:5], "big")
    components = payload[5]
    if (
        precision != 8
        or width == 0
        or height == 0
        or components not in (1, 3)
        or len(payload) != 6 + 3 * components
    ):
        raise _Bad("not_jpeg")
    specs = [payload[6 + 3 * i : 9 + 3 * i] for i in range(components)]
    ids = tuple(spec[0] for spec in specs)
    sampling = tuple((spec[1] >> 4, spec[1] & 0x0F) for spec in specs)
    if len(set(ids)) != components or any(not (1 <= h <= 4 and 1 <= v <= 4) for h, v in sampling):
        raise _Bad("not_jpeg")
    return _Frame(width, height, marker == 0xC2, ids, sampling)


def _skip_entropy(data: bytes, pos: int) -> tuple[int, int]:
    """(엔트로피 데이터 끝 = 다음 마커의 FF 위치, 실제 데이터 바이트 수). 끝이 없으면 (-1, 0).

    데이터 바이트 = FF가 아닌 바이트 + 바이트 채움 `FF 00`(데이터 FF 하나). 채움 `FF`·RST는 세지
    않는다.
    """
    size, count = len(data), 0
    while True:
        found = data.find(b"\xff", pos)
        if found < 0 or found + 1 >= size:
            return -1, 0
        count += found - pos
        following = data[found + 1]
        if following == 0x00:  # 바이트 채움 = 데이터 FF
            count += 1
            pos = found + 2
        elif 0xD0 <= following <= 0xD7:  # RST
            pos = found + 2
        elif following == 0xFF:  # 채움 바이트
            pos = found + 1
        else:
            return found, count


def decoded_size(data: bytes) -> tuple[int, int] | None:
    """실제로 끝까지 디코드한 크기. 디코드 실패면 None. 디코드 차례는 부르는 쪽이 잡는다."""
    if ImageFile.LOAD_TRUNCATED_IMAGES:  # 잘린 영상을 회색으로 채워 받는 설정이면 믿지 않는다
        return None
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG"]) as image:
            image.load()
            return image.size
    except images.DECODE_ERRORS:
        return None
