"""가린 본 만들기·JPEG 구조 확인 순수 함수 (T12, docs/api/contract.md 5.6절). DB·Storage 없음.

허용 오차(contract 5.6.7, 2026-12-20 실측): JPEG 품질 85·4:4:4로 다시 인코드하면
상자 가장자리에 이웃 블록 색이 번진다. 잡음 최악 입력 200회에서 상자 전체 최대 채널 값 29,
가장자리에서 8px 안쪽은 0.
테스트 기준은 상자 전체 ≤ 48, 8px 안쪽 ≤ 4.
"""

import io
import random
import struct
from collections.abc import Callable

import pytest
from PIL import Image, ImageCms

from app.modules.collection import images
from app.modules.collection.redaction import (
    Box,
    SourceInvalid,
    check_jpeg,
    pixel_rect,
    render,
)

EDGE_TOLERANCE = 48
INNER_TOLERANCE = 4
INSET = 8


def display_of(image: Image.Image) -> bytes:
    """verify가 만드는 것과 같은 보기용 파생본."""
    out = io.BytesIO()
    image.save(out, "PNG")
    return images.inspect(out.getvalue()).display_jpeg


def noise(width: int, height: int) -> Image.Image:
    return Image.effect_noise((width, height), 120).convert("RGB")


def decoded(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


def max_channel(image: Image.Image, rect: tuple[int, int, int, int]) -> int:
    return max(max(px) for px in image.crop(rect).get_flattened_data())  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType, reportArgumentType]


def assert_covered(image: Image.Image, rect: tuple[int, int, int, int]) -> None:
    x0, y0, x1, y1 = rect
    assert max_channel(image, rect) <= EDGE_TOLERANCE
    if x1 - x0 > 2 * INSET and y1 - y0 > 2 * INSET:
        inner = (x0 + INSET, y0 + INSET, x1 - INSET, y1 - INSET)
        assert max_channel(image, inner) <= INNER_TOLERANCE


# ───────────────────────────── 픽셀 사각형 ─────────────────────────────


def test_pixel_rect_rounds_outward() -> None:
    # 2진수로 정확한 값이면 그대로
    assert pixel_rect(Box(0.125, 0.125, 0.25, 0.25), 1000, 1000) == (125, 125, 375, 375)
    # double 0.1·0.2의 정확한 값은 10진수보다 살짝 커서 끝이 1픽셀 바깥(301)
    assert pixel_rect(Box(0.1, 0.1, 0.2, 0.2), 1000, 1000) == (100, 100, 301, 301)
    # 7px 폭에서 0.5 → 3.5(floor 3), 0.75 → 5.25(ceil 6)
    assert pixel_rect(Box(0.5, 0.5, 0.25, 0.25), 7, 7) == (3, 3, 6, 6)


def test_pixel_rect_uses_exact_value_of_double() -> None:
    """0.009 * 1000은 부동소수로 9.0이지만 double 0.009의 정확한 값은 8.999…다.
    부동소수 곱으로 floor하면 덮는 범위가 1픽셀 줄어든다 — 정확한 값으로 바깥쪽(8)을 쓴다."""
    assert 0.009 * 1000 == 9.0
    x0, _, _, _ = pixel_rect(Box(0.009, 0.0, 0.1, 0.1), 1000, 1000)
    assert x0 == 8
    # 반대쪽: double 0.001은 0.001보다 살짝 크다 → ceil이 2(바깥쪽)
    _, _, x1, _ = pixel_rect(Box(0.0, 0.0, 0.001, 0.5), 1000, 10)
    assert x1 == 2


def test_pixel_rect_clamps_to_image_and_keeps_one_pixel() -> None:
    # 부동소수 합이 1을 살짝 넘는 상자는 경계로 자른다(double 0.7은 0.7보다 살짝 작아 시작이 6)
    assert pixel_rect(Box(0.7, 0.0, 0.3000000001, 1.0), 10, 10) == (6, 0, 10, 10)
    # 아주 작은 상자도 1픽셀은 덮는다
    assert pixel_rect(Box(0.5, 0.5, 1e-12, 1e-12), 10, 10) == (5, 5, 6, 6)
    # 오른쪽 아래 끝의 작은 상자
    assert pixel_rect(Box(0.999999, 0.999999, 0.000001, 0.000001), 10, 10) == (9, 9, 10, 10)


# ───────────────────────────── 가린 본 ─────────────────────────────


def test_boxes_are_black_within_tolerance_on_noise() -> None:
    rng = random.Random(20261220)
    for _ in range(40):
        w, h = rng.randint(40, 700), rng.randint(40, 700)
        source = display_of(noise(w, h))
        boxes: list[Box] = []
        for _ in range(4):
            x, y = rng.random() * 0.95, rng.random() * 0.95
            boxes.append(Box(x, y, rng.uniform(1e-6, 1 - x), rng.uniform(1e-6, 1 - y)))
        out = decoded(render(source, boxes).jpeg)
        assert out.size == (w, h)
        for box in boxes:
            assert_covered(out, pixel_rect(box, w, h))


def test_edge_small_and_overlapping_boxes() -> None:
    w, h = 320, 240
    out = decoded(
        render(
            display_of(noise(w, h)),
            [
                Box(0.0, 0.0, 0.25, 0.25),  # 왼쪽 위 모서리
                Box(0.75, 0.75, 0.25, 0.25),  # 오른쪽 아래 모서리
                Box(0.5, 0.1, 1 / w, 1 / h),  # 1픽셀
                Box(0.3, 0.4, 0.2, 0.2),  # 겹침
                Box(0.4, 0.5, 0.2, 0.2),
            ],
        ).jpeg
    )
    assert_covered(out, (0, 0, 80, 60))
    assert_covered(out, (240, 180, 320, 240))
    assert max_channel(out, (160, 24, 161, 25)) <= EDGE_TOLERANCE
    assert_covered(out, (96, 96, 160, 144))
    assert_covered(out, (128, 120, 192, 168))


def test_outside_boxes_is_not_overpainted() -> None:
    """상자 밖은 원래 밝기가 남는다(과가림 방지). 흰 바탕에 왼쪽 절반만 가린다."""
    white = Image.new("RGB", (200, 100), (255, 255, 255))
    out = decoded(render(display_of(white), [Box(0.0, 0.0, 0.5, 1.0)]).jpeg)
    assert_covered(out, (0, 0, 100, 100))
    darkest = min(min(px) for px in out.crop((108, 0, 200, 100)).get_flattened_data())  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType, reportArgumentType]
    assert darkest >= 250


def test_zero_boxes_is_a_clean_reencode() -> None:
    source = display_of(noise(64, 48))
    out = render(source, [])
    assert decoded(out.jpeg).size == (64, 48)
    assert check_jpeg(out.jpeg) is None


def test_output_has_no_exif_and_keeps_rgb_icc() -> None:
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
    exif = Image.Exif()
    exif[0x0112] = 1
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2] = "N", (37.0, 38.0, 12.0)
    source = io.BytesIO()
    noise(64, 48).save(source, "JPEG", icc_profile=icc, exif=exif.tobytes())
    out = render(source.getvalue(), [Box(0.1, 0.1, 0.3, 0.3)])
    image = decoded(out.jpeg)
    assert not image.info.get("exif") and not image.getexif()
    assert image.info.get("icc_profile") == icc
    assert check_jpeg(out.jpeg) is None


def test_sha256_matches_bytes() -> None:
    import hashlib

    out = render(display_of(noise(30, 30)), [Box(0.0, 0.0, 0.5, 0.5)])
    assert out.sha256 == hashlib.sha256(out.jpeg).hexdigest()


@pytest.mark.parametrize("data", [b"", b"not a jpeg", b"\xff\xd8\xff" + b"\x00" * 50])
def test_invalid_source_is_rejected(data: bytes) -> None:
    with pytest.raises(SourceInvalid):
        render(data, [])


# ───────────────────────────── JPEG 구조 확인 ─────────────────────────────


def segment(marker: int, payload: bytes) -> bytes:
    return bytes([0xFF, marker]) + struct.pack(">H", len(payload) + 2) + payload


def insert_after_soi(data: bytes, extra: bytes) -> bytes:
    return data[:2] + extra + data[2:]


def plain_jpeg(**options: object) -> bytes:
    out = io.BytesIO()
    noise(40, 30).save(out, "JPEG", **options)
    return out.getvalue()


def test_server_made_jpegs_pass() -> None:
    assert check_jpeg(display_of(noise(50, 40))) is None
    assert check_jpeg(plain_jpeg()) is None
    assert check_jpeg(plain_jpeg(progressive=True)) is None
    assert check_jpeg(plain_jpeg(restart_marker_blocks=1)) is None


@pytest.mark.parametrize(
    "extra",
    [
        segment(0xE1, b"Exif\x00\x00" + b"\x00" * 10),  # EXIF(GPS 포함 가능)
        segment(0xE1, b"http://ns.adobe.com/xap/1.0/\x00<x/>"),  # XMP
        segment(0xED, b"Photoshop 3.0\x00"),  # IPTC
        segment(0xFE, b"comment"),  # COM
        segment(0xE0, b"JFXX\x00\x10"),  # JFIF가 아닌 APP0
        segment(0xE2, b"MPF\x00\x00"),  # ICC가 아닌 APP2
    ],
)
def test_metadata_segments_are_blocked(extra: bytes) -> None:
    assert check_jpeg(insert_after_soi(plain_jpeg(), extra)) == "metadata_present"


def test_exif_from_pillow_is_blocked() -> None:
    exif = Image.Exif()
    exif.get_ifd(0x8825)[1] = "N"
    assert check_jpeg(plain_jpeg(exif=exif.tobytes())) == "metadata_present"


MUTATIONS: list[Callable[[bytes], bytes]] = [
    lambda d: d + b"trailing",  # EOI 뒤 덧붙인 바이트
    lambda d: d + d,  # JPEG 두 개
    lambda d: d[:-2],  # EOI 없음
    lambda d: d[: len(d) // 2],  # 잘림
    lambda d: b"\x89PNG\r\n\x1a\n" + d,  # JPEG 아님
    lambda d: d[:2] + b"\xff\xd9",  # 스캔 없이 EOI
]


@pytest.mark.parametrize("mutate", MUTATIONS)
def test_broken_structure_is_blocked(mutate: Callable[[bytes], bytes]) -> None:
    assert check_jpeg(mutate(plain_jpeg())) == "not_jpeg"
