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
