"""DB 제약 위반 → HTTP 오류 매핑을 한 곳에 모은다 (T06, schema.md 7절. T07·T08이 항목을 더한다).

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
