"""KAMIS(농산물유통정보) `dailySalesList` — 최근일자 도·소매가격정보 (T18).

근거: https://www.kamis.or.kr/customer/reference/openapi_list.do?action=detail&boardno=6
(2026-12-22 열람). 요청 `action=dailySalesList&p_cert_key&p_cert_id&p_returntype=json`.
응답 행: product_cls_code(01 소매·02
도매)·productno·productName·item_name·unit·lastest_date(철자 그대로,
최근 조사일)·dpr1(그 날의 가격)·result_code(000 성공).

**실응답으로 확인하지 못한 것(미확인 — 위반 시 거부하고 기존 값을 보존한다)**: 응답 JSON의
최상위 구조
(문서에 샘플이 없다. 행 목록이 `price` 키에 있다고 가정), `lastest_date`의 날짜
형식(`YYYY-MM-DD`만 인정),
가격 단위(원으로 본다 — 문서에 없음), 단위 문자열의 의미, 지역 범위(소매·도매 구분만 있고 지역
필드가
없어 범위를 "소매"·"도매"로만 표시), 오류 응답 구조, 호출 한도·이용 약관. 문서의 요청 URL은
http이지만
키가 평문으로 나가지 않게 https만 쓴다 — https 지원은 미확인(안 되면 network_error로 실패, 기존
값 보존).
"""

import json
from typing import Any, cast

import httpx2

from app.modules.reference.provider import (
    FetchParams,
    Observation,
    ReferenceFailure,
    Source,
    clean_text,
    fail,
    http_get,
    parse_date,
    parse_price,
)

URL = "https://www.kamis.or.kr/service/price/xml.do"
SCOPES = {"01": ("retail", "소매"), "02": ("wholesale", "도매")}


class KamisSource:
    source: Source = "KAMIS"

    def __init__(
        self, api_key: str, api_id: str, transport: httpx2.BaseTransport | None = None
    ) -> None:
        self._params = {
            "action": "dailySalesList",
            "p_cert_key": api_key,
            "p_cert_id": api_id,
            "p_returntype": "json",
        }
        self._transport = transport  # 테스트용 대역(MockTransport). 운영은 None

    def __repr__(self) -> str:  # 키가 repr로 새지 않게
        return "KamisSource()"

    def fetch(self, params: FetchParams) -> list[Observation]:
        return parse(http_get("KAMIS", URL, self._params, self._transport))


def _error_code(data: dict[str, Any]) -> ReferenceFailure:
    """`price`가 없는 응답. 오류 코드(900 인증 실패·001 데이터 없음)를 알아볼 때만 사유를 나눈다."""
    inner = data.get("data")
    code = cast(dict[str, Any], inner).get("error_code") if isinstance(inner, dict) else None
    if code == "900":
        return fail("KAMIS", "auth_error")
    if code == "001":
        return fail("KAMIS", "empty_response")
    return fail("KAMIS", "invalid_response")


def parse(body: bytes) -> list[Observation]:
    try:
        data: object = json.loads(body)
    except ValueError:
        raise fail("KAMIS", "invalid_response") from None
    if not isinstance(data, dict):
        raise fail("KAMIS", "invalid_response")
    top = cast(dict[str, Any], data)
    rows = top.get("price")
    if rows is None:
        raise _error_code(top)
    if not isinstance(rows, list):
        raise fail("KAMIS", "invalid_response")
    result: list[Observation] = []
    seen: set[tuple[str, str]] = set()
    for raw in cast(list[object], rows):
        if not isinstance(raw, dict):
            raise fail("KAMIS", "invalid_response")
        row = cast(dict[str, Any], raw)
        code = row.get("result_code")
        if code == "900":
            raise fail("KAMIS", "auth_error")
        if code != "000":
            raise fail("KAMIS", "upstream_error")
        scope = SCOPES.get(str(row.get("product_cls_code")))
        if scope is None:
            raise fail("KAMIS", "invalid_response")
        price_text = clean_text("KAMIS", row.get("dpr1"), 30)
        if price_text == "-":  # 그 날 가격이 없는 품목(출처가 "-"로 표시). 관측값이 아니다
            continue
        key = clean_text("KAMIS", row.get("productno"), 100)
        name = clean_text("KAMIS", row.get("productName") or row.get("item_name"), 200)
        unit = clean_text("KAMIS", row.get("unit"), 30)
        observed_on = parse_date("KAMIS", clean_text("KAMIS", row.get("lastest_date"), 10))
        if (key, scope[0]) in seen:
            raise fail("KAMIS", "invalid_response")
        seen.add((key, scope[0]))
        result.append(
            Observation(
                key,
                name,
                scope[0],
                scope[1],
                observed_on,
                parse_price("KAMIS", price_text),
                unit,
            )
        )
    if not result:
        raise fail("KAMIS", "empty_response")
    return result
