"""상품 서비스 (T07).

규격 검사 → 부모 잠금·실효 활성 확인 → 쓰기(제약 위반은 integrity.RULES로 매핑).
"""

import logging
import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import psycopg

from app.core.barcode import BarcodeError, clean_barcode, to_gtin
from app.core.cursor import KeyType, decode_cursor, invalid_cursor
from app.core.errors import DEFAULT_MESSAGES, AppError, ErrorDetail
from app.core.listing import page
from app.db.connection import Conn, Row
from app.db.integrity import RULES, integrity_errors
from app.modules.comparison.engine import FUTURE_SKEW, STALE_AFTER
from app.modules.product import repository, search
from app.modules.product.schemas import (
    AliasCreate,
    BarcodeCreate,
    ProductCreate,
    ProductUpdate,
)
from app.modules.promotion import offers
from app.modules.promotion import repository as promotion_repository
from app.modules.region.service import not_found

logger = logging.getLogger(__name__)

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


# ── 공개 검색(T22, contract 5.16절) ──

PUBLIC_CURSOR = "products"
_CURSOR_TYPES: list[KeyType] = ["str", "sort_order", "sort_order", "str", "uuid"]


def _search_cursor(cursor: str | None, expected: str) -> tuple[int, int, str, uuid.UUID] | None:
    if not cursor:
        return None
    issued, priced, rank, name, product_id = decode_cursor(cursor, PUBLIC_CURSOR, _CURSOR_TYPES)
    # 다른 조건(지역·검색어·카테고리·상품군)에서 받은 커서는 거부한다
    if issued != expected:
        raise invalid_cursor()
    assert isinstance(priced, int) and isinstance(rank, int)
    assert isinstance(name, str) and isinstance(product_id, uuid.UUID)
    return priced, rank, name, product_id


@dataclass(frozen=True)
class _RegionPrices:
    """상품들의 일반가 기록과 진행 중 행사. 공개 검색(5.16)과 관심 상품 조회(5.24)가 함께 쓴다."""

    records: dict[uuid.UUID, list[Row]]
    sources: dict[uuid.UUID, str]
    deals: dict[uuid.UUID, list[datetime]]  # 상품 → 행사 가격의 표시 기한

    def summarize(self, product: Row, now: datetime) -> tuple[dict[str, Any], datetime | None]:
        """응답 항목(`regular`·`on_deal` 포함)과 그 항목의 표시 기한."""
        own = [search.price_record(r) for r in self.records.get(product["id"], [])]
        regular = search.regular_summary(search.product_info(product), own, self.sources, now)
        deals = self.deals.get(product["id"], [])
        item = {
            **product,
            "regular": None if regular is None else regular.summary,
            "on_deal": bool(deals),
        }
        return item, search.earliest([None if regular is None else regular.refresh_at, *deals])


def _region_prices(
    conn: Conn, region: str, region_id: uuid.UUID, products: Iterable[Row], now: datetime
) -> _RegionPrices:
    """쿼리 2개: 일반가 기록 1 + 행사 가격 1(T21 선별 그대로)."""
    utc_now = now.astimezone(UTC)
    rows = repository.regular_records(
        conn,
        region_id,
        [p["id"] for p in products],
        utc_now - STALE_AFTER,
        utc_now + FUTURE_SKEW,
    )
    records: dict[uuid.UUID, list[Row]] = defaultdict(list)
    sources: dict[uuid.UUID, str] = {}
    for r in rows:
        records[r["product_id"]].append(r)
        sources[r["id"]] = r["source_type"]
    deals: dict[uuid.UUID, list[datetime]] = defaultdict(list)
    for offer in offers.select(promotion_repository.current_offers(conn, region, now), now):
        deals[offer["product_id"]].append(offer["display_until"])
    return _RegionPrices(records, sources, deals)


def lookup_public(
    conn: Conn, region: str, product_ids: Sequence[uuid.UUID], now: datetime
) -> dict[str, Any]:
    """기기에 저장한 상품들의 지금 이름과 가격 요약(contract 5.24). 요청 순서 그대로 전부 낸다.

    쿼리 수는 상품 수와 무관하다: 지역 1 + 상품 1 + 일반가 기록 1 + 행사 가격 1.
    요청한 상품 id는 로그에 남기지 않는다.
    """
    found = repository.region_id(conn, region)
    if found is None:
        raise not_found()
    products = {p["id"]: p for p in repository.active_products(conn, product_ids)}
    prices = _region_prices(conn, region, found, products.values(), now)
    items: list[dict[str, Any]] = []
    deadlines: list[datetime | None] = []
    for product_id in product_ids:
        product = products.get(product_id)
        if product is None:
            items.append({"product_id": product_id, "status": "UNAVAILABLE", "product": None})
            continue
        summary, until = prices.summarize(product, now)
        items.append({"product_id": product_id, "status": "OK", "product": summary})
        deadlines.append(until)
    return {"as_of": now, "refresh_at": search.earliest(deadlines), "items": items}


def search_public(
    conn: Conn,
    region: str,
    filters: dict[str, Any],
    now: datetime,
    cursor: str | None,
    limit: int,
) -> dict[str, Any]:
    """filters: q(정리한 검색어 또는 None)·category(code)·group(id).

    쿼리 수는 상품 수와 무관하다: 지역 1 + 후보 1 + 일반가 기록 1 + 행사 가격 1(T21 선별 그대로).
    """
    query = search.parse_query(filters["q"])
    expected = search.fingerprint(region, filters["q"], filters["category"], filters["group"])
    after = _search_cursor(cursor, expected)
    found = repository.region_id(conn, region)
    if found is None:
        raise not_found()
    page_meta: dict[str, Any] = {
        "as_of": now,
        "query_kind": query.kind,
        "barcode_issue": query.barcode_issue,
    }
    if query.barcode_issue is not None:
        return {**page_meta, "items": [], "next_cursor": None, "refresh_at": None}

    candidates = repository.search_candidates(
        conn,
        {
            "q": query.text,
            "category": filters["category"],
            "group": filters["group"],
            "gtin": query.gtin,
        },
        list(query.words),
    )
    prices = _region_prices(conn, region, found, candidates, now)

    rows: list[dict[str, Any]] = []
    for c in candidates:
        # 기록 객체는 필요할 때 만든다(정렬용 유무 확인은 첫 후보에서 멈춘다)
        own = (search.price_record(r) for r in prices.records.get(c["id"], []))
        rows.append(
            {
                **c,
                "has_regular": search.has_regular(search.product_info(c), own, now),
                "on_deal": c["id"] in prices.deals,
            }
        )
    rows.sort(key=search.sort_key)
    if after is not None:
        rows = [r for r in rows if search.sort_key(r) > after]
    selected, next_cursor = page(
        rows, limit, PUBLIC_CURSOR, lambda r: [expected, *search.sort_key(r)]
    )
    # 요약 값(T09 compare)은 응답에 싣는 상품에만 계산한다. 유무는 위 has_regular와 같다
    items: list[dict[str, Any]] = []
    deadlines: list[datetime | None] = []
    for row in selected:
        item, until = prices.summarize(row, now)
        if (item["regular"] is not None) != row["has_regular"]:
            # 두 판정은 같은 엔진 함수를 쓰므로 어긋나지 않는다(테스트로 고정). 어긋나도 응답은
            # 표시 값(compare)을 따르고 목록 전체를 실패시키지 않는다(리뷰 S3-1)
            logger.warning("search_regular_mismatch product_id=%s", item["id"])
        items.append(item)
        deadlines.append(until)
    refresh_at = search.earliest(deadlines)
    return {**page_meta, "items": items, "next_cursor": next_cursor, "refresh_at": refresh_at}
