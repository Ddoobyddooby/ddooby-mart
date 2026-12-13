"""비교 계산의 입력·출력 모델(불변 dataclass)."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from uuid import UUID

# 해석할 수 없는 관측 시각의 자리 표시(로더). 이 값 자체에는 뜻이 없다
UNREADABLE_OBSERVED = datetime(1, 1, 1, tzinfo=UTC)


class PriceType(StrEnum):
    REGULAR = "REGULAR"
    PROMOTION = "PROMOTION"
    MEMBER = "MEMBER"
    CARD = "CARD"
    BULK = "BULK"
    MULTIBUY = "MULTIBUY"
    CLEARANCE = "CLEARANCE"


class Bucket(StrEnum):
    """통계를 나누는 가격 묶음(BR-007, SPEC "유효 행사와 관측 가격은 통계 분리")."""

    REGULAR = "REGULAR"  # 일반 관측가
    PROMOTION = "PROMOTION"  # 현재 행사가(BR-004)
    CONDITIONAL = "CONDITIONAL"  # 회원·카드·묶음·N+M·마감 할인


class ComparisonType(StrEnum):
    EXACT = "EXACT"  # 기준 상품 자신
    UNIT = "UNIT"  # 속성이 모두 같고 규격만 다른 상품(D4)
    SIMILAR = "SIMILAR"  # 같은 상품군의 나머지(BR-003)


class PriceStatus(StrEnum):
    """가격 기록 1건의 표시 상태. 위에 있을수록 우선한다."""

    REVOKED = "REVOKED"
    SUPERSEDED = "SUPERSEDED"
    UPCOMING = "UPCOMING"
    EXPIRED = "EXPIRED"
    UNCONFIRMED_PERIOD = "UNCONFIRMED_PERIOD"
    STALE = "STALE"
    ACTIVE = "ACTIVE"


class Freshness(StrEnum):
    FRESH = "FRESH"  # 관측 나이 ≤ 24시간
    RECENT = "RECENT"  # ≤ 72시간
    AGING = "AGING"  # ≤ 7일
    STALE = "STALE"  # 7일 초과(재확인 필요)


class Exclusion(StrEnum):
    """통계에서 뺀 이유. 기록당 하나, 위에 있을수록 우선한다."""

    REVOKED = "revoked"
    SUPERSEDED = "superseded"
    INACTIVE_MAPPING = "inactive_mapping"
    INVALID_VALUE = "invalid_value"
    UNREADABLE_TIME = "unreadable_time"  # ±infinity·연도 범위 밖 시각(로더가 행 단위로 표시)
    FUTURE_OBSERVED = "future_observed"  # now + 5분보다 뒤의 관측(보완 3-8)
    INACTIVE_PROMOTION = "inactive_promotion"
    PERIOD_UNKNOWN = "period_unknown"
    UPCOMING = "upcoming"
    EXPIRED = "expired"
    STALE = "stale"
    UNIT_INCOMPATIBLE = "unit_incompatible"


class ValueKind(StrEnum):
    UNIT_PRICE = "UNIT_PRICE"  # 기준 상품의 실효 기준량당 금액
    PER_UNIT = "PER_UNIT"  # 단·망·팩 1단위당 금액(EXACT, 기준 상품 단위가 환산 불가)


class SampleStatus(StrEnum):
    NONE = "NONE"  # 0곳: 미확인, 숫자 없음
    SINGLE = "SINGLE"  # 1곳: 가격만
    LOW_SAMPLE = "LOW_SAMPLE"  # 2곳: 최저·최고·평균 + 표본 부족 안내
    OK = "OK"  # 3곳 이상


@dataclass(frozen=True)
class ProductInfo:
    """상품군 안의 상품 1개. 텍스트 키는 T07 `app.product_text_key` 값(NULL끼리 같다)."""

    id: UUID
    group_id: UUID
    product_type: str  # STANDARD·FRESH
    active: bool  # 실효 활성: 상품 ∧ 상품군 ∧ 카테고리
    brand_key: str | None
    origin_key: str | None
    grade_key: str | None
    variety_key: str | None
    storage: str | None
    quantity: Decimal | None
    quantity_unit: str | None
    pack_count: int
    base_quantity: Decimal  # 실효 기준량(상품 재정의 또는 카테고리)
    base_unit: str  # 실효 기준 단위 g·mL·ea


@dataclass(frozen=True)
class PromotionInfo:
    id: UUID
    active: bool
    valid_from: datetime | None
    valid_until: datetime | None


@dataclass(frozen=True)
class PriceRecord:
    """가격 기록 1건(정정·철회된 기록 포함). 규격은 기록의 값(상품에서 복사됨)."""

    id: UUID
    store_id: UUID
    product_id: UUID
    # 마트별 상품 실효 활성: 매핑 ∧ 마트 ∧ 지역 ∧ 상품 ∧ 상품군 ∧ 카테고리(schema 7절)
    mapping_active: bool
    price_type: PriceType
    sale_price: int
    regular_price: int | None
    quantity: Decimal | None
    quantity_unit: str | None
    pack_count: int
    buy_count: int | None
    free_count: int | None
    bundle_quantity: int | None
    # 조건(T08 conditions). 계산에는 쓰지 않고(purchase_limit 포함) 결과에 그대로 넘긴다(보완 3-7)
    conditions: tuple[tuple[str, str | int], ...]
    observed_at: datetime
    valid_from: datetime | None
    valid_until: datetime | None
    superseded: bool
    revoked: bool
    promotion: PromotionInfo | None
    # 로더가 해석하지 못한 시각이 있다(±infinity·연도 범위 밖). 그 시각 자리는 None 또는
    # `UNREADABLE_OBSERVED`이며 표시 상태·최신성은 의미가 없다. 통계에서 `unreadable_time`으로 뺀다
    unreadable_time: bool = False


@dataclass(frozen=True)
class ComparisonInput:
    base_product_id: UUID
    products: tuple[ProductInfo, ...]
    records: tuple[PriceRecord, ...]


@dataclass(frozen=True)
class RecordResult:
    record_id: UUID
    store_id: UUID
    product_id: UUID
    comparison_type: ComparisonType
    bucket: Bucket
    price_type: PriceType
    sale_price: int
    regular_price: int | None
    conditions: tuple[tuple[str, str | int], ...]
    status: PriceStatus
    freshness: Freshness
    excluded: Exclusion | None
    value: Fraction | None  # 비교 값(순위·대표가·통계). 제외되면 계산할 수 있어도 None일 수 있다
    unit_price: Fraction | None  # 기준 상품의 실효 기준량당 금액
    unit_amount: Fraction | None  # 구매 단위 1개 금액 = sale_price ÷ 배수(금액이 유효할 때)
    discount_rate: Fraction | None  # 0~1. 정상가가 없으면 None


@dataclass(frozen=True)
class GroupStats:
    comparison_type: ComparisonType
    bucket: Bucket
    value_kind: ValueKind
    sample: SampleStatus
    store_count: int
    representatives: tuple[UUID, ...]  # 마트마다 대표 1건, 가격 id 순(보완 3-9, 리뷰 1차 S3-1)
    not_representative: tuple[UUID, ...]  # 통계 후보였지만 대표에서 밀린 기록(id 순)
    single: Fraction | None  # 1곳일 때 그 값
    lowest: Fraction | None  # 2곳 이상
    highest: Fraction | None
    average: Fraction | None
    lowest_stores: tuple[UUID, ...]  # 최저(동률 포함) 마트 id, 마트 id 순. 2곳 이상
    highest_stores: tuple[UUID, ...]


@dataclass(frozen=True)
class SimilarDifference:
    product_id: UUID
    differs: tuple[str, ...]  # brand·origin·grade·variety·storage 중 기준 상품과 다른 것
    # 기준 상품의 기준 단위와 같은 차원으로 환산할 수 있는가. 아니면 "비교 불가 대체 후보"(보완 3-2)
    comparable: bool


@dataclass(frozen=True)
class ComparisonResult:
    now: datetime
    base_product_id: UUID
    base_quantity: Decimal
    base_unit: str
    per_unit_label: str | None  # EXACT 값이 PER_UNIT일 때 단위(bunch·net·pack)
    base_has_quantity: bool  # 기준 상품에 수량이 있는가(F-04 수량 없는 입력 허용 조건)
    records: tuple[RecordResult, ...]  # 기록 id 순
    groups: tuple[GroupStats, ...]  # 비교 유형 x 가격 묶음(고정 순서)
    similar: tuple[SimilarDifference, ...]  # 상품 id 순

    def group(self, comparison_type: ComparisonType, bucket: Bucket) -> GroupStats:
        for g in self.groups:
            if g.comparison_type == comparison_type and g.bucket == bucket:
                return g
        raise KeyError((comparison_type, bucket))

    def record(self, record_id: UUID) -> RecordResult:
        for r in self.records:
            if r.record_id == record_id:
                return r
        raise KeyError(record_id)
