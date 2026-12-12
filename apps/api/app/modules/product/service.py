"""상품 서비스 (T07).

규격 검사 → 부모 잠금·실효 활성 확인 → 쓰기(제약 위반은 integrity.RULES로 매핑).
"""

import uuid
from typing import Any

import psycopg

from app.core.barcode import BarcodeError, clean_barcode, to_gtin
from app.core.cursor import decode_cursor
from app.core.errors import DEFAULT_MESSAGES, AppError, ErrorDetail
from app.core.listing import page
from app.db.connection import Conn, Row
from app.db.integrity import RULES, integrity_errors
from app.modules.product import repository
from app.modules.product.schemas import (
    AliasCreate,
    BarcodeCreate,
    ProductCreate,
    ProductUpdate,
)
from app.modules.region.service import not_found

ADMIN_CURSOR = "admin-products"
# 바코드 INSERT 시도 횟수(처음 + 재시도 2회).
# 충돌한 행이 조회 전에 지워지는 경합용(T07 리뷰 1차 codex S2-2)
BARCODE_INSERT_ATTEMPTS = 3
_VALIDATION_MESSAGE = "입력값이 올바르지 않습니다."

# 환산 가능한 단위 → 요구되는 기준 단위. 단·망·팩은 환산할 수 없어 검사하지 않는다(T09)
_REQUIRED_BASE = {"g": "g", "kg": "g", "mL": "mL", "L": "mL", "ea": "ea"}
_STANDARD_UNITS = frozenset({"g", "kg", "mL", "L", "ea"})


def _detail(field: str, message: str, kind: str, where: str = "body") -> ErrorDetail:
    return ErrorDetail(loc=[where, field], message=message, type=kind)


def _invalid(details: list[ErrorDetail]) -> AppError:
    return AppError(422, "VALIDATION_ERROR", _VALIDATION_MESSAGE, details)


def spec_errors(body: ProductCreate, category_unit: str | None) -> list[ErrorDetail]:
    """규격 규칙(DB CHECK·트리거와 같은 규칙). category_unit이 None이면 단위 호환은 건너뛴다."""
    errors: list[ErrorDetail] = []
    if (body.quantity is None) != (body.quantity_unit is None):
        errors.append(_detail("quantity_unit", "내용량과 단위는 함께 입력합니다.", "pair"))
    if body.product_type == "STANDARD":
        if body.quantity is None:
            errors.append(_detail("quantity", "공산품은 내용량이 필요합니다.", "missing"))
        if body.quantity_unit is not None and body.quantity_unit not in _STANDARD_UNITS:
            errors.append(
                _detail("quantity_unit", "단·망·팩 단위는 신선식품만 쓸 수 있습니다.", "fresh_only")
            )
    if body.quantity_unit == "ea" and body.pack_count != 1:
        errors.append(
            _detail("pack_count", "개수 단위(ea)는 입수 1로 내용량에 개수를 적습니다.", "ea_pack")
        )
    if (body.base_quantity is None) != (body.base_unit is None):
        errors.append(_detail("base_unit", "기준량과 기준 단위는 함께 입력합니다.", "pair"))
    required = _REQUIRED_BASE.get(body.quantity_unit or "")
    effective = body.base_unit or category_unit
    if required is not None and effective is not None and required != effective:
        errors.append(
            _detail(
                "quantity_unit",
                f"기준 단위({effective})와 맞지 않는 단위입니다.",
                "incompatible_unit",
            )
        )
    return errors


def _after(cursor: str | None) -> tuple[str, uuid.UUID] | None:
    if not cursor:
        return None
    name, product_id = decode_cursor(cursor, ADMIN_CURSOR, ["str", "uuid"])
    assert isinstance(name, str) and isinstance(product_id, uuid.UUID)
    return name, product_id


def list_admin(
    conn: Conn, filters: dict[str, Any], cursor: str | None, limit: int
) -> tuple[list[Row], str | None]:
    rows = repository.list_admin(conn, filters, _after(cursor), limit + 1)
    return page(rows, limit, ADMIN_CURSOR, lambda r: [r["name"], r["id"]])


def get_admin_detail(conn: Conn, product_id: uuid.UUID) -> dict[str, object]:
    row = repository.get_admin(conn, product_id)
    if row is None:
        raise not_found()
    return {
        **row,
        "barcodes": repository.barcodes_of(conn, product_id),
        "aliases": repository.aliases_of(conn, product_id),
    }


def create(conn: Conn, body: ProductCreate) -> Row:
    early = spec_errors(body, None)
    if early:
        raise _invalid(early)
    group = repository.lock_group(conn, body.group_id)
    if group is None or group["active"] is not True:
        raise _invalid(
            [_detail("group_id", "존재하지 않거나 비활성인 상품군입니다.", "inactive_group")]
        )
    late = spec_errors(body, str(group["base_unit"]))
    if late:
        raise _invalid(late)
    values: dict[str, object] = body.model_dump(exclude={"attributes"})
    values["attributes"] = body.attributes.stored()
    with integrity_errors():
        product_id = repository.insert(conn, values)
    row = repository.get_admin(conn, product_id)
    assert row is not None
    return row


def update(conn: Conn, product_id: uuid.UUID, body: ProductUpdate) -> dict[str, object]:
    changes = body.changes()
    group_id = changes.get("group_id")
    if isinstance(group_id, uuid.UUID):
        current_category = repository.category_of(conn, product_id)
        if current_category is None:
            raise not_found()
        group = repository.lock_group(conn, group_id)
        if group is None or group["active"] is not True:
            raise _invalid(
                [_detail("group_id", "존재하지 않거나 비활성인 상품군입니다.", "inactive_group")]
            )
        if group["category_id"] != current_category:
            raise _invalid(
                [
                    _detail(
                        "group_id",
                        "같은 카테고리의 상품군으로만 옮길 수 있습니다.",
                        "other_category",
                    )
                ]
            )
    if changes:
        with integrity_errors():
            found = repository.update(conn, product_id, changes)
        if not found:
            raise not_found()
    return get_admin_detail(conn, product_id)


# ── 바코드·별칭 ──


def add_barcode(conn: Conn, product_id: uuid.UUID, body: BarcodeCreate) -> Row:
    if not repository.product_exists(conn, product_id):
        raise not_found()
    gtin = to_gtin(body.code)
    rule = RULES["product_barcodes_gtin_key"]
    with integrity_errors():
        for _ in range(BARCODE_INSERT_ATTEMPTS):
            try:
                # 세이브포인트: 중복이면 이 문장만 되돌리고 같은 트랜잭션에서 기존 연결을 찾는다
                with conn.transaction():
                    return repository.insert_barcode(conn, product_id, body.code)
            except psycopg.errors.UniqueViolation as exc:
                if exc.diag.constraint_name != "product_barcodes_gtin_key":
                    raise
            owner = repository.barcode_owner(conn, gtin)
            if owner is not None:
                detail = ErrorDetail(
                    loc=["body", rule.field],
                    message=rule.message,
                    type=rule.type,
                    product_id=owner,
                )
                raise AppError(409, rule.code, DEFAULT_MESSAGES[409], [detail])
            # 충돌한 연결이 조회 전에 지워졌다(다른 요청의 DELETE 커밋). 다시 시도한다
    # 재시도 중에도 계속 붙었다 떨어지는 경우.
    # 연결 상품을 확인하지 못했으므로 product_id는 넣지 않는다(계약)
    detail = ErrorDetail(
        loc=["body", rule.field],
        message="바코드 연결이 동시에 바뀌고 있습니다. 잠시 후 다시 시도해 주세요.",
        type="conflict_retry",
    )
    raise AppError(409, rule.code, DEFAULT_MESSAGES[409], [detail])


def remove_barcode(conn: Conn, product_id: uuid.UUID, barcode_id: uuid.UUID) -> None:
    if not repository.delete_barcode(conn, product_id, barcode_id):
        raise not_found()


def add_alias(conn: Conn, product_id: uuid.UUID, body: AliasCreate) -> Row:
    same_as_name = repository.name_key_matches(conn, product_id, body.alias)
    if same_as_name is None:
        raise not_found()
    if same_as_name:
        raise _invalid([_detail("alias", "상품 이름과 같은 별칭은 필요 없습니다.", "same_as_name")])
    with integrity_errors():
        return repository.insert_alias(conn, product_id, body.alias)


def remove_alias(conn: Conn, product_id: uuid.UUID, alias_id: uuid.UUID) -> None:
    if not repository.delete_alias(conn, product_id, alias_id):
        raise not_found()


# ── 공개 ──


def get_public(conn: Conn, product_id: uuid.UUID) -> Row:
    row = repository.get_public(conn, product_id)
    if row is None:
        raise not_found()
    return row


def get_public_by_barcode(conn: Conn, code: str) -> Row:
    try:
        raw = clean_barcode(code)
    except BarcodeError as exc:
        raise _invalid([_detail("code", exc.message, exc.type, where="path")]) from None
    row = repository.get_public_by_gtin(conn, to_gtin(raw))
    if row is None:
        raise not_found()
    return row
