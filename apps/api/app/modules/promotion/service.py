"""행사 등록·수정·기간 확정 (T08 공통 계약 C, 보완 1·2).

기간 확정(한 트랜잭션): (1) 같은 마트·출처·제목·설명으로 새 행사(기간 포함, replaces_id·confirm_key)
(2) 기존 행사의 현재 가격 각각을 새 행사·새 기간으로 정정 (3) 기존 행사 비활성화.
하나라도 실패하면 전부 롤백.
"""

import uuid
from datetime import datetime

from app.core.cursor import decode_cursor, invalid_cursor
from app.core.errors import AppError
from app.core.listing import page
from app.db.connection import Conn, Row
from app.db.integrity import integrity_errors
from app.db.locks import lock_promotion, lock_store, lock_store_product
from app.modules.price import repository as price_repository
from app.modules.price.service import (
    conflict,
    correct_for_period,
    detail,
    idempotency_mismatch,
    invalid,
)
from app.modules.price_source.repository import source_store
from app.modules.promotion import offers, repository
from app.modules.promotion.schemas import PeriodConfirm, PromotionCreate, PromotionUpdate
from app.modules.region.service import not_found

ADMIN_CURSOR = "admin-promotions"
PUBLIC_CURSOR = "promotions"
# 정정 가격의 멱등 키: "<확정 키 앞 최대 80자>:<원본 가격 id 36자>"(128자 이내, 보완 2 Q4)
DERIVED_KEY_PREFIX_MAX = 80


def _range_error(valid_from: datetime | None, valid_until: datetime | None) -> AppError | None:
    if valid_from is not None and valid_until is not None and valid_from >= valid_until:
        return invalid(
            [detail(["body", "valid_until"], "종료 시각은 시작 시각보다 늦어야 합니다.", "range")]
        )
    return None


def list_admin(
    conn: Conn,
    store_id: uuid.UUID | None,
    active: bool | None,
    current: bool,
    cursor: str | None,
    limit: int,
) -> tuple[list[Row], str | None]:
    after = None
    if cursor:
        at, promotion_id = decode_cursor(cursor, ADMIN_CURSOR, ["timestamp_or_null", "uuid"])
        assert at is None or isinstance(at, datetime)
        assert isinstance(promotion_id, uuid.UUID)
        after = (at, promotion_id)
    rows = repository.list_admin(conn, store_id, active, current, after, limit + 1)
    return page(rows, limit, ADMIN_CURSOR, lambda r: [r["valid_from"], r["id"]])


def get(conn: Conn, promotion_id: uuid.UUID) -> Row:
    row = repository.get_admin(conn, promotion_id)
    if row is None:
        raise not_found()
    return row


def create(conn: Conn, body: PromotionCreate) -> Row:
    error = _range_error(body.valid_from, body.valid_until)
    if error:
        raise error
    if lock_store(conn, body.store_id) is not True:
        raise invalid(
            [
                detail(
                    ["body", "store_id"],
                    "존재하지 않거나 비활성인 마트(또는 지역)입니다.",
                    "inactive",
                )
            ]
        )
    exists, store = source_store(conn, body.source_id)
    if not exists:
        raise invalid([detail(["body", "source_id"], "존재하지 않는 출처입니다.", "missing")])
    if store is not None and store != body.store_id:
        raise invalid(
            [
                detail(
                    ["body", "source_id"],
                    "이 마트의 출처나 공유 출처만 쓸 수 있습니다.",
                    "source_store_mismatch",
                )
            ]
        )
    with integrity_errors():
        new_id = repository.insert(conn, body.model_dump())
    return get(conn, new_id)


def update(conn: Conn, promotion_id: uuid.UUID, body: PromotionUpdate) -> Row:
    changes = body.changes()
    # 행사 행을 먼저 잠그고 대체 관계를 본다(리뷰 1차 codex S1-1).
    # 기간 확정이 먼저 잡았으면 그 커밋을 기다린 뒤 새 행사를 본다.
    # 확인을 놓쳐도 DB 트리거 promotions_replaced_stays_inactive가 막는다
    if lock_promotion(conn, promotion_id, for_update=True) is None:
        raise not_found()
    if changes.get("active") is True and repository.replaced_by(conn, promotion_id) is not None:
        raise invalid(
            [
                detail(
                    ["body", "active"],
                    "기간 확정으로 대체된 행사는 다시 활성화할 수 없습니다.",
                    "replaced",
                )
            ]
        )
    if changes:
        with integrity_errors():
            found = repository.update(conn, promotion_id, changes)
        if not found:
            raise not_found()
    return get(conn, promotion_id)


# ───────────────────────────── 기간 확정 ─────────────────────────────


def _replay(conn: Conn, promotion_id: uuid.UUID, body: PeriodConfirm) -> tuple[Row, int] | None:
    stored = repository.by_confirm_key(conn, body.idempotency_key)
    if stored is None:
        return None
    same = (
        stored["replaces_id"] == promotion_id
        and stored["valid_from"] == body.valid_from
        and stored["valid_until"] == body.valid_until
    )
    if not same:
        raise idempotency_mismatch()
    return get(conn, stored["id"]), repository.corrected_count(conn, stored["id"], promotion_id)


def _path_error(message: str, kind: str) -> AppError:
    return invalid([detail(["path", "id"], message, kind)])


def confirm_period(
    conn: Conn, promotion_id: uuid.UUID, body: PeriodConfirm, admin_id: uuid.UUID
) -> tuple[Row, int, bool]:
    """(새 행사, 정정 수, 새로 만들었는지)."""
    replay = _replay(conn, promotion_id, body)
    if replay is not None:
        return replay[0], replay[1], False
    error = _range_error(body.valid_from, body.valid_until)
    if error:
        raise error
    old = repository.get_raw(conn, promotion_id)
    if old is None:
        raise not_found()
    # 잠금 순서: 지역 → 마트 → (가격마다) 카테고리 → 상품군 → 상품 → 마트별 상품 → 행사
    if lock_store(conn, old["store_id"]) is not True:
        raise _path_error("비활성 마트(또는 지역)의 행사입니다.", "inactive")
    locked: dict[uuid.UUID, bool] = {}

    def lock_prices(prices: list[Row]) -> None:
        for price in prices:
            sp = price["store_product_id"]
            if sp not in locked:
                lock = lock_store_product(conn, sp)
                locked[sp] = lock is not None and lock.effective_active

    lock_prices(price_repository.current_for_promotion(conn, promotion_id))
    if lock_promotion(conn, promotion_id, for_update=True) is None:
        raise not_found()
    # 행사를 잠근 뒤 다시 본다: 같은 키의 동시 요청이 먼저 끝났거나,
    # 그 사이 가격이 더 붙었을 수 있다
    replay = _replay(conn, promotion_id, body)
    if replay is not None:
        return replay[0], replay[1], False
    old = repository.get_raw(conn, promotion_id)
    assert old is not None
    newer = repository.replaced_by(conn, promotion_id)
    if newer is not None:
        raise conflict(
            detail(
                ["path", "id"],
                "이미 기간을 확정한 행사입니다.",
                "already_confirmed",
                new_promotion_id=newer,
            )
        )
    if old["valid_from"] is not None or old["valid_until"] is not None:
        raise _path_error(
            "기간을 모르는 행사(시작·종료 모두 없음)만 확정합니다. 새 행사로 등록하세요.",
            "has_period",
        )
    if old["active"] is not True:
        raise _path_error("비활성 행사입니다.", "inactive")
    prices = price_repository.current_for_promotion(conn, promotion_id)
    # 잠그기 전에 없던 마트별 상품(행사를 잠갔으므로 더 늘지 않는다)
    lock_prices(prices)
    inactive = [p["id"] for p in prices if not locked[p["store_product_id"]]]
    if inactive:
        raise invalid(
            [
                detail(
                    ["body"],
                    "비활성인 마트별 상품의 가격이 있습니다."
                    " 비활성 매핑을 정리하거나 해당 가격을 철회한 뒤 다시 확정하세요.",
                    "inactive",
                    price_ids=inactive,
                )
            ]
        )
    with integrity_errors():
        new_id = repository.insert(
            conn,
            {
                "store_id": old["store_id"],
                "source_id": old["source_id"],
                "title": old["title"],
                "description": old["description"],
                "valid_from": body.valid_from,
                "valid_until": body.valid_until,
                "replaces_id": promotion_id,
                "confirm_key": body.idempotency_key,
            },
        )
    prefix = body.idempotency_key[:DERIVED_KEY_PREFIX_MAX]
    for price in prices:
        correct_for_period(
            conn,
            price,
            new_id,
            body.valid_from,
            body.valid_until,
            f"{prefix}:{price['id']}",
            admin_id,
        )
    repository.update(conn, promotion_id, {"active": False})
    return get(conn, new_id), len(prices), True


# ───────────────────────────── 공개(T21·T26) ─────────────────────────────

# 커서는 발급 조건에 묶는다(5.19). store 없는 5.14 커서는 모양·종류를 바꾸지 않는다
STORE_CURSOR = "store-promotions"
DETAIL_CURSOR = "promotion-items"


def _bound_after(
    cursor: str | None, kind: str, bound: uuid.UUID
) -> tuple[datetime, uuid.UUID] | None:
    """[조건 id, 종료, 가격 id] 커서. 다른 조건(마트·행사)에서 받은 커서는 400."""
    if not cursor:
        return None
    issued, at, price_id = decode_cursor(cursor, kind, ["uuid", "timestamp", "uuid"])
    if issued != bound:
        raise invalid_cursor()
    assert isinstance(at, datetime) and isinstance(price_id, uuid.UUID)
    return at, price_id


def _after(rows: list[Row], after: tuple[datetime, uuid.UUID] | None) -> list[Row]:
    return rows if after is None else [r for r in rows if offers.sort_key(r) > after]


def list_public(
    conn: Conn,
    region_code: str,
    now: datetime,
    cursor: str | None,
    limit: int,
    store_id: uuid.UUID | None = None,
) -> tuple[list[Row], str | None]:
    """5.14 목록. store_id가 있으면 같은 목록에서 그 마트 항목만 남긴다(5.19 (1)).

    없거나 비활성이거나 다른 지역인 마트는 목록에 항목이 없으므로 빈 목록이다.
    """
    if store_id is None:
        after = None
        if cursor:
            at, price_id = decode_cursor(cursor, PUBLIC_CURSOR, ["timestamp", "uuid"])
            assert isinstance(at, datetime) and isinstance(price_id, uuid.UUID)
            after = (at, price_id)
    else:
        after = _bound_after(cursor, STORE_CURSOR, store_id)
    if not repository.region_active(conn, region_code):
        raise not_found()
    rows = offers.select(repository.current_offers(conn, region_code, now), now)
    if store_id is None:
        return page(_after(rows, after), limit, PUBLIC_CURSOR, offers.sort_key)
    mine = [r for r in rows if r["store_id"] == store_id]
    return page(_after(mine, after), limit, STORE_CURSOR, lambda r: [store_id, *offers.sort_key(r)])


def get_public(
    conn: Conn,
    promotion_id: uuid.UUID,
    region_code: str,
    now: datetime,
    cursor: str | None,
    limit: int,
) -> tuple[Row, list[Row], str | None]:
    """5.19 (2) 행사 1건과 같은 기준 시각 5.14 목록 중 이 행사의 항목.

    종료·시작 전·기간 모름·비활성·대체된 행사, 비활성 마트·지역, 다른 지역, 없는 id는 모두 404다.
    """
    after = _bound_after(cursor, DETAIL_CURSOR, promotion_id)
    promotion = repository.get_public(conn, promotion_id, region_code, now)
    if promotion is None:
        raise not_found()
    rows = offers.select(repository.current_offers(conn, region_code, now), now)
    mine = [r for r in rows if r["promotion_id"] == promotion_id]
    items, next_cursor = page(
        _after(mine, after), limit, DETAIL_CURSOR, lambda r: [promotion_id, *offers.sort_key(r)]
    )
    return promotion, items, next_cursor
