"""참고 시세 스키마 (T18, docs/api/contract.md 5.11절). 공공 값은 지역 실판매가와 섞지
않는다(BR-010)."""

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.fields import UtcTimestamp
from app.core.money import Won

SourcePath = Literal["kamis", "kca"]
Origin = Literal["live", "mock"]

NOTICE = (
    "공공 기관이 조사한 참고 시세입니다. "
    "지역 마트의 실판매가 통계(최저·최고·평균)와 합치지 않습니다."
)


class SyncRequest(BaseModel):
    """수집 요청. KAMIS는 파라미터가 없다(본문 생략). KCA는 조사일과 업체·상품 중 하나가
    필요하다."""

    model_config = ConfigDict(extra="forbid")

    inspect_day: date | None = Field(
        default=None, description="KCA 조사일(매주 금요일). KAMIS에서는 쓰지 않는다"
    )
    entp_id: str | None = Field(
        default=None, pattern=r"^[0-9]{1,20}$", description="KCA 업체 ID(숫자)"
    )
    good_id: str | None = Field(
        default=None, pattern=r"^[0-9]{1,20}$", description="KCA 상품 ID(숫자)"
    )


class SyncLog(BaseModel):
    id: uuid.UUID
    source: Literal["KAMIS", "KCA"]
    origin: Origin = Field(description="live = 실제 공공 API, mock = 모의 응답(로컬·테스트)")
    status: Literal["RUNNING", "SUCCEEDED", "FAILED"]
    observed_on: date | None = Field(
        description="성공한 수집의 가장 늦은 기준일(공공 API의 조사일)"
    )
    item_count: int | None
    inserted_count: int | None
    updated_count: int | None
    unchanged_count: int | None
    error_code: str | None = Field(
        description="실패 사유 코드(timeout·network_error·auth_error·rate_limit·upstream_error·"
        "invalid_response·empty_response·save_failed·expired). 응답 원문·키·URL은 없다"
    )
    requested_by_name: str | None
    started_at: UtcTimestamp
    finished_at: UtcTimestamp | None


class SourceStatus(BaseModel):
    source: Literal["KAMIS", "KCA"]
    attribution: str = Field(description="출처 표시")
    enabled: bool = Field(description="서버 설정상 수집 가능 여부(키·REFERENCE_PROVIDER)")
    last_success: SyncLog | None = Field(description="지금 origin의 마지막 성공. 없으면 null")
    last_attempt: SyncLog | None = Field(
        description="지금 origin의 마지막 시도(진행 중·실패 포함). 없으면 null"
    )


class SourceStatusList(BaseModel):
    items: list[SourceStatus] = Field(description="KAMIS·KCA 항상 2건")


class ReferenceItem(BaseModel):
    id: uuid.UUID
    source: Literal["KAMIS", "KCA"]
    origin: Origin
    source_item_key: str = Field(description="출처의 품목 키(KAMIS productno, KCA goodId)")
    name: str
    latest_observed_on: date | None = Field(description="저장된 가장 늦은 기준일. 없으면 null")
    attribution: str = Field(description="출처 표시")
    created_at: UtcTimestamp


class ReferencePrice(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID
    source: Literal["KAMIS", "KCA"]
    origin: Origin
    scope_code: str = Field(
        description="출처가 알린 범위(KAMIS retail·wholesale, KCA store-<업체 ID>)"
    )
    scope_label: str
    observed_on: date = Field(description="관측 기준일(공공 API의 조사일). 수집 시각과 다르다")
    price: Won = Field(description="원 단위 정수 문자열")
    unit: str | None = Field(description="출처가 알린 단위 문자열 그대로. 없으면 null(미확인)")
    on_discount: bool | None = Field(description="KCA 할인 여부. KAMIS는 null")
    discount_start: date | None
    discount_end: date | None
    plus_one: bool | None = Field(description="KCA 원플러스원 여부. 할인과 별개. KAMIS는 null")
    collected_at: UtcTimestamp = Field(description="이 값을 마지막으로 저장한 시각")
    attribution: str
    notice: str = NOTICE
