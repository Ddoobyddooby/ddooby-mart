"""한국소비자원 참가격 `getProductPriceInfoSvc` — 생필품 가격 정보 조회 (T18).

근거: data.go.kr 한국소비자원_생필품 가격 정보_GW(15158701) Swagger(2026-12-22 열람).
GET https://apis.data.go.kr/B551919/ProductPriceInfoService/getProductPriceInfoSvc
`serviceKey`(필수)·`goodInspectDay`(필수, 매주 금요일, YYYYMMDD)·`entpId`·`goodId`(둘 중 하나는
필수).
XML 응답:
`resultCode`·`resultMsg`·`result/iros.openapi.service.vo.goodPriceVO`(goodInspectDay·entpId·
goodId·goodPrice·plusoneYn·goodDcYn·goodDcStartDay·goodDcEndDay·inputDttm). 공공누리
1유형(출처표시).

점포(entpId)별 값을 합치지 않고 점포마다 범위(`store-<entpId>`)로 저장한다.
할인(goodDcYn)·원플러스원
(plusoneYn)은 별도 열이며 가격을 재계산하지 않는다.

**실응답으로 확인하지 못한 것(미확인 — 위반 시 거부하고 기존 값을 보존한다)**: 성공 `resultCode` 값
(문서에 없다. `00`으로 가정), 가격 단위(원으로 본다), 원플러스원 행의 가격이 1개 값인지 묶음 값인지,
goodDcStartDay·goodDcEndDay 형식(YYYYMMDD·YYYY-MM-DD만 인정), 상품명(가격 응답에 없다 — 상품 조회
`getProductInfoSvc.do`는 후속, 지금은 "상품 <goodId>"), 게이트웨이 오류 응답 구조, 일일 호출 한도
(개발 계정 2,000건으로 알려졌으나 문서 확인 못 함). 인증키는 포털의 Decoding 키를 쓴다(Encoding 키는
이중 인코딩된다).
"""

import re
import xml.etree.ElementTree as ET
from datetime import date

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

URL = "https://apis.data.go.kr/B551919/ProductPriceInfoService/getProductPriceInfoSvc"
VO_TAG = "iros.openapi.service.vo.goodPriceVO"
SUCCESS_CODES = frozenset({"00"})  # 미확인(위 설명)
AUTH_CODES = frozenset({"90"})  # 문서의 응답 90 "invalid authentication key"
# 게이트웨이 오류(returnReasonCode, 문서 표): 20 인증키 없음·권한 거부, 22 일일 한도, 23 초당
# 한도, 29 차단 IP
GATEWAY_AUTH = frozenset({"20", "29"})
GATEWAY_LIMIT = frozenset({"22", "23"})
# 요청 검사(SyncRequest)와 같은 규칙: ASCII 숫자 1~20자리
# (str.isdigit은 전각·위첨자 숫자도 참으로 본다)
ID_RE = re.compile(r"[0-9]{1,20}")


class KcaSource:
    source: Source = "KCA"

    def __init__(self, api_key: str, transport: httpx2.BaseTransport | None = None) -> None:
        self._key = api_key
        self._transport = transport  # 테스트용 대역(MockTransport). 운영은 None

    def __repr__(self) -> str:  # 키가 repr로 새지 않게
        return "KcaSource()"

    def fetch(self, params: FetchParams) -> list[Observation]:
        if params.inspect_day is None or (params.entp_id is None and params.good_id is None):
            raise fail("KCA", "invalid_response")  # 서비스가 먼저 422로 막는다. 방어
        query = {"serviceKey": self._key, "goodInspectDay": params.inspect_day.strftime("%Y%m%d")}
        if params.entp_id is not None:
            query["entpId"] = params.entp_id
        if params.good_id is not None:
            query["goodId"] = params.good_id
        return parse(http_get("KCA", URL, query, self._transport), params.inspect_day)


def _text(parent: ET.Element, tag: str) -> str | None:
    child = parent.find(tag)
    return None if child is None or child.text is None else child.text.strip()


def _flag(value: str | None) -> bool:
    if value not in ("Y", "N"):
        raise fail("KCA", "invalid_response")
    return value == "Y"


def _optional_date(value: str | None) -> date | None:
    if not value:
        return None
    return parse_date("KCA", value, compact=value.isdigit(), allow_future=True)


def parse(body: bytes, requested: date) -> list[Observation]:
    # 엔티티·DTD를 쓰는 XML은 받지 않는다(확장 공격). 이 API 응답에는 필요 없다
    if b"<!DOCTYPE" in body.upper() or b"<!ENTITY" in body.upper():
        raise fail("KCA", "invalid_response")
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        raise fail("KCA", "invalid_response") from None
    if root.tag != "response":
        reason = next((e.text or "" for e in root.iter("returnReasonCode")), "").strip()
        if reason in GATEWAY_AUTH:
            raise fail("KCA", "auth_error")
        if reason in GATEWAY_LIMIT:
            raise fail("KCA", "rate_limit")
        raise fail("KCA", "upstream_error" if reason else "invalid_response")
    code = _text(root, "resultCode")
    if code in AUTH_CODES:
        raise fail("KCA", "auth_error")
    if code not in SUCCESS_CODES:
        raise fail("KCA", "upstream_error")
    result: list[Observation] = []
    seen: set[tuple[str, str, date]] = set()
    for vo in root.iter(VO_TAG):
        entp = clean_text("KCA", _text(vo, "entpId"), 20)
        good = clean_text("KCA", _text(vo, "goodId"), 20)
        if ID_RE.fullmatch(entp) is None or ID_RE.fullmatch(good) is None:
            raise fail("KCA", "invalid_response")
        observed_on = parse_date(
            "KCA", clean_text("KCA", _text(vo, "goodInspectDay"), 8), compact=True
        )
        if observed_on != requested:  # 기준일이 요청과 다르면 해석하지 않고 거부
            raise fail("KCA", "invalid_response")
        discount = _flag(_text(vo, "goodDcYn"))
        start = end = None
        if discount:
            start = _optional_date(_text(vo, "goodDcStartDay"))
            end = _optional_date(_text(vo, "goodDcEndDay"))
            if start is not None and end is not None and start > end:
                raise fail("KCA", "invalid_response")
        key = (good, entp, observed_on)
        if key in seen:
            raise fail("KCA", "invalid_response")
        seen.add(key)
        result.append(
            Observation(
                good,
                f"상품 {good}",
                f"store-{entp}",
                f"판매점 {entp}",
                observed_on,
                parse_price("KCA", clean_text("KCA", _text(vo, "goodPrice"), 20)),
                None,
                discount,
                start,
                end,
                _flag(_text(vo, "plusoneYn")),
            )
        )
    if not result:
        raise fail("KCA", "empty_response")
    return result


__all__ = ["KcaSource", "ReferenceFailure", "parse"]
