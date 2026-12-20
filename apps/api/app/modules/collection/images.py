"""수집 이미지 판별·디코드·보기용 파생본 (T11, docs/api/contract.md 5.5.2절 "검증이 하는 일").

순수 함수: 바이트 → 판별 결과 또는 `Rejection`. Storage·DB를 모른다. 같은 바이트면 같은 결과다.

- 형식은 **매직 바이트**로만 정한다(Content-Type·확장자는 보지 않는다).
  Pillow는 판별한 형식의 디코더만 쓰게 한다
- 픽셀 상한은 디코드 전에 헤더 크기로 먼저 본다(압축 폭탄)
- 디코드는 프로세스 전체에서 한 번에 하나(메모리 상한, claude-main 확인)
- 파생본: 긴 변 최대 4096px로 축소 → 회전 적용 → RGB(투명은 흰 배경) → JPEG 품질 85.
  RGB ICC 프로필만 남기고 EXIF·XMP·GPS는 넣지 않는다
- 원본은 이 모듈이 바꾸지 않는다(받은 그대로 보관, 2026-12-14 사용자 결정)
"""

import hashlib
import io
import struct
import threading
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal

import pillow_heif  # pyright: ignore[reportMissingTypeStubs]
from PIL import Image, ImageOps

pillow_heif.register_heif_opener()  # pyright: ignore[reportUnknownMemberType]

ImageFormat = Literal["JPEG", "PNG", "WEBP", "HEIC"]
RejectionKind = Literal[
    "file_too_large", "too_many_pixels", "unsupported_format", "animated", "undecodable"
]

# 15MiB = 15,728,640 (사용자 결정, 버킷 file_size_limit과 같은 값)
MAX_BYTES = 15 * 1024 * 1024
MAX_PIXELS = 50_000_000
DISPLAY_MAX_SIDE = 4096
DISPLAY_QUALITY = 85

# Pillow 자체 폭탄 검사는 끈다. 그 검사는 상한 ~ 2배 사이를 경고(DecompressionBombWarning)로만
# 알려서, 경고를 오류로 바꾸는 실행에서는 500이 되고 기본 실행에서는 그냥 지나간다.
# 대신 아래 _decode가
# 디코드(load) 전에 헤더 크기로 MAX_PIXELS를 직접 검사한다. 이 프로세스에서 Pillow는 이 모듈만 쓴다
Image.MAX_IMAGE_PIXELS = None

_HEIC_BRANDS = frozenset({b"heic", b"heix", b"heim", b"heis"})
_PILLOW_FORMAT: dict[ImageFormat, str] = {
    "JPEG": "JPEG",
    "PNG": "PNG",
    "WEBP": "WEBP",
    "HEIC": "HEIF",
}
_DECODE_LOCK = threading.Lock()
# 디코드 차례를 기다리는 상한. 웹 프록시의 응답 헤더 대기(15초) 안에 503을 돌려준다(리뷰 S3-2)
DECODE_WAIT_SECONDS = 10.0
# 디코더가 깨진 입력에 던지는 예외. 그 밖의 예외(메모리 부족 등)는 500으로 드러나게 둔다
DECODE_ERRORS = (OSError, ValueError, SyntaxError, EOFError, struct.error, IndexError)


class Busy(Exception):
    """디코드 차례를 `DECODE_WAIT_SECONDS` 안에 얻지 못했다 → 503 VERIFY_BUSY."""


class Rejection(Exception):
    def __init__(self, kind: RejectionKind) -> None:
        super().__init__(kind)
        self.kind: RejectionKind = kind


@contextmanager
def decode_turn() -> Generator[None]:
    """프로세스 전체에서 디코드 차례 하나(verify·가리기 공통, T12). 못 얻으면 `Busy`."""
    if not _DECODE_LOCK.acquire(timeout=DECODE_WAIT_SECONDS):
        raise Busy
    try:
        yield
    finally:
        _DECODE_LOCK.release()


@dataclass(frozen=True)
class Inspected:
    format: ImageFormat
    byte_size: int
    sha256: str
    width: int  # 회전 적용 뒤
    height: int
    display_jpeg: bytes


def sniff(data: bytes) -> ImageFormat | None:
    """매직 바이트로 형식을 정한다. 허용 밖이면 None."""
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    if _is_heic(data):
        return "HEIC"
    return None


def _is_heic(data: bytes) -> bool:
    """ISO BMFF 첫 박스가 ftyp이고 major·compatible brand에 HEVC 이미지 brand가 있다."""
    if len(data) < 16 or data[4:8] != b"ftyp":
        return False
    size = int.from_bytes(data[:4], "big")
    if size < 16 or size > len(data) or size % 4:
        return False
    brands = {data[8:12]} | {data[i : i + 4] for i in range(16, size, 4)}
    return bool(brands & _HEIC_BRANDS)


def inspect(data: bytes) -> Inspected:
    """원본 바이트를 검사하고 보기용 파생본을 만든다. 거부면 `Rejection`."""
    if not 1 <= len(data) <= MAX_BYTES:
        raise Rejection("file_too_large" if data else "undecodable")
    fmt = sniff(data)
    if fmt is None:
        raise Rejection("unsupported_format")
    with decode_turn():
        width, height, display = _decode(data, fmt)
    return Inspected(
        format=fmt,
        byte_size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        width=width,
        height=height,
        display_jpeg=display,
    )


def _decode(data: bytes, fmt: ImageFormat) -> tuple[int, int, bytes]:
    try:
        image = Image.open(io.BytesIO(data), formats=[_PILLOW_FORMAT[fmt]])
    except Image.DecompressionBombError:
        raise Rejection("too_many_pixels") from None
    except DECODE_ERRORS:
        raise Rejection("undecodable") from None
    with image:
        if image.width * image.height > MAX_PIXELS:
            raise Rejection("too_many_pixels")
        # 움직이는 PNG(APNG)·WebP만 거부한다. JPEG의 MPF 보조 이미지(카메라 미리보기·게인맵)와
        # HEIC의 여러 이미지(연사 등)는 주 이미지만 쓴다(T11 리뷰 S2-1)
        if fmt in ("PNG", "WEBP") and getattr(image, "n_frames", 1) > 1:
            raise Rejection("animated")
        try:
            return _display(image)
        except Image.DecompressionBombError:
            raise Rejection("too_many_pixels") from None
        except DECODE_ERRORS:
            raise Rejection("undecodable") from None


def _display(image: Image.Image) -> tuple[int, int, bytes]:
    """주 이미지 전체를 디코드하고(잘림·깨짐 확인) 보기용 JPEG를 만든다.

    메모리(T11 리뷰 S3-2): 큰 사본을 만들지 않게 **먼저 줄이고** 회전·색 변환은 작은 이미지에 한다.
    JPEG는 DCT 축소 디코드(draft)를 쓸 수 있다 — 데이터는 끝까지 읽으므로
    잘림은 그대로 잡힌다.
    """
    width, height = image.size
    icc = rgb_icc(image.info.get("icc_profile"))
    if image.mode == "P":
        image = image.convert("RGBA" if "transparency" in image.info else "RGB")
    if max(image.size) > DISPLAY_MAX_SIDE:
        # JPEG는 1/2·1/4·1/8 축소 디코드(긴 변이 4096 이상으로 남는 만큼만)
        image.draft(None, (DISPLAY_MAX_SIDE, DISPLAY_MAX_SIDE))
        image.thumbnail(
            (DISPLAY_MAX_SIDE, DISPLAY_MAX_SIDE), Image.Resampling.LANCZOS, reducing_gap=None
        )
    else:
        image.load()
    before = image.size
    oriented = ImageOps.exif_transpose(image)  # HEIC는 디코더가 이미 회전을 적용했다
    if before[0] != before[1] and oriented.size == (before[1], before[0]):
        width, height = height, width
    rgb = _to_rgb(oriented)
    # 새 이미지에 픽셀만 옮겨 원본의 info(EXIF·XMP·GPS 등)를 끊는다
    clean = Image.new("RGB", rgb.size)
    clean.paste(rgb)
    out = io.BytesIO()
    options: dict[str, object] = {"quality": DISPLAY_QUALITY, "optimize": True}
    if icc is not None:
        options["icc_profile"] = icc
    clean.save(out, format="JPEG", **options)
    return width, height, out.getvalue()


def rgb_icc(icc: object) -> bytes | None:
    """RGB 색공간 ICC만 파생본에 붙인다. CMYK·GRAY 프로필은 RGB 픽셀과 맞지 않는다(리뷰 S3-3)."""
    if isinstance(icc, bytes) and len(icc) >= 20 and icc[16:20] == b"RGB ":
        return icc
    return None


def _to_8bit(value: float) -> float:
    return value / 256


def _to_rgb(image: Image.Image) -> Image.Image:
    if image.mode in ("RGBA", "LA", "RGBa", "La", "PA"):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    if image.mode in ("I;16", "I;16B", "I;16L", "I"):
        # 16비트 회색조: 0~65535 → 0~255
        scaled = image.convert("I").point(_to_8bit)  # pyright: ignore[reportUnknownMemberType]
        return scaled.convert("L").convert("RGB")
    return image.convert("RGB")
