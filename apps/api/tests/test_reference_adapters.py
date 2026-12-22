"""참고 시세 어댑터 (T18, docs/api/contract.md 5.10절). 실제 네트워크 없이 httpx2 MockTransport로
요청을 캡처하고 실제 파서까지 통과시킨다. 문서에 없는 구조·값은 거부(기존 값 보존)한다.

실제 공공 API 응답으로 검증한 것이 아니다: 응답 형태는 공식 문서의 필드 목록에서 만든 모의 본문이다.
"""

import json
import logging
from datetime import date, timedelta
from typing import Any

import httpx2
import pytest

from app.modules.reference import kamis, kca
from app.modules.reference.kamis import KamisSource
from app.modules.reference.kca import KcaSource
from app.modules.reference.provider import (
    FetchParams,
    MockSource,
    Observation,
    ReferenceFailure,
    kst_today,
)

KEY = "SECRET-KEY-abc123"
ID = "secret-id-xyz"
DAY = date(2026, 12, 18)  # 금요일


def row(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "product_cls_code": "01",
        "category_code": "100",
        "productno": "111",
        "lastest_date": "2026-12-18",
        "productName": "쌀/일반계",
        "item_name": "쌀",
        "unit": "20kg",
        "dpr1": "60,000",
        "result_code": "000",
    }
    base.update(over)
    return base


def body(rows: list[dict[str, Any]]) -> bytes:
    return json.dumps({"condition": [], "price": rows}).encode()


def failed(call: Any) -> str:
    with pytest.raises(ReferenceFailure) as info:
        call()
    return info.value.code


# ───────────────────────────── KAMIS 파서 ─────────────────────────────


def test_kamis_parses_prices_with_scope_unit_and_date() -> None:
    got = kamis.parse(body([row(), row(product_cls_code="02", dpr1="52000")]))

    assert got == [
        Observation("111", "쌀/일반계", "retail", "소매", DAY, 60000, "20kg"),
        Observation("111", "쌀/일반계", "wholesale", "도매", DAY, 52000, "20kg"),
    ]


def test_kamis_dash_price_is_not_an_observation() -> None:
    got = kamis.parse(body([row(), row(productno="222", dpr1="-")]))

    assert [o.item_key for o in got] == ["111"]


def test_kamis_all_dash_is_empty_response() -> None:
    assert failed(lambda: kamis.parse(body([row(dpr1="-")]))) == "empty_response"


@pytest.mark.parametrize(
    ("rows", "code"),
    [
        ([row(result_code="900")], "auth_error"),
        ([row(result_code="200")], "upstream_error"),
        ([row(result_code=None)], "upstream_error"),
        ([row(product_cls_code="03")], "invalid_response"),
        ([row(unit="")], "invalid_response"),
        ([row(unit=None)], "invalid_response"),
        ([row(lastest_date="12/18")], "invalid_response"),
        ([row(lastest_date="2026-02-30")], "invalid_response"),
        ([row(lastest_date=(kst_today() + timedelta(days=1)).isoformat())], "invalid_response"),
        ([row(dpr1="0")], "invalid_response"),
        ([row(dpr1="12.5")], "invalid_response"),
        ([row(dpr1="-100")], "invalid_response"),
        ([row(dpr1="1e3")], "invalid_response"),
        ([row(dpr1="999999999")], "invalid_response"),
        ([row(productno="")], "invalid_response"),
        ([row(), row()], "invalid_response"),  # 같은 (품목, 범위) 중복
        (["문자열"], "invalid_response"),
    ],
)
def test_kamis_rejects_the_whole_response_on_any_bad_row(rows: list[Any], code: str) -> None:
    # 한 행이라도 불명확하면 전체를 거부한다(앞의 정상 행도 저장하지 않는다)
    assert failed(lambda: kamis.parse(body([row(productno="999"), *rows]))) == code


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        (b"not json", "invalid_response"),
        (b"[]", "invalid_response"),
        (b'{"price": "x"}', "invalid_response"),
        (b'{"price": {"a": 1}}', "invalid_response"),
        (b'{"data": {"error_code": "900"}}', "auth_error"),
        (b'{"data": {"error_code": "001"}}', "empty_response"),
        (b'{"data": {"error_code": "200"}}', "invalid_response"),
        (b'{"condition": []}', "invalid_response"),
    ],
)
def test_kamis_rejects_unknown_shapes(raw: bytes, code: str) -> None:
    assert failed(lambda: kamis.parse(raw)) == code


# ───────────────────────────── KAMIS 요청 ─────────────────────────────


def capture(status: int = 200, content: bytes | None = None) -> tuple[list[httpx2.Request], Any]:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(status, content=content or b"")

    return seen, httpx2.MockTransport(handler)


def test_kamis_request_is_https_get_with_keys_in_query_only() -> None:
    seen, transport = capture(content=body([row()]))

    got = KamisSource(KEY, ID, transport).fetch(FetchParams())

    assert len(got) == 1 and len(seen) == 1
    request = seen[0]
    assert request.method == "GET" and request.url.scheme == "https"
    assert request.url.params["action"] == "dailySalesList"
    assert request.url.params["p_returntype"] == "json"
    assert request.url.params["p_cert_key"] == KEY and request.url.params["p_cert_id"] == ID
    assert not request.content  # 본문·헤더에 키 없음
    assert KEY not in json.dumps(dict(request.headers))


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "auth_error"),
        (403, "auth_error"),
        (429, "rate_limit"),
        (500, "upstream_error"),
        (302, "upstream_error"),
        (404, "upstream_error"),
    ],
)
def test_kamis_http_status_maps_to_safe_code(status: int, code: str) -> None:
    seen, transport = capture(status)

    assert failed(lambda: KamisSource(KEY, ID, transport).fetch(FetchParams())) == code
    assert len(seen) == 1  # 자동 재시도·리다이렉트 추적 없음


def test_kamis_http_200_is_not_success_by_itself() -> None:
    _, transport = capture(200, b'{"price":[{"result_code":"200"}]}')

    assert failed(lambda: KamisSource(KEY, ID, transport).fetch(FetchParams())) == "upstream_error"


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (httpx2.ReadTimeout("t"), "timeout"),
        (httpx2.ConnectTimeout("t"), "timeout"),
        (httpx2.ConnectError("c"), "network_error"),
        (httpx2.RemoteProtocolError("p"), "network_error"),
    ],
)
def test_kamis_transport_errors_map_to_safe_code_without_url(
    error: Exception, code: str, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise error

    caplog.set_level(logging.DEBUG)
    with pytest.raises(ReferenceFailure) as info:
        KamisSource(KEY, ID, httpx2.MockTransport(handler)).fetch(FetchParams())

    assert info.value.code == code
    assert info.value.__cause__ is None and info.value.__suppress_context__
    assert KEY not in caplog.text and ID not in caplog.text and "p_cert_key" not in caplog.text


def test_kamis_success_does_not_log_key_or_url(caplog: pytest.LogCaptureFixture) -> None:
    _, transport = capture(content=body([row()]))
    caplog.set_level(logging.DEBUG)

    KamisSource(KEY, ID, transport).fetch(FetchParams())

    assert KEY not in caplog.text and "kamis.or.kr" not in caplog.text


def test_source_repr_hides_keys() -> None:
    assert KEY not in repr(KamisSource(KEY, ID)) and ID not in repr(KamisSource(KEY, ID))
    assert KEY not in repr(KcaSource(KEY))


def test_oversized_body_is_rejected() -> None:
    _, transport = capture(content=b" " * 5_000_001)

    assert (
        failed(lambda: KamisSource(KEY, ID, transport).fetch(FetchParams())) == "invalid_response"
    )


# ───────────────────────────── KCA 파서 ─────────────────────────────


def vo(**over: str | None) -> str:
    fields: dict[str, str | None] = {
        "entpId": "697",
        "goodId": "1182",
        "goodInspectDay": "20261218",
        "goodPrice": "1290",
        "plusoneYn": "N",
        "goodDcYn": "N",
        "inputDttm": "20261219101010",
    }
    fields.update(over)
    inner = "".join(f"<{k}>{v}</{k}>" for k, v in fields.items() if v is not None)
    return f"<iros.openapi.service.vo.goodPriceVO>{inner}</iros.openapi.service.vo.goodPriceVO>"


def xml(*items: str, code: str = "00") -> bytes:
    return (
        f"<response><resultCode>{code}</resultCode><resultMsg>m</resultMsg>"
        f"<result>{''.join(items)}</result></response>"
    ).encode()


def test_kca_parses_per_store_prices_and_keeps_flags_separate() -> None:
    got = kca.parse(
        xml(
            vo(),
            vo(
                entpId="698",
                goodPrice="990",
                goodDcYn="Y",
                goodDcStartDay="20261212",
                goodDcEndDay="20261225",
                plusoneYn="Y",
            ),
        ),
        DAY,
    )

    assert got[0] == Observation(
        "1182", "상품 1182", "store-697", "판매점 697", DAY, 1290, None, False, None, None, False
    )
    assert got[1].scope_code == "store-698"  # 점포별 구분 유지
    assert (got[1].on_discount, got[1].plus_one) == (True, True)
    assert got[1].discount_start == date(2026, 12, 12) and got[1].discount_end == date(2026, 12, 25)
    assert got[1].price == 990  # 할인·1+1 때문에 가격을 바꾸지 않는다


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        (xml(vo(), code="90"), "auth_error"),
        (xml(vo(), code="99"), "upstream_error"),
        (xml(vo(), code=""), "upstream_error"),
        (xml(code="00"), "empty_response"),
        (xml(vo(goodInspectDay="20261211")), "invalid_response"),  # 요청 기준일과 다름
        (xml(vo(goodInspectDay="2026-12-18")), "invalid_response"),
        (xml(vo(goodPrice="0")), "invalid_response"),
        (xml(vo(goodPrice="12.5")), "invalid_response"),
        (xml(vo(goodPrice=None)), "invalid_response"),
        (xml(vo(entpId="abc")), "invalid_response"),
        (xml(vo(goodDcYn="y")), "invalid_response"),
        (xml(vo(goodDcYn=None)), "invalid_response"),
        (xml(vo(plusoneYn="")), "invalid_response"),
        (
            xml(vo(goodDcYn="Y", goodDcStartDay="20261225", goodDcEndDay="20261212")),
            "invalid_response",
        ),
        (xml(vo(goodDcYn="Y", goodDcStartDay="12/12")), "invalid_response"),
        (xml(vo(), vo()), "invalid_response"),  # 같은 (상품, 업체, 기준일) 중복
        (b"not xml", "invalid_response"),
        (b"<response><resultCode>00</resultCode>", "invalid_response"),
        (
            b'<!DOCTYPE r [<!ENTITY a "x">]><response><resultCode>00</resultCode></response>',
            "invalid_response",
        ),
        (b"<other/>", "invalid_response"),
        (
            b"<OpenAPI_ServiceResponse><cmmMsgHeader><returnReasonCode>22</returnReasonCode>"
            b"</cmmMsgHeader></OpenAPI_ServiceResponse>",
            "rate_limit",
        ),
        (
            b"<OpenAPI_ServiceResponse><cmmMsgHeader><returnReasonCode>20</returnReasonCode>"
            b"</cmmMsgHeader></OpenAPI_ServiceResponse>",
            "auth_error",
        ),
        (
            b"<OpenAPI_ServiceResponse><cmmMsgHeader><returnReasonCode>05</returnReasonCode>"
            b"</cmmMsgHeader></OpenAPI_ServiceResponse>",
            "upstream_error",
        ),
    ],
)
def test_kca_rejects_unknown_or_unclear_responses(raw: bytes, code: str) -> None:
    assert failed(lambda: kca.parse(raw, DAY)) == code


def test_kca_one_bad_row_rejects_all() -> None:
    assert failed(lambda: kca.parse(xml(vo(), vo(entpId="2", goodPrice="x")), DAY)) == (
        "invalid_response"
    )


# ───────────────────────────── KCA 요청 ─────────────────────────────


def test_kca_request_has_key_day_and_one_filter() -> None:
    seen, transport = capture(content=xml(vo()))

    got = KcaSource(KEY, transport).fetch(FetchParams(DAY, "697", "1182"))

    assert len(got) == 1 and len(seen) == 1
    request = seen[0]
    assert request.url.scheme == "https" and request.url.host == "apis.data.go.kr"
    assert request.url.path == "/B551919/ProductPriceInfoService/getProductPriceInfoSvc"
    q = request.url.params
    assert (q["serviceKey"], q["goodInspectDay"], q["entpId"], q["goodId"]) == (
        KEY,
        "20261218",
        "697",
        "1182",
    )


def test_kca_request_omits_unused_filter_and_never_sends_without_required() -> None:
    seen, transport = capture(content=xml(vo()))
    KcaSource(KEY, transport).fetch(FetchParams(DAY, None, "1182"))
    assert "entpId" not in seen[0].url.params

    seen.clear()
    assert failed(lambda: KcaSource(KEY, transport).fetch(FetchParams(DAY))) == "invalid_response"
    assert failed(lambda: KcaSource(KEY, transport).fetch(FetchParams(None, "1"))) == (
        "invalid_response"
    )
    assert seen == []  # 필수 값이 없으면 송신 0회


def test_kca_failure_does_not_leak_key(caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("boom")

    caplog.set_level(logging.DEBUG)
    with pytest.raises(ReferenceFailure) as info:
        KcaSource(KEY, httpx2.MockTransport(handler)).fetch(FetchParams(DAY, "1"))

    assert info.value.code == "network_error" and KEY not in caplog.text


# ───────────────────────────── 모의 ─────────────────────────────


def test_mock_is_deterministic_labelled_and_records_calls() -> None:
    mock = MockSource("KAMIS")

    first, second = mock.fetch(FetchParams()), mock.fetch(FetchParams())

    assert first == second and all(o.name.startswith("[Mock]") for o in first)
    assert len(mock.calls) == 2


def test_mock_script_runs_in_order_and_raises_failures() -> None:
    ok = [Observation("a", "A", "retail", "소매", DAY, 1000, "1kg")]
    mock = MockSource("KAMIS", [ok, ReferenceFailure("timeout")])

    assert mock.fetch(FetchParams()) == ok
    assert failed(lambda: mock.fetch(FetchParams())) == "timeout"
    with pytest.raises(AssertionError):
        mock.fetch(FetchParams())
