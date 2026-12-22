"""참고 시세 출처 provider: `ReferenceSource` 프로토콜 + 모의 구현 + 공통 HTTP·검증 도우미 (T18).

provider는 **한 번의 수집 호출**만 한다: 요청 → `Observation` 목록, 또는 `ReferenceFailure(code)`.
저장·기록·잠금은 서비스가 한다. 규칙:

- **자동 재시도 없음**: 요청 1회 = HTTP 전송 1회
- **HTTPS만**, 리다이렉트 따라가지 않음. 키는 쿼리 문자열로만 나가므로 요청 URL이 새지 않게 한다 —
  `httpx2`·`httpcore2` 로거는 URL을 INFO·DEBUG로 남기므로 WARNING으로 올리고, 예외는 `from None`으로
  다시 던져 요청 URL이 든 원본 예외를 잇지 않는다. 로그에는 출처·사유 코드·HTTP status만 쓴다
- **HTTP 200을 정상으로 보지 않는다**: 본문의 결과 코드·구조를 출처별로 검사하고, 모르는 값은
거부한다
- 한 응답의 어떤 행이든 단위·기준일·가격이 불명확하면 **응답 전체를 거부**한다(반쯤 적용된 상태
없음)
"""

import logging
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Literal, Protocol

import httpx2

# 요청 URL(쿼리의 키)이 새는 경로를 막는다: httpx2는 요청 URL을 INFO로, httpcore2는 DEBUG로 남긴다
for _name in ("httpx2", "httpcore2"):
    logging.getLogger(_name).setLevel(logging.WARNING)

logger = logging.getLogger(__name__)

Source = Literal["KAMIS", "KCA"]
FailureCode = Literal[
    "timeout",
    "network_error",
    "auth_error",
    "rate_limit",
    "upstream_error",
    "invalid_response",
    "empty_response",
]

TIMEOUT = httpx2.Timeout(connect=5.0, read=20.0, write=5.0, pool=5.0)
# 단계별 제한(TIMEOUT)만으로는 조금씩 계속 흘리는 본문의 수신 시간에 상한이 없다.
# 그래서 요청 시작부터 잰 시간(TOTAL_SECONDS)을 **본문 청크를 받을 때마다** 검사해 넘으면 끊는다.
# 이것은 요청 전체의 하드 타임아웃이 아니다: DNS 조회(OS 해석기, httpx 제한 밖)와 응답 헤더 수신
# (read 20초는 소켓 읽기 한 번 사이의 제한이라 헤더를 조금씩 흘리면 길어질 수 있다)에는 이 상한이
# 적용되지 않는다. 헤더까지 받은 뒤 첫 청크에서 이미 넘었으면 그때 timeout이 된다.
# 요청 전체 하드 타임아웃(별도 스레드·프로세스 경계 등)은 T38·R01 후속
TOTAL_SECONDS = 30.0
MAX_BODY_BYTES = 5_000_000
MAX_PRICE_WON = 100_000_000

ATTRIBUTION: dict[str, str] = {
    "KAMIS": "출처: 한국농수산식품유통공사 KAMIS 농산물유통정보",
    "KCA": "출처: 한국소비자원 참가격(공공누리 1유형 출처표시)",
}


@dataclass(frozen=True)
class Observation:
    """출처가 알린 관측값 한 건. 가격은 검증된 원 단위 정수."""

    item_key: str
    name: str
    scope_code: str
    scope_label: str
    observed_on: date
    price: int
    unit: str | None = None
    on_discount: bool | None = None
    discount_start: date | None = None
    discount_end: date | None = None
    plus_one: bool | None = None


@dataclass(frozen=True)
class FetchParams:
    """수집 요청 파라미터. KAMIS는 쓰지 않는다. KCA는 조사일(금요일)과 업체·상품 중 하나."""

    inspect_day: date | None = None
    entp_id: str | None = None
    good_id: str | None = None


class ReferenceFailure(Exception):
    """수집 실패. `code`는 열거 값(응답 원문·예외 메시지·URL을 담지 않는다)."""

    def __init__(self, code: FailureCode) -> None:
        super().__init__(code)
        self.code: FailureCode = code


class ReferenceSource(Protocol):
    @property
    def source(self) -> Source: ...

    def fetch(self, params: FetchParams) -> list[Observation]:
        """한 번 호출해 관측값을 돌려준다. 실패는 `ReferenceFailure`. 재시도하지 않는다."""
        ...


def kst_today() -> date:
    # zoneinfo 데이터(tzdata) 없이 KST(UTC+9, 서머타임 없음)를 계산한다
    return (datetime.now(UTC) + timedelta(hours=9)).date()


def fail(source: Source, code: FailureCode, status: int | None = None) -> ReferenceFailure:
    logger.warning("reference_call_failed source=%s code=%s status=%s", source, code, status)
    return ReferenceFailure(code)


def http_get(
    source: Source, url: str, params: dict[str, str], transport: httpx2.BaseTransport | None
) -> bytes:
    """GET 한 번. 200이 아니면 실패. 본문은 스트림으로 읽으며 크기(`MAX_BODY_BYTES`)를 넘거나,
    청크를 받을 때 요청 시작부터 `TOTAL_SECONDS`가 지났으면 끊는다(넘친 본문을 메모리에 다 올리지
    않는다). DNS·헤더 수신 단계에는 이 시간 상한이 없다(위 주석). 예외에 요청 URL이 들어 있을 수
    있어 잇지 않는다."""
    if not url.startswith("https://"):
        raise fail(source, "upstream_error")
    deadline = time.monotonic() + TOTAL_SECONDS
    body = bytearray()
    try:
        with (
            httpx2.Client(timeout=TIMEOUT, transport=transport, follow_redirects=False) as client,
            client.stream("GET", url, params=params) as response,
        ):
            status = response.status_code
            if status in (401, 403):
                raise fail(source, "auth_error", status)
            if status == 429:
                raise fail(source, "rate_limit", status)
            if status != 200:
                raise fail(source, "upstream_error", status)
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > MAX_BODY_BYTES:
                    raise fail(source, "invalid_response")
                if time.monotonic() > deadline:
                    raise fail(source, "timeout")
    except ReferenceFailure:
        raise
    except httpx2.TimeoutException:
        raise fail(source, "timeout") from None
    except httpx2.HTTPError:
        raise fail(source, "network_error") from None
    return bytes(body)


_PRICE_RE = re.compile(r"[0-9]{1,3}(,[0-9]{3})+|[0-9]+")
_ISO_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_COMPACT_DATE_RE = re.compile(r"[0-9]{8}")


def parse_price(source: Source, text: str) -> int:
    """쉼표 천 단위 정수(원)만. 소수·부호·공백·0·상한 초과는 거부."""
    if _PRICE_RE.fullmatch(text) is None:
        raise fail(source, "invalid_response")
    value = int(text.replace(",", ""))
    if not 1 <= value <= MAX_PRICE_WON:
        raise fail(source, "invalid_response")
    return value


def parse_date(
    source: Source, text: str, *, compact: bool = False, allow_future: bool = False
) -> date:
    """`YYYY-MM-DD`(compact면 `YYYYMMDD`)만. 오늘(KST)보다 뒤면 거부(allow_future는 할인 기간용)."""
    pattern = _COMPACT_DATE_RE if compact else _ISO_DATE_RE
    if pattern.fullmatch(text) is None:
        raise fail(source, "invalid_response")
    try:
        value = (
            date(int(text[:4]), int(text[4:6]), int(text[6:8]))
            if compact
            else date.fromisoformat(text)
        )
    except ValueError:
        raise fail(source, "invalid_response") from None
    if value > kst_today() and not allow_future:
        raise fail(source, "invalid_response")
    return value


def clean_text(source: Source, value: object, limit: int) -> str:
    """앞뒤 공백을 뗀 1~limit자 문자열만. 아니면 거부."""
    if not isinstance(value, str):
        raise fail(source, "invalid_response")
    text = value.strip()
    if not 1 <= len(text) <= limit:
        raise fail(source, "invalid_response")
    return text


# ───────────────────────────── 모의 ─────────────────────────────

MOCK_KAMIS_DATE = date(2026, 12, 18)


def mock_observations(source: Source, params: FetchParams) -> list[Observation]:
    """네트워크 없는 결정적 응답. 이름에 `[Mock]`을 붙여 실자료와 눈으로도 구분된다."""
    if source == "KAMIS":
        return [
            Observation(
                "mock-1",
                "[Mock] 쌀/일반계",
                "retail",
                "소매",
                MOCK_KAMIS_DATE,
                60000,
                "20kg",
            ),
            Observation(
                "mock-1",
                "[Mock] 쌀/일반계",
                "wholesale",
                "도매",
                MOCK_KAMIS_DATE,
                52000,
                "20kg",
            ),
        ]
    assert params.inspect_day is not None
    entp = params.entp_id or "mock-entp"
    good = params.good_id or "mock-good"
    return [
        Observation(
            good,
            f"[Mock] 상품 {good}",
            f"store-{entp}",
            f"판매점 {entp}",
            params.inspect_day,
            1290,
            on_discount=False,
            plus_one=False,
        )
    ]


MockStep = Sequence[Observation] | ReferenceFailure


@dataclass
class MockSource:
    """`script`를 주면 호출 순서대로 응답·실패를 낸다(테스트용). 없으면 결정적 기본 응답."""

    source: Source
    script: Sequence[MockStep] | None = None
    calls: list[FetchParams] = field(default_factory=lambda: [])

    def fetch(self, params: FetchParams) -> list[Observation]:
        self.calls.append(params)
        if self.script is None:
            return mock_observations(self.source, params)
        assert len(self.calls) <= len(self.script), "Mock 스크립트보다 많이 호출했다"
        step = self.script[len(self.calls) - 1]
        if isinstance(step, ReferenceFailure):
            raise step
        return list(step)
