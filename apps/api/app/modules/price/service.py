"""가격 입력·정정·철회·조회 (T08 공통 계약 D, 보완 1·2).

- 잠금: app/db/locks.py 순서(지역 → 마트 → 카테고리 → 상품군 → 상품 → 마트별 상품 → 행사).
  출처는 잠그지 않는다
- 중복: 같은 관측일(KST)·같은 내용의 현재 가격은
  DB 트리거 price_records_duplicate_current가 막는다(409)
- 멱등: 같은 키 + 같은 요청 → 기존 기록 200, 같은 키 + 다른 요청 → 409 idempotency_mismatch
- 40001·40P01 → 409 retry(transient_errors, 자동 재시도 없음)
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Literal

import psycopg

from app.core.cursor import decode_cursor
from app.core.errors import DEFAULT_MESSAGES, AppError, ErrorDetail
from app.core.listing import page
from app.db.connection import Conn, Row
from app.db.integrity import integrity_errors
from app.db.locks import StoreProductLock, lock_promotion, lock_store_product
from app.modules.price import repository
from app.modules.price.schemas import PriceBody, PriceCorrect, PriceCreate
from app.modules.price_source.repository import source_store
from app.modules.region.service import not_found

ADMIN_CURSOR = "admin-prices"
KST = timezone(timedelta(hours=9))
OBSERVED_MIN = datetime(2020, 1, 1, tzinfo=KST)
FUTURE_SKEW = timedelta(minutes=5)
# 실효 기준 단위별 허용 단위(T07 단위 호환). 단·망·팩은 환산하지 않아 어느 기준에도 허용
_DIMENSION = {"g": "g", "kg": "g", "mL": "mL", "L": "mL", "ea": "ea"}
_VALIDATION = "입력값이 올바르지 않습니다."

# 내용 열(정정 무변경 판정·멱등 비교·기간 확정 복사)
CONTENT_KEYS = (
    "price_type",
    "sale_price",
    "regular_price",
    "promotion_id",
    "source_id",
    "buy_count",
    "free_count",
    "conditions",
    "observed_at",
    "valid_from",
    "valid_until",
    "quantity",
    "quantity_unit",
    "pack_count",
)
# 요청에서 생략하면 서버가 채우는 열. 멱등 비교에서는 보낸 경우만 본다.
# 규격은 늘 상품에서 복사하고, 기간은 PROMOTION만 행사에서 복사한다(리뷰 1차 codex S1-3:
# 다른 유형의 기간은 요청 값 그대로이므로 생략·null도 내용이다)
_SPEC_FILLED = ("quantity", "quantity_unit", "pack_count")
_PERIOD = ("valid_from", "valid_until")


def detail(loc: list[str | int], message: str, kind: str, **extra: Any) -> ErrorDetail:
    return ErrorDetail(loc=loc, message=message, type=kind, **extra)


def invalid(details: list[ErrorDetail]) -> AppError:
    return AppError(422, "VALIDATION_ERROR", _VALIDATION, details)


def conflict(item: ErrorDetail) -> AppError:
    return AppError(409, "CONFLICT", DEFAULT_MESSAGES[409], [item])


def idempotency_mismatch() -> AppError:
    return conflict(
        detail(
            ["body", "idempotency_key"],
            "같은 멱등 키로 다른 내용의 요청이 이미 처리되었습니다. 새 키로 다시 제출하세요.",
            "idempotency_mismatch",
        )
    )


# ───────────────────────────── 검증 ─────────────────────────────


def observed_errors(observed_at: datetime, now: datetime) -> list[ErrorDetail]:
    loc: list[str | int] = ["body", "observed_at"]
    if observed_at > now + FUTURE_SKEW:
        return [detail(loc, "미래 시각은 관측 시각이 될 수 없습니다.", "future")]
    if observed_at < OBSERVED_MIN:
        return [detail(loc, "2020-01-01 이전 관측은 입력할 수 없습니다.", "range")]
    return []


def _rule_errors(body: PriceBody, now: datetime) -> list[ErrorDetail]:
    """DB를 보지 않는 규칙(유형·조건·시각)."""
    errors: list[ErrorDetail] = []
    kind = body.price_type
    if kind == "PROMOTION" and body.promotion_id is None:
        errors.append(detail(["body", "promotion_id"], "행사가는 행사가 필요합니다.", "missing"))
    if kind != "PROMOTION" and body.promotion_id is not None:
        errors.append(
            detail(
                ["body", "promotion_id"], "행사는 행사가(PROMOTION)에만 연결합니다.", "not_allowed"
            )
        )
    if kind == "MULTIBUY":
        for field in ("buy_count", "free_count"):
            if getattr(body, field) is None:
                errors.append(
                    detail(["body", field], "N+M 가격은 구매 수와 증정 수가 필요합니다.", "missing")
                )
    else:
        for field in ("buy_count", "free_count"):
            if getattr(body, field) is not None:
                errors.append(
                    detail(["body", field], "구매 수·증정 수는 N+M 가격에만 씁니다.", "not_allowed")
                )
    if body.regular_price is not None and body.regular_price < body.sale_price:
        errors.append(
            detail(["body", "regular_price"], "정상가는 판매가 이상이어야 합니다.", "below_sale")
        )
    cond = body.conditions
    loc_c: list[str | int] = ["body", "conditions"]
    if kind in ("MEMBER", "CARD") and cond.description is None:
        errors.append(
            detail([*loc_c, "description"], "회원가·카드가는 조건 설명이 필요합니다.", "missing")
        )
    if kind == "REGULAR" and cond.description is not None:
        errors.append(
            detail([*loc_c, "description"], "정상가에는 조건 설명을 넣지 않습니다.", "not_allowed")
        )
    if kind != "CARD" and cond.card_issuer is not None:
        errors.append(
            detail([*loc_c, "card_issuer"], "카드사는 카드가(CARD)에만 씁니다.", "not_allowed")
        )
    if kind == "BULK" and cond.bundle_quantity is None:
        errors.append(
            detail([*loc_c, "bundle_quantity"], "묶음 구매가는 묶음 수량이 필요합니다.", "missing")
        )
    if kind != "BULK" and cond.bundle_quantity is not None:
        errors.append(
            detail(
                [*loc_c, "bundle_quantity"],
                "묶음 수량은 묶음 구매가(BULK)에만 씁니다.",
                "not_allowed",
            )
        )
    errors += observed_errors(body.observed_at, now)
    if (
        body.valid_from is not None
        and body.valid_until is not None
        and body.valid_from >= body.valid_until
    ):
        errors.append(
            detail(["body", "valid_until"], "종료 시각은 시작 시각보다 늦어야 합니다.", "range")
        )
    return errors


def _spec(body: PriceBody, lock: StoreProductLock) -> tuple[dict[str, Any], list[ErrorDetail]]:
    """가격 규격. 규격 있는 상품은 상품 규격을 복사하고, 무규격 FRESH는 입력을 받는다."""
    errors: list[ErrorDetail] = []
    if lock.quantity is not None:
        assert lock.quantity_unit is not None
        product = (lock.quantity, lock.quantity_unit, lock.pack_count)
        given = (body.quantity, body.quantity_unit, body.pack_count)
        for field, mine, theirs in zip(
            ("quantity", "quantity_unit", "pack_count"), given, product, strict=True
        ):
            if mine is not None and mine != theirs:
                errors.append(
                    detail(
                        ["body", field],
                        "상품 규격과 다릅니다. 다른 규격이면 다른 상품입니다.",
                        "spec_mismatch",
                    )
                )
        values = {"quantity": product[0], "quantity_unit": product[1], "pack_count": product[2]}
        return values, errors
    if body.quantity is None:
        errors.append(
            detail(
                ["body", "quantity"], "무게·수량을 재서 파는 상품은 내용량이 필요합니다.", "missing"
            )
        )
    if body.quantity_unit is None:
        errors.append(detail(["body", "quantity_unit"], "내용량 단위가 필요합니다.", "missing"))
    elif body.quantity_unit in _DIMENSION and _DIMENSION[body.quantity_unit] != lock.base_unit:
        errors.append(
            detail(
                ["body", "quantity_unit"],
                f"기준 단위({lock.base_unit})와 맞지 않는 단위입니다.",
                "incompatible_unit",
            )
        )
    if body.quantity_unit == "ea" and (body.pack_count or 1) != 1:
        errors.append(
            detail(
                ["body", "pack_count"],
                "개수 단위(ea)는 입수 1로 내용량에 개수를 적습니다.",
                "ea_pack",
            )
        )
    values = {
        "quantity": body.quantity,
        "quantity_unit": body.quantity_unit,
        "pack_count": body.pack_count or 1,
    }
    return values, errors


def _resolve(
    conn: Conn, body: PriceBody, lock: StoreProductLock, inactive_loc: list[str | int]
) -> dict[str, Any]:
    """잠금 뒤 판정과 저장할 내용. 위반은 모아서 422 하나로 낸다."""
    if not lock.effective_active:
        raise invalid(
            [
                detail(
                    inactive_loc,
                    "비활성인 마트별 상품(또는 마트·지역·상품·상품군·카테고리)에는"
                    " 가격을 넣을 수 없습니다.",
                    "inactive",
                )
            ]
        )
    errors: list[ErrorDetail] = []
    values: dict[str, Any] = {
        "price_type": body.price_type,
        "sale_price": int(body.sale_price),
        "regular_price": int(body.regular_price) if body.regular_price is not None else None,
        "promotion_id": body.promotion_id,
        "source_id": body.source_id,
        "buy_count": body.buy_count,
        "free_count": body.free_count,
        "conditions": body.conditions.stored(),
        "observed_at": body.observed_at,
        "valid_from": body.valid_from,
        "valid_until": body.valid_until,
    }
    spec, spec_errors = _spec(body, lock)
    values.update(spec)
    errors.extend(spec_errors)
    if body.price_type == "PROMOTION" and body.promotion_id is not None:
        promotion = lock_promotion(conn, body.promotion_id)
        if promotion is None:
            errors.append(detail(["body", "promotion_id"], "존재하지 않는 행사입니다.", "missing"))
        elif promotion["store_id"] != lock.store_id:
            errors.append(
                detail(["body", "promotion_id"], "같은 마트의 행사가 아닙니다.", "other_store")
            )
        elif promotion["active"] is not True:
            errors.append(detail(["body", "promotion_id"], "비활성 행사입니다.", "inactive"))
        else:
            # 행사 기간을 복사한다. 다른 값을 보내면 422(행사 기간 불명이면 가격도 불명)
            for field in ("valid_from", "valid_until"):
                given = getattr(body, field)
                if given is not None and given != promotion[field]:
                    errors.append(
                        detail(["body", field], "행사 기간과 다릅니다.", "promotion_period")
                    )
                values[field] = promotion[field]
    exists, store = source_store(conn, body.source_id)
    if not exists:
        errors.append(detail(["body", "source_id"], "존재하지 않는 출처입니다.", "missing"))
    elif store is not None and store != lock.store_id:
        errors.append(
            detail(
                ["body", "source_id"],
                "이 마트의 출처나 공유 출처만 쓸 수 있습니다.",
                "source_store_mismatch",
            )
        )
    if errors:
        raise invalid(errors)
    return values


def _same_value(a: object, b: object) -> bool:
    if isinstance(a, Decimal) or isinstance(b, Decimal):
        return a is not None and b is not None and Decimal(str(a)) == Decimal(str(b))
    return a == b


def _matches_request(
    stored: Row,
    body: PriceBody,
    store_product_id: uuid.UUID | None,
    supersedes_id: uuid.UUID | None,
) -> bool:
    """같은 키의 기존 기록이 이 요청으로 만든 것인지(멱등 재요청)."""
    if store_product_id is not None and stored["store_product_id"] != store_product_id:
        return False
    if stored["supersedes_id"] != supersedes_id:
        return False
    requested: dict[str, object] = {
        "price_type": body.price_type,
        "sale_price": int(body.sale_price),
        "regular_price": int(body.regular_price) if body.regular_price is not None else None,
        "promotion_id": body.promotion_id,
        "source_id": body.source_id,
        "buy_count": body.buy_count,
        "free_count": body.free_count,
        "conditions": body.conditions.stored(),
        "observed_at": body.observed_at,
    }
    for field in _SPEC_FILLED:
        given = getattr(body, field)
        if given is not None:
            requested[field] = given
    for field in _PERIOD:
        given = getattr(body, field)
        if given is not None or body.price_type != "PROMOTION":
            requested[field] = given
    return all(_same_value(stored[k], v) for k, v in requested.items())


# ───────────────────────────── 쓰기 ─────────────────────────────

Created = tuple[Row, bool]


def _existing_by_key(
    conn: Conn,
    body: PriceBody,
    store_product_id: uuid.UUID | None,
    supersedes_id: uuid.UUID | None,
) -> Row | None:
    stored = repository.get_raw_by_key(conn, body.idempotency_key)
    if stored is None:
        return None
    if not _matches_request(stored, body, store_product_id, supersedes_id):
        raise idempotency_mismatch()
    row = repository.get_admin(conn, stored["id"])
    assert row is not None
    return row


def _duplicate(exc: psycopg.errors.UniqueViolation) -> AppError:
    text = exc.diag.message_detail or ""
    existing: uuid.UUID | None = None
    if text.startswith("existing_price_id="):
        try:
            existing = uuid.UUID(text.removeprefix("existing_price_id="))
        except ValueError:
            existing = None
    return conflict(
        detail(
            ["body", "sale_price"],
            "같은 날 같은 내용의 가격이 이미 있습니다. 기존 기록을 확인하세요.",
            "duplicate_price",
            existing_price_id=existing,
        )
    )


def _superseded(conn: Conn, price_id: uuid.UUID) -> AppError:
    return conflict(
        detail(
            ["path", "id"],
            "이미 정정된 기록입니다. 최신 정정본을 정정하거나 철회하세요.",
            "superseded",
            latest_price_id=repository.latest_in_chain(conn, price_id),
        )
    )


def _revoked() -> AppError:
    return conflict(
        detail(
            ["path", "id"],
            "철회된 기록은 정정할 수 없습니다. 새 가격으로 등록하세요.",
            "revoked",
        )
    )


def _insert(
    conn: Conn,
    values: dict[str, Any],
    body: PriceBody,
    store_product_id: uuid.UUID,
    supersedes_id: uuid.UUID | None,
) -> Created:
    try:
        with conn.transaction():  # 세이브포인트: 실패하면 이 INSERT만 되돌린다
            new_id = repository.insert(conn, values)
    except psycopg.errors.UniqueViolation as exc:
        name = exc.diag.constraint_name
        if name == "price_records_idempotency_key_key":
            # 같은 키의 동시 요청이 먼저 커밋했다
            stored = _existing_by_key(conn, body, store_product_id, supersedes_id)
            assert stored is not None
            return stored, False
        if name == "price_records_duplicate_current":
            raise _duplicate(exc) from None
        if name == "price_records_supersedes_id_key" and supersedes_id is not None:
            raise _superseded(conn, supersedes_id) from None
        mapped = _map(exc)
        raise mapped from None
    except psycopg.errors.IntegrityError as exc:
        if exc.diag.constraint_name == "price_records_supersedes_not_revoked":
            raise _revoked() from None
        raise _map(exc) from None
    row = repository.get_admin(conn, new_id)
    assert row is not None
    return row, True


def _map(exc: psycopg.errors.IntegrityError) -> Exception:
    try:
        with integrity_errors():
            raise exc
    except AppError as mapped:
        return mapped
    except psycopg.errors.IntegrityError:
        return exc


def _locked(conn: Conn, store_product_id: uuid.UUID, loc: list[str | int]) -> StoreProductLock:
    lock = lock_store_product(conn, store_product_id)
    if lock is None:
        raise invalid([detail(loc, "존재하지 않는 마트별 상품입니다.", "inactive")])
    return lock


def create(
    conn: Conn,
    body: PriceCreate,
    admin_id: uuid.UUID,
    now: datetime,
    collection_item_id: uuid.UUID | None = None,
) -> Created:
    """`collection_item_id`는 검수 품목을 공개할 때만(T17). 품목과 값이 같은지는 DB가 본다."""
    existing = _existing_by_key(conn, body, body.store_product_id, None)
    if existing is not None:
        return existing, False
    errors = _rule_errors(body, now)
    if errors:
        raise invalid(errors)
    lock = _locked(conn, body.store_product_id, ["body", "store_product_id"])
    values = _resolve(conn, body, lock, ["body", "store_product_id"])
    values.update(
        store_id=lock.store_id,
        store_product_id=lock.store_product_id,
        idempotency_key=body.idempotency_key,
        created_by=admin_id,
    )
    if collection_item_id is not None:
        values["collection_item_id"] = collection_item_id
    return _insert(conn, values, body, lock.store_product_id, None)


def _state_errors(conn: Conn, original: Row) -> None:
    if original["revoked_at"] is not None:
        raise _revoked()
    if original["superseded_at"] is not None:
        raise _superseded(conn, original["id"])


def correct(
    conn: Conn, price_id: uuid.UUID, body: PriceCorrect, admin_id: uuid.UUID, now: datetime
) -> Created:
    original = repository.get_raw(conn, price_id)
    if original is None:
        raise not_found()
    existing = _existing_by_key(conn, body, original["store_product_id"], price_id)
    if existing is not None:
        return existing, False
    _state_errors(conn, original)
    errors = _rule_errors(body, now)
    if errors:
        raise invalid(errors)
    lock = _locked(conn, original["store_product_id"], ["path", "id"])
    values = _resolve(conn, body, lock, ["path", "id"])
    # 보완 2 Q2: 모든 값(출처·관측 시각·행사 포함)이 원본과 같을 때만 무변경
    if all(_same_value(original[k], values[k]) for k in CONTENT_KEYS):
        raise conflict(
            detail(["body"], "원본과 같은 내용입니다. 바꿀 값을 입력하세요.", "no_change")
        )
    values.update(
        store_id=lock.store_id,
        store_product_id=lock.store_product_id,
        idempotency_key=body.idempotency_key,
        supersedes_id=price_id,
        created_by=admin_id,
    )
    return _insert(conn, values, body, lock.store_product_id, price_id)


def correct_for_period(
    conn: Conn,
    original: Row,
    promotion_id: uuid.UUID,
    valid_from: datetime,
    valid_until: datetime,
    idempotency_key: str,
    admin_id: uuid.UUID,
) -> uuid.UUID:
    """기간 확정: 원본을 새 행사·새 기간으로 정정한다(나머지 내용은 그대로).

    잠금·판정은 호출자가 한다.
    """
    values = {k: original[k] for k in CONTENT_KEYS}
    values.update(
        promotion_id=promotion_id,
        valid_from=valid_from,
        valid_until=valid_until,
        store_id=original["store_id"],
        store_product_id=original["store_product_id"],
        idempotency_key=idempotency_key,
        supersedes_id=original["id"],
        created_by=admin_id,
    )
    try:
        with conn.transaction():
            return repository.insert(conn, values)
    except psycopg.errors.UniqueViolation as exc:
        if exc.diag.constraint_name == "price_records_supersedes_id_key":
            raise _superseded(conn, original["id"]) from None
        raise _map(exc) from None
    except psycopg.errors.IntegrityError as exc:
        if exc.diag.constraint_name == "price_records_supersedes_not_revoked":
            raise _revoked() from None
        raise _map(exc) from None


def revoke(conn: Conn, price_id: uuid.UUID, reason: str, admin_id: uuid.UUID) -> Row:
    original = repository.get_raw(conn, price_id)
    if original is None:
        raise not_found()
    already = conflict(detail(["path", "id"], "이미 철회된 기록입니다.", "already_revoked"))
    if original["revoked_at"] is not None:
        raise already
    if original["superseded_at"] is not None:
        raise _superseded(conn, price_id)
    try:
        with conn.transaction():
            repository.revoke(conn, price_id, admin_id, reason)
    except psycopg.errors.IntegrityError as exc:
        # 동시에 들어온 철회·정정(T04 트리거가 원본 행 잠금 뒤 판정)
        name = exc.diag.constraint_name
        if name == "price_records_revoked_is_final":
            raise already from None
        if name == "price_records_revoke_not_superseded":
            raise _superseded(conn, price_id) from None
        raise _map(exc) from None
    row = repository.get_admin(conn, price_id)
    assert row is not None
    return row


# ───────────────────────────── 조회 ─────────────────────────────

State = Literal["current", "all"]


def list_admin(
    conn: Conn,
    filters: dict[str, Any],
    state: State,
    cursor: str | None,
    limit: int,
) -> tuple[list[Row], str | None]:
    if all(
        filters.get(k) is None
        for k in ("store_product_id", "store_id", "product_id", "promotion_id")
    ):
        raise invalid(
            [
                detail(
                    ["query", "store_id"],
                    "store_product_id·store_id·product_id·promotion_id 중 하나가 필요합니다.",
                    "filter_required",
                )
            ]
        )
    after = None
    if cursor:
        at, price_id = decode_cursor(cursor, ADMIN_CURSOR, ["timestamp", "uuid"])
        assert isinstance(at, datetime) and isinstance(price_id, uuid.UUID)
        after = (at, price_id)
    rows = repository.list_admin(conn, filters, state == "current", after, limit + 1)
    key: Callable[[Row], list[object]] = lambda r: [r["published_at"], r["id"]]  # noqa: E731
    return page(rows, limit, ADMIN_CURSOR, key)


def get_detail(conn: Conn, price_id: uuid.UUID) -> tuple[Row, list[Row]]:
    row = repository.get_admin(conn, price_id)
    if row is None:
        raise not_found()
    return row, repository.chain(conn, price_id)


def server_now() -> datetime:
    return datetime.now(UTC)
