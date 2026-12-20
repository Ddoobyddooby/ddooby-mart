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
from typing import Any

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


MARKER = b"GPS_TEST_ONLY_7f3a"


def fake_rgb_icc() -> bytes:
    """RGB 위치·접두사만 맞춘 가짜 ICC(안에 시험 문자열). T12 리뷰 S1-1 재현 입력."""
    body = bytearray(132)
    body[16:20] = b"RGB "
    body[36:40] = b"acsp"
    body += MARKER
    body[0:4] = len(body).to_bytes(4, "big")
    return bytes(body)


def srgb_icc() -> bytes:
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]


def jpeg_with(
    icc: bytes | None = None, exif: bytes | None = None, size: tuple[int, int] = (64, 48)
) -> bytes:
    options: dict[str, object] = {}
    if icc is not None:
        options["icc_profile"] = icc
    if exif is not None:
        options["exif"] = exif
    out = io.BytesIO()
    noise(*size).save(out, "JPEG", **options)
    return out.getvalue()


@pytest.mark.parametrize(
    "icc", [fake_rgb_icc(), srgb_icc() + MARKER, srgb_icc()], ids=["fake", "trailing", "srgb"]
)
def test_redacted_never_carries_source_icc(icc: bytes) -> None:
    """원본 유래 ICC(가짜·정상 뒤 덧붙임·정상)는 가린 본에 들어가지 않는다(S1-1)."""
    exif = Image.Exif()
    exif[0x0112] = 6
    exif.get_ifd(0x8825)[1] = "N"
    display = images.inspect(jpeg_with(icc, exif.tobytes(), (80, 40))).display_jpeg
    out = render(display, [Box(0.0, 0.0, 1.0, 1.0)])
    image = decoded(out.jpeg)
    assert image.size == (40, 80)
    assert "icc_profile" not in image.info and not image.getexif()
    assert MARKER not in out.jpeg and b"ICC_PROFILE" not in out.jpeg
    assert check_jpeg(out.jpeg) is None


def test_srgb_conversion_keeps_colors_close() -> None:
    """정상 sRGB 프로필이면 변환 뒤에도 색이 거의 같다(프로필은 빠진다)."""
    flat = Image.new("RGB", (32, 32), (200, 120, 40))
    out = io.BytesIO()
    flat.save(out, "JPEG", icc_profile=srgb_icc(), quality=95)
    pixel = decoded(render(out.getvalue(), []).jpeg).getpixel((16, 16))
    assert isinstance(pixel, tuple)
    assert all(abs(a - b) <= 6 for a, b in zip(pixel, (200, 120, 40), strict=True))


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
    assert check_jpeg(plain_jpeg(icc_profile=srgb_icc())) is None


@pytest.mark.parametrize(
    "extra",
    [
        segment(0xE1, b"Exif\x00\x00" + b"\x00" * 10),  # EXIF(GPS 포함 가능)
        segment(0xE1, b"http://ns.adobe.com/xap/1.0/\x00<x/>"),  # XMP
        segment(0xED, b"Photoshop 3.0\x00"),  # IPTC
        segment(0xEE, b"Adobe\x00" + b"\x00" * 6),  # APP14
        segment(0xFE, b"comment"),  # COM
        segment(0xE0, b"JFXX\x00\x10"),  # JFIF가 아닌 APP0
        segment(0xE2, b"MPF\x00\x00"),  # ICC가 아닌 APP2
    ],
)
def test_metadata_segments_are_blocked(extra: bytes) -> None:
    assert check_jpeg(insert_after_soi(plain_jpeg(), extra)) == "metadata_present"


def replace_app0(data: bytes, payload: bytes) -> bytes:
    assert data[2:4] == b"\xff\xe0"
    length = int.from_bytes(data[4:6], "big")
    return data[:2] + segment(0xE0, payload) + data[4 + length :]


def test_jfif_thumbnail_or_padding_is_blocked() -> None:
    """JFIF 머리 뒤 썸네일 자리에 바이트가 있으면 막는다(S3-1)."""
    data = plain_jpeg()
    header = data[6 : 6 + 12]  # JFIF\0 + 버전·단위·밀도
    assert check_jpeg(replace_app0(data, header + b"\x00\x00")) is None
    assert check_jpeg(replace_app0(data, header + b"\x01\x01" + b"\x00" * 3)) == "metadata_present"
    assert check_jpeg(replace_app0(data, header + b"\x00\x00" + MARKER)) == "metadata_present"


def test_icc_segment_must_match_declared_size() -> None:
    """ICC는 선언 크기·순번·서명이 맞아야 한다. 정상 프로필 뒤에 덧붙이면 막는다(S1-1·S3-1)."""
    assert check_jpeg(plain_jpeg(icc_profile=srgb_icc())) is None
    assert check_jpeg(plain_jpeg(icc_profile=srgb_icc() + MARKER)) == "metadata_present"
    chunk = b"ICC_PROFILE\x00\x01\x01" + srgb_icc()
    assert (
        check_jpeg(insert_after_soi(plain_jpeg(), segment(0xE2, chunk) * 2)) == "metadata_present"
    )
    bad = bytearray(srgb_icc())
    bad[36:40] = b"xxxx"
    assert check_jpeg(plain_jpeg(icc_profile=bytes(bad))) == "metadata_present"


def test_strip_removes_icc_losslessly() -> None:
    from app.modules.collection.redaction import JpegInfo, decoded_size, parse_jpeg, strip_for_ai

    with_icc = plain_jpeg(icc_profile=srgb_icc())
    info = parse_jpeg(with_icc)
    assert isinstance(info, JpegInfo) and (info.width, info.height) == (40, 30)
    stripped = strip_for_ai(with_icc, info)
    assert b"ICC_PROFILE" not in stripped and check_jpeg(stripped) is None
    assert decoded_size(stripped) == (40, 30)
    # 영상 데이터는 그대로: 픽셀이 같다
    assert decoded(stripped).tobytes() == decoded(with_icc).tobytes()
    plain = plain_jpeg()
    plain_info = parse_jpeg(plain)
    assert isinstance(plain_info, JpegInfo) and strip_for_ai(plain, plain_info) == plain


def test_exif_from_pillow_is_blocked() -> None:
    exif = Image.Exif()
    exif.get_ifd(0x8825)[1] = "N"
    assert check_jpeg(plain_jpeg(exif=exif.tobytes())) == "metadata_present"


def grow_first(data: bytes, marker: int, extra: bytes) -> bytes:
    """첫 `marker` 세그먼트 길이를 늘리고 뒤에 바이트를 붙인다."""
    i = data.index(bytes([0xFF, marker]))
    length = int.from_bytes(data[i + 2 : i + 4], "big")
    payload = data[i + 4 : i + 2 + length] + extra
    return data[:i] + segment(marker, payload) + data[i + 2 + length :]


MUTATIONS: list[Callable[[bytes], bytes]] = [
    lambda d: d + b"trailing",  # EOI 뒤 덧붙인 바이트
    lambda d: d + d,  # JPEG 두 개
    lambda d: d[:-2],  # EOI 없음
    lambda d: d[: len(d) // 2],  # 잘림
    lambda d: b"\x89PNG\r\n\x1a\n" + d,  # JPEG 아님
    lambda d: d[:2] + b"\xff\xd9",  # 스캔 없이 EOI
    lambda d: grow_first(d, 0xDB, MARKER),  # DQT 표 길이와 세그먼트 길이 불일치
    lambda d: grow_first(d, 0xC4, MARKER),  # DHT 불일치
    lambda d: grow_first(d, 0xC0, b"\x00"),  # SOF 길이 불일치
]


@pytest.mark.parametrize("mutate", MUTATIONS)
def test_broken_structure_is_blocked(mutate: Callable[[bytes], bytes]) -> None:
    assert check_jpeg(mutate(plain_jpeg())) == "not_jpeg"


@pytest.mark.parametrize(
    "data",
    [
        b"\xff\xd8\xff\xda\x00\x02\xff\xd9",  # SOF·영상 없음(S2-2 재현)
        b"\xff\xd8\xff\xd9",
        b"\xff\xd8" + segment(0xC0, b"\x08\x00\x10\x00\x10\x01\x01\x11\x00") + b"\xff\xd9",
    ],
)
def test_jpeg_without_image_data_is_blocked(data: bytes) -> None:
    assert check_jpeg(data) == "not_jpeg"


def test_scan_without_entropy_data_is_blocked() -> None:
    """SOF·SOS 머리는 맞지만 영상 데이터가 없으면 막는다(S2-2)."""
    data = plain_jpeg()
    sos = data.index(b"\xff\xda")
    header_end = sos + 2 + int.from_bytes(data[sos + 2 : sos + 4], "big")
    assert check_jpeg(data[:header_end] + b"\xff\xd9") == "not_jpeg"


def scan_header_end(data: bytes) -> int:
    sos = data.index(b"\xff\xda")
    return sos + 2 + int.from_bytes(data[sos + 2 : sos + 4], "big")


@pytest.mark.parametrize(
    "scan",
    [b"\xff", b"\xff\xd0", b"\xff\xff\xd0\xff", b"\x00", b"\xff\x00" * 4],
    ids=["fill", "rst", "fill_rst", "one_byte", "stuffed_only"],
)
def test_scan_with_only_fill_rst_or_too_little_data_is_blocked(scan: bytes) -> None:
    """채움 FF·RST만 있거나 블록당 최소 비트(순차 2비트)에 못 미치는 스캔은 막는다.

    Pillow는 이런 스캔을 회색 영상으로 복구해 크기 대조를 통과시킨다(재리뷰 1 S2-2 재현).
    """
    from app.modules.collection.redaction import decoded_size

    data = plain_jpeg()
    broken = data[: scan_header_end(data)] + scan + b"\xff\xd9"
    assert decoded_size(broken) == (40, 30)  # 디코드만으로는 못 잡는다
    assert check_jpeg(broken) == "not_jpeg"


def test_progressive_with_one_empty_scan_is_blocked() -> None:
    """총량은 하한을 넘어도 스캔 하나가 채움뿐이면 막는다(스캔마다 실제 데이터 필요)."""
    data = plain_jpeg(progressive=True)
    last = data.rindex(b"\xff\xda")
    header_end = last + 2 + int.from_bytes(data[last + 2 : last + 4], "big")
    assert check_jpeg(data[:header_end] + b"\xff\xff\xd9") == "not_jpeg"


def encoded(image: Image.Image, **options: Any) -> bytes:
    out = io.BytesIO()
    image.save(out, "JPEG", **options)
    return out.getvalue()


@pytest.mark.parametrize(
    "make",
    [
        lambda: encoded(noise(40, 30)),
        lambda: encoded(noise(40, 30), progressive=True),
        lambda: encoded(noise(40, 30), subsampling=2),
        lambda: encoded(noise(40, 30), subsampling=0, optimize=True),
        lambda: encoded(noise(40, 30).convert("L")),
        lambda: encoded(noise(40, 30), restart_marker_blocks=1),
        lambda: encoded(Image.new("RGB", (1, 1), (9, 9, 9)), optimize=True),
        # 단색 = 블록당 최소 비트에 딱 맞는 영상(하한이 과하지 않은지)
        lambda: encoded(
            Image.new("RGB", (4096, 3000), (255, 255, 255)), subsampling=0, optimize=True
        ),
        lambda: encoded(Image.new("L", (4096, 4096)), progressive=True, optimize=True),
        lambda: encoded(Image.new("RGB", (2000, 1500), (50, 60, 70)), subsampling=2, optimize=True),
    ],
    ids=[
        "baseline",
        "progressive",
        "420",
        "444",
        "gray",
        "rst",
        "1x1",
        "flat444",
        "flatprog",
        "flat420",
    ],
)
def test_normal_images_pass_entropy_check(make: Callable[[], bytes]) -> None:
    assert check_jpeg(make()) is None


def test_decoded_size_refuses_truncated_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    from PIL import ImageFile

    from app.modules.collection.redaction import decoded_size

    assert decoded_size(plain_jpeg()) == (40, 30)
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", True)
    assert decoded_size(plain_jpeg()) is None


def entropy_bits_and_bound(data: bytes) -> tuple[int, int]:
    """(실제 엔트로피 비트, 하한 비트). parse_jpeg 내부 규칙을 그대로 써서 센다."""
    from app.modules.collection import redaction

    sof = next(i for i in range(len(data) - 1) if data[i] == 0xFF and data[i + 1] in (0xC0, 0xC2))
    length = int.from_bytes(data[sof + 2 : sof + 4], "big")
    frame = redaction._check_sof(data[sof + 4 : sof + 2 + length], data[sof + 1])  # pyright: ignore[reportPrivateUsage]
    total, pos = 0, 0
    while (pos := data.find(b"\xff\xda", pos)) >= 0:
        header_end = pos + 2 + int.from_bytes(data[pos + 2 : pos + 4], "big")
        pos, count = redaction._skip_entropy(data, header_end)  # pyright: ignore[reportPrivateUsage]
        total += count
    return total * 8, frame.min_bits()


def passes_gate(data: bytes) -> bool:
    from app.modules.collection.redaction import JpegInfo, decoded_size, parse_jpeg, strip_for_ai

    info = parse_jpeg(data)
    return isinstance(info, JpegInfo) and decoded_size(strip_for_ai(data, info)) == (
        info.width,
        info.height,
    )


def test_fully_black_redaction_passes_gate_near_bound() -> None:
    """전체 검정 가린 본은 하한 바로 위다(첫 블록 DC 크기 비트만큼). 관문을 통과해야 한다."""
    out = render(display_of(noise(640, 480)), [Box(0.0, 0.0, 1.0, 1.0)]).jpeg
    bits, bound = entropy_bits_and_bound(out)
    assert bound <= bits <= bound + 64
    assert passes_gate(out)


def test_image_exactly_at_bound_passes_gate() -> None:
    """중간 회색(레벨 128 → DC 차이 0) 640x480 q85 4:4:4 optimize는 블록마다 DC·EOB 1비트씩,
    하한과 정확히 같다(비율 1). 하한 비교가 `<`가 아니라 `<=`로 바뀌면 이 테스트가 실패한다."""
    flat = Image.new("RGB", (640, 480), (128, 128, 128))
    data = encoded(flat, quality=85, subsampling=0, optimize=True)
    bits, bound = entropy_bits_and_bound(data)
    assert bits == bound == 640 // 8 * (480 // 8) * 3 * 2
    assert passes_gate(data)
