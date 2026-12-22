"""DB 제약 위반 → HTTP 오류 매핑을 한 곳에 모은다 (T06, schema.md 7절).

T07이 상품 항목을 더했다. T08이 가격 항목을 더한다.

서비스 코드는 `with integrity_errors(): ...`로 쓰기를 감싼다.
등록된 제약 이름이면 정해진 status·code·
details(loc는 `["body", "<필드>"]`)로 바꾸고, 등록되지 않은 위반은 그대로 올려 500이 되게 한다
(예상하지 못한 제약 위반을 조용히 4xx로 숨기지 않는다).
"""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass

import psycopg

from app.core.errors import DEFAULT_MESSAGES, AppError, ErrorDetail


@dataclass(frozen=True)
class ConstraintRule:
    status: int
    field: str
    message: str
    type: str

    @property
    def code(self) -> str:
        return "CONFLICT" if self.status == 409 else "VALIDATION_ERROR"


def _conflict(field: str, message: str) -> ConstraintRule:
    return ConstraintRule(409, field, message, "duplicate")


def _invalid(field: str, message: str, kind: str = "constraint") -> ConstraintRule:
    return ConstraintRule(422, field, message, kind)


RULES: dict[str, ConstraintRule] = {
    # 중복 → 409
    "regions_code_key": _conflict("code", "이미 사용 중인 지역 코드입니다."),
    "categories_code_key": _conflict("code", "이미 사용 중인 카테고리 코드입니다."),
    "stores_region_name_key": _conflict("name", "같은 지역에 같은 이름의 마트가 있습니다."),
    # 형식·범위 → 422 (API 검증이 먼저 막지만, 경계가 어긋나도 500이 되지 않게 둔다)
    "regions_code_format": _invalid("code", "코드 형식이 올바르지 않습니다."),
    "regions_name_length": _invalid("name", "이름은 1~100자입니다."),
    "stores_name_length": _invalid("name", "이름은 1~100자입니다."),
    "stores_address_length": _invalid("address", "주소는 1~300자입니다."),
    "stores_region_id_fkey": _invalid("region_id", "존재하지 않는 지역입니다."),
    "categories_code_format": _invalid("code", "코드 형식이 올바르지 않습니다."),
    "categories_name_length": _invalid("name", "이름은 1~100자입니다."),
    # T06 리뷰 4차: 정리된 형태(앞뒤·연속·공백 문자)만 저장.
    # API가 먼저 정리하므로 DB 직접 입력에서만 난다
    "regions_name_canonical": _invalid("name", "이름은 공백을 정리한 1~100자여야 합니다."),
    "stores_name_canonical": _invalid("name", "이름은 공백을 정리한 1~100자여야 합니다."),
    "categories_name_canonical": _invalid("name", "이름은 공백을 정리한 1~100자여야 합니다."),
    "stores_address_canonical": _invalid("address", "주소는 앞뒤 공백 없이 1~300자여야 합니다."),
    "categories_base_quantity_positive": _invalid("base_quantity", "기준량은 0보다 커야 합니다."),
    "categories_base_unit_allowed": _invalid("base_unit", "허용되지 않는 단위입니다."),
    "categories_sort_order_range": _invalid("sort_order", "정렬 순서는 0~9999입니다."),
    # 불변 열(트리거) → 422. API는 PATCH 본문에서 이 필드를 받지 않으므로 소유자 경로에서만 생긴다
    "regions_immutable_columns": _invalid("code", "지역 코드는 바꿀 수 없습니다.", "immutable"),
    "stores_immutable_columns": _invalid(
        "region_id", "마트의 지역은 바꿀 수 없습니다.", "immutable"
    ),
    "categories_immutable_columns": _invalid(
        "base_unit", "카테고리 코드·기준 단위는 바꿀 수 없습니다.", "immutable"
    ),
    # ── T07 상품군 ──
    "product_groups_category_id_name_key": _conflict(
        "name", "같은 카테고리에 같은 이름의 상품군이 있습니다."
    ),
    "product_groups_name_length": _invalid("name", "이름은 1~100자입니다."),
    "product_groups_name_canonical": _invalid("name", "이름은 공백을 정리한 1~100자여야 합니다."),
    "product_groups_category_id_fkey": _invalid("category_id", "존재하지 않는 카테고리입니다."),
    "product_groups_immutable_columns": _invalid(
        "category_id", "상품군의 카테고리는 바꿀 수 없습니다.", "immutable"
    ),
    # ── T07 상품 ──
    "products_identity_key": _conflict(
        "name", "같은 상품군에 이름·브랜드·규격·원산지·속성이 같은 상품이 있습니다."
    ),
    "products_group_id_fkey": _invalid("group_id", "존재하지 않는 상품군입니다."),
    "products_product_type_allowed": _invalid("product_type", "허용되지 않는 상품 유형입니다."),
    "products_name_length": _invalid("name", "이름은 1~200자입니다."),
    "products_name_canonical": _invalid("name", "이름은 공백을 정리한 1~200자여야 합니다."),
    "products_brand_canonical": _invalid("brand", "브랜드는 공백을 정리한 1~100자여야 합니다."),
    "products_manufacturer_canonical": _invalid(
        "manufacturer", "제조사는 공백을 정리한 1~100자여야 합니다."
    ),
    "products_origin_canonical": _invalid("origin", "원산지는 공백을 정리한 1~100자여야 합니다."),
    "products_quantity_positive": _invalid("quantity", "내용량은 0보다 커야 합니다."),
    "products_quantity_unit_allowed": _invalid("quantity_unit", "허용되지 않는 단위입니다."),
    "products_quantity_pair": _invalid("quantity_unit", "내용량과 단위는 함께 입력합니다."),
    "products_standard_has_quantity": _invalid("quantity", "공산품은 내용량이 필요합니다."),
    "products_pack_count_positive": _invalid("pack_count", "입수는 1~999입니다."),
    "products_pack_count_range": _invalid("pack_count", "입수는 1~999입니다."),
    "products_ea_single_pack": _invalid("pack_count", "개수 단위(ea) 상품의 입수는 1입니다."),
    "products_fresh_only_units": _invalid(
        "quantity_unit", "단·망·팩 단위는 신선식품만 쓸 수 있습니다."
    ),
    "products_unit_compatible": _invalid(
        "quantity_unit", "기준 단위와 맞지 않는 단위입니다.", "incompatible_unit"
    ),
    "products_base_quantity_positive": _invalid("base_quantity", "기준량은 0보다 커야 합니다."),
    "products_base_unit_allowed": _invalid("base_unit", "허용되지 않는 단위입니다."),
    "products_base_pair": _invalid("base_unit", "기준량과 기준 단위는 함께 입력합니다."),
    "products_attributes_object": _invalid("attributes", "속성은 객체여야 합니다."),
    "products_attributes_allowed": _invalid("attributes", "허용되지 않는 속성입니다."),
    "products_group_same_category": _invalid(
        "group_id", "같은 카테고리의 상품군으로만 옮길 수 있습니다.", "other_category"
    ),
    "products_immutable_columns": _invalid(
        "product_type", "상품 유형·규격·원산지·속성은 바꿀 수 없습니다.", "immutable"
    ),
    # ── T07 바코드·별칭 ──
    # 바코드 중복의 details에는 서비스가 기존 product_id를 붙인다(modules/product/service.py)
    "product_barcodes_gtin_key": _conflict("code", "이미 다른 상품에 등록된 바코드입니다."),
    "product_barcodes_raw_code_format": _invalid(
        "code", "바코드는 숫자 8·12·13·14자리여야 합니다."
    ),
    "product_barcodes_gtin_check_digit": _invalid(
        "code", "바코드 체크 숫자가 맞지 않습니다.", "invalid_check_digit"
    ),
    "product_barcodes_not_restricted": _invalid(
        "code", "매장 내 바코드·쿠폰 번호는 등록할 수 없습니다.", "restricted_barcode"
    ),
    "product_aliases_product_id_alias_key": _conflict("alias", "이미 등록된 별칭입니다."),
    "product_aliases_alias_length": _invalid("alias", "별칭은 1~200자입니다."),
    "product_aliases_alias_canonical": _invalid(
        "alias", "별칭은 공백을 정리한 1~200자여야 합니다."
    ),
    # ── T07 마트별 상품 ──
    "store_products_store_id_product_id_key": _conflict(
        "product_id", "이 마트에 이미 연결된 상품입니다. 비활성이면 다시 활성화하세요."
    ),
    "store_products_store_id_fkey": _invalid("store_id", "존재하지 않는 마트입니다."),
    "store_products_product_id_fkey": _invalid("product_id", "존재하지 않는 상품입니다."),
    "store_products_store_label_length": _invalid("store_label", "마트 표기는 1~200자입니다."),
    "store_products_store_label_canonical": _invalid(
        "store_label", "마트 표기는 공백을 정리한 1~200자여야 합니다."
    ),
    "store_products_immutable_columns": _invalid(
        "store_id", "마트별 상품의 마트·상품은 바꿀 수 없습니다.", "immutable"
    ),
}


# ── T08 가격 ──
RULES.update(
    {
        # 출처
        "price_sources_source_type_allowed": _invalid(
            "source_type", "허용되지 않는 출처 유형입니다."
        ),
        "price_sources_label_length": _invalid("label", "라벨은 1~200자입니다."),
        "price_sources_label_canonical": _invalid(
            "label", "라벨은 공백을 정리한 1~200자여야 합니다."
        ),
        "price_sources_store_required": _invalid(
            "store_id", "전단지·영수증·가격표 출처는 마트가 필요합니다.", "missing"
        ),
        "price_sources_store_id_fkey": _invalid("store_id", "존재하지 않는 마트입니다."),
        # 행사
        "promotions_store_id_fkey": _invalid("store_id", "존재하지 않는 마트입니다."),
        "promotions_source_id_fkey": _invalid("source_id", "존재하지 않는 출처입니다."),
        "promotions_title_length": _invalid("title", "제목은 1~200자입니다."),
        "promotions_title_canonical": _invalid("title", "제목은 공백을 정리한 1~200자여야 합니다."),
        "promotions_description_canonical": _invalid(
            "description", "설명은 공백을 정리한 1~1000자여야 합니다."
        ),
        "promotions_valid_range": _invalid(
            "valid_until", "종료 시각은 시작 시각보다 늦어야 합니다.", "range"
        ),
        "promotions_immutable_columns": _invalid(
            "store_id", "행사의 마트·출처·기간은 바꿀 수 없습니다.", "immutable"
        ),
        "promotions_replaced_stays_inactive": _invalid(
            "active", "기간 확정으로 대체된 행사는 다시 활성화할 수 없습니다.", "replaced"
        ),
        "promotions_period_range": _invalid(
            "active", "기간이 허용 범위(2000~2099년) 밖인 행사는 활성화할 수 없습니다.", "range"
        ),
        "promotions_replaces_id_key": ConstraintRule(
            409, "body", "이미 기간을 확정한 행사입니다.", "already_confirmed"
        ),
        "promotions_confirm_key_key": ConstraintRule(
            409,
            "idempotency_key",
            "같은 멱등 키로 다른 요청이 처리되었습니다.",
            "idempotency_mismatch",
        ),
        "promotions_replaces_fkey": _invalid("body", "같은 마트의 행사만 대체할 수 있습니다."),
        "promotions_replaces_not_self": _invalid("body", "행사가 자기 자신을 대체할 수 없습니다."),
        "promotions_confirm_key_format": _invalid(
            "idempotency_key", "멱등 키 형식이 올바르지 않습니다."
        ),
        "promotions_confirm_pair": _invalid(
            "valid_from", "기간 확정 행사는 기간이 모두 필요합니다."
        ),
        # 가격
        "price_records_duplicate_current": ConstraintRule(
            409, "sale_price", "같은 날 같은 내용의 가격이 이미 있습니다.", "duplicate_price"
        ),
        "price_records_idempotency_key_key": ConstraintRule(
            409,
            "idempotency_key",
            "같은 멱등 키로 다른 요청이 처리되었습니다.",
            "idempotency_mismatch",
        ),
        "price_records_idempotency_key_format": _invalid(
            "idempotency_key", "멱등 키 형식이 올바르지 않습니다."
        ),
        "price_records_store_product_fkey": _invalid(
            "store_product_id", "존재하지 않는 마트별 상품입니다."
        ),
        "price_records_promotion_fkey": _invalid(
            "promotion_id", "같은 마트의 행사만 연결할 수 있습니다.", "other_store"
        ),
        "price_records_source_id_fkey": _invalid("source_id", "존재하지 않는 출처입니다."),
        "price_records_price_type_allowed": _invalid(
            "price_type", "허용되지 않는 가격 유형입니다."
        ),
        "price_records_sale_price_positive": _invalid("sale_price", "금액은 0보다 커야 합니다."),
        "price_records_sale_price_max": _invalid("sale_price", "금액이 상한을 넘습니다."),
        "price_records_regular_price_max": _invalid("regular_price", "금액이 상한을 넘습니다."),
        "price_records_regular_not_below_sale": _invalid(
            "regular_price", "정상가는 판매가 이상이어야 합니다.", "below_sale"
        ),
        "price_records_quantity_positive": _invalid("quantity", "내용량은 0보다 커야 합니다."),
        "price_records_quantity_range": _invalid("quantity", "내용량이 너무 큽니다."),
        "price_records_quantity_unit_allowed": _invalid(
            "quantity_unit", "허용되지 않는 단위입니다."
        ),
        "price_records_pack_count_positive": _invalid("pack_count", "입수는 1 이상입니다."),
        "price_records_pack_count_range": _invalid("pack_count", "입수는 1~999입니다."),
        "price_records_multibuy_counts": _invalid(
            "buy_count", "구매 수·증정 수는 MULTIBUY에만, 둘 다 입력합니다."
        ),
        "price_records_buy_count_positive": _invalid("buy_count", "구매 수는 1 이상입니다."),
        "price_records_free_count_positive": _invalid("free_count", "증정 수는 1 이상입니다."),
        "price_records_buy_free_max": _invalid("buy_count", "구매 수·증정 수는 1~99입니다."),
        "price_records_promotion_type_requires_promotion": _invalid(
            "promotion_id", "행사가는 행사가 필요합니다.", "missing"
        ),
        "price_records_promotion_iff_type": _invalid(
            "promotion_id", "행사는 행사가(PROMOTION)에만 연결합니다.", "not_allowed"
        ),
        "price_records_period_range": _invalid(
            "valid_from",
            "기간은 2000-01-01T00:00Z 이상 2100-01-01T00:00Z 미만이어야 합니다.",
            "range",
        ),
        "price_records_observed_at_max": _invalid(
            "observed_at", "관측 시각은 2100-01-01T00:00Z 미만이어야 합니다.", "range"
        ),
        "price_records_conditions_object": _invalid("conditions", "조건은 객체여야 합니다."),
        "price_records_conditions_allowed": _invalid(
            "conditions", "허용되지 않는 조건 키나 값입니다."
        ),
        "price_records_conditions_by_type": _invalid(
            "conditions", "가격 유형에 맞지 않는 조건입니다."
        ),
        "price_records_valid_range": _invalid(
            "valid_until", "종료 시각은 시작 시각보다 늦어야 합니다.", "range"
        ),
        "price_records_observed_at_min": _invalid(
            "observed_at", "2020-01-01 이전 관측은 입력할 수 없습니다.", "range"
        ),
        "price_records_revoke_reason_length": _invalid("reason", "철회 사유는 1~500자입니다."),
        "price_records_revoke_reason_canonical": _invalid(
            "reason", "철회 사유는 공백을 정리한 1~500자여야 합니다."
        ),
    }
)


# ── T16 검수 ── 없는 상품도 이 트리거가 FK보다 먼저 막는다
RULES["collection_items_product_active"] = _invalid(
    "matched_product_id", "없는 상품이거나 비활성(상품·상품군·카테고리)입니다.", "inactive"
)

# ── T17 공개 ── 다른 수집의 공개 요청이 같은 키를 먼저 썼다(같은 수집은 서비스가 먼저 본다)
RULES["collection_publications_idempotency_key_key"] = ConstraintRule(
    409, "idempotency_key", "같은 멱등 키로 다른 요청이 처리되었습니다.", "idempotency_mismatch"
)


def error_for(exc: psycopg.Error) -> AppError | None:
    name = exc.diag.constraint_name
    rule = RULES.get(name) if name else None
    if rule is None:
        return None
    message = DEFAULT_MESSAGES[rule.status]
    detail = ErrorDetail(loc=["body", rule.field], message=rule.message, type=rule.type)
    return AppError(rule.status, rule.code, message, [detail])


@contextmanager
def integrity_errors() -> Generator[None]:
    try:
        yield
    except psycopg.errors.IntegrityError as exc:
        mapped = error_for(exc)
        if mapped is None:
            raise
        raise mapped from None


RETRY_MESSAGE = "다른 요청과 동시에 처리되어 저장하지 못했습니다. 잠시 후 다시 시도해 주세요."


def retry_error() -> AppError:
    detail = ErrorDetail(loc=["body"], message=RETRY_MESSAGE, type="retry")
    return AppError(409, "CONFLICT", DEFAULT_MESSAGES[409], [detail])


@contextmanager
def transient_errors() -> Generator[None]:
    """직렬화 실패(40001)·교착(40P01) → 409 type "retry"(자동 재시도 없음, T08 공통 계약 A)."""
    try:
        yield
    except (psycopg.errors.SerializationFailure, psycopg.errors.DeadlockDetected):
        raise retry_error() from None
