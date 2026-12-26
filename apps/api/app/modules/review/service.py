"""검수(T16, docs/api/contract.md 5.12절)와 공개·검수 완료(T17, 5.13절).

모든 변경은 수집 행을 먼저 잠근다(FOR UPDATE, T14a 재시도·되돌리기·T11 취소와 같은 순서). 그래서
같은 수집의 검수 요청은 줄을 서고, 잠금 뒤에 읽은 품목 버전으로 판정한다. 승인은 검수 확정일 뿐
가격을 만들지 않는다(BR-005). 가격은 공개(`publish`)만 만든다.
"""

import uuid
from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal, cast

from pydantic import ValidationError

from app.core.cursor import decode_cursor
from app.core.errors import DEFAULT_MESSAGES, AppError, ErrorDetail
from app.core.fields import LABEL_MAX, clean_text
from app.core.listing import page
from app.db.connection import Conn, Row
from app.db.integrity import integrity_errors, transient_errors
from app.db.locks import lock_products, lock_store
from app.modules.admin.actor import admin_id
from app.modules.admin.repository import AdminUser
from app.modules.extraction import repository as extraction
from app.modules.extraction import review
from app.modules.extraction.service import item_view, not_found, read_snapshot
from app.modules.matching.rules import Spec, compare_spec
from app.modules.price import service as price_service
from app.modules.price.schemas import PriceCreate
from app.modules.review import repository
from app.modules.review.schemas import ApproveItem, ItemRef, ItemsPublish, ItemUpdate

Action = Literal["hold", "reject", "reopen"]

EDITABLE = ("PENDING_REVIEW", "HELD")
# 동작 → (목표 상태, 허용하는 지금 상태). 이미 목표 상태면 그대로 200. DB 트리거와 같은 표다
TRANSITIONS: dict[Action, tuple[str, tuple[str, ...]]] = {
    "hold": ("HELD", ("PENDING_REVIEW",)),
    "reject": ("REJECTED", EDITABLE),
    "reopen": ("PENDING_REVIEW", ("HELD", "REJECTED", "APPROVED")),
}

VERSION_MESSAGE = "그 사이 품목이 바뀌었습니다. 최신 내용을 다시 읽고 요청하세요."
PUBLISHED_MESSAGE = "이미 공개한 품목입니다. 고치려면 그 가격을 정정하거나 철회하세요."


def _conflict(*details: ErrorDetail) -> AppError:
    return AppError(409, "CONFLICT", DEFAULT_MESSAGES[409], details)


def _version_mismatch() -> AppError:
    return _conflict(
        ErrorDetail(loc=["body", "version"], message=VERSION_MESSAGE, type="version_mismatch")
    )


def _invalid_transition(message: str) -> AppError:
    return _conflict(
        ErrorDetail(loc=["path", "item_id"], message=message, type="invalid_transition")
    )


def _item_failure(
    where: list[str | int], item_id: uuid.UUID, kind: str, message: str
) -> ErrorDetail:
    return ErrorDetail(loc=["body", *where], message=message, type=kind, item_id=item_id)


def _lock(conn: Conn, collection_id: uuid.UUID) -> str:
    row = extraction.lock_collection(conn, collection_id)
    if row is None:
        raise not_found()
    return str(row["status"])


def _require_reviewable(status: str) -> None:
    if status != "PENDING_REVIEW":
        raise _conflict(
            ErrorDetail(
                loc=["path", "collection_id"],
                message="검수 대기(PENDING_REVIEW) 수집만 검수할 수 있습니다.",
                type="not_reviewable",
            )
        )


def _item(conn: Conn, collection_id: uuid.UUID, item_id: uuid.UUID) -> Row:
    rows = extraction.items(conn, collection_id, [item_id])
    if not rows:
        raise not_found()
    return rows[0]


def _locked_item(conn: Conn, collection_id: uuid.UUID, item_id: uuid.UUID, version: int) -> Row:
    _require_reviewable(_lock(conn, collection_id))
    row = _item(conn, collection_id, item_id)
    if row["version"] != version:
        raise _version_mismatch()
    if row["price_id"] is not None:
        raise _conflict(
            ErrorDetail(loc=["path", "item_id"], message=PUBLISHED_MESSAGE, type="published")
        )
    return row


def edit(
    conn: Conn,
    admin: AdminUser,
    collection_id: uuid.UUID,
    item_id: uuid.UUID,
    body: ItemUpdate,
) -> dict[str, object]:
    with transient_errors(), integrity_errors(), conn.transaction():
        actor = admin_id(conn, admin)
        row = _locked_item(conn, collection_id, item_id, body.version)
        if row["status"] not in EDITABLE:
            raise _invalid_transition("승인·반려한 품목은 되돌린 뒤 수정할 수 있습니다.")
        sent = body.changes()
        del sent["version"]
        # 관리자가 보낸 필드는 확인한 값이다(값이 같아도 불확실 표시를 지운다)
        sent["uncertain_fields"] = [f for f in row["uncertain_fields"] if f not in sent]
        changes = {k: v for k, v in sent.items() if v != row[k]}
        if changes:
            repository.update_items(conn, [item_id], actor, changes)
            row = _item(conn, collection_id, item_id)
        return item_view(row)


def transition(
    conn: Conn,
    admin: AdminUser,
    collection_id: uuid.UUID,
    item_id: uuid.UUID,
    version: int,
    action: Action,
) -> dict[str, object]:
    target, allowed = TRANSITIONS[action]
    with transient_errors(), conn.transaction():
        actor = admin_id(conn, admin)
        row = _locked_item(conn, collection_id, item_id, version)
        if row["status"] != target:
            if row["status"] not in allowed:
                raise _invalid_transition("지금 품목 상태에서는 할 수 없는 동작입니다.")
            repository.update_items(conn, [item_id], actor, {"status": target})
            row = _item(conn, collection_id, item_id)
        return item_view(row)


def approval_failures(
    refs: list[ApproveItem], rows: dict[uuid.UUID, Row], products: dict[uuid.UUID, Row]
) -> list[ErrorDetail]:
    """승인할 수 없는 이유 전부(품목마다 0개 이상). 비어 있으면 모두 승인할 수 있다.

    상품은 품목에 저장된 것이 아니라 요청이 고른 것으로 본다(products = 잠근 상품).
    """
    failures: list[ErrorDetail] = []

    def fail(index: int, field: str, kind: str, message: str) -> None:
        where: list[str | int] = ["items", index, field]
        failures.append(_item_failure(where, refs[index].item_id, kind, message))

    for index, ref in enumerate(refs):
        row = rows.get(ref.item_id)
        if row is None:
            fail(index, "item_id", "item_not_found", "이 수집의 품목이 아닙니다.")
        elif row["version"] != ref.version:
            fail(index, "version", "version_mismatch", VERSION_MESSAGE)
        elif row["status"] == "REJECTED":
            message = "반려한 품목은 되돌린 뒤 승인할 수 있습니다."
            fail(index, "item_id", "invalid_transition", message)
        elif row["status"] == "APPROVED":
            if row["matched_product_id"] != ref.product_id:
                message = "승인한 품목의 상품은 되돌린 뒤 바꿀 수 있습니다."
                fail(index, "product_id", "invalid_transition", message)
        else:
            product = products.get(ref.product_id)
            chosen = {
                **row,
                "matched_product_id": ref.product_id,
                "matched_active": product is not None and product["active"],
                "matched_quantity": product and product["quantity"],
            }
            for error in review.approval_errors(chosen):
                fail(index, error["field"], error["type"], "승인하기 전에 고쳐야 하는 값입니다.")
    return failures


def approve(
    conn: Conn, admin: AdminUser, collection_id: uuid.UUID, refs: list[ApproveItem]
) -> dict[str, object]:
    """관리자가 본 상품을 확정하고 승인한다. 전부 하거나 하나도 바꾸지 않는다."""
    ids = [ref.item_id for ref in refs]
    with transient_errors(), integrity_errors(), conn.transaction():
        actor = admin_id(conn, admin)
        _require_reviewable(_lock(conn, collection_id))
        rows = {row["id"]: row for row in extraction.items(conn, collection_id, ids)}
        # 판정부터 커밋까지 상품이 비활성으로 바뀌지 않게 잠근 뒤 활성 여부를 읽는다
        products = lock_products(conn, {ref.product_id for ref in refs})
        failures = approval_failures(refs, rows, products)
        if failures:
            raise _conflict(*failures)
        choices = [
            (ref.item_id, ref.product_id)
            for ref in refs
            if rows[ref.item_id]["matched_product_id"] != ref.product_id
        ]
        if choices:
            repository.select_products(conn, actor, choices)
        pending = [row["id"] for row in rows.values() if row["status"] != "APPROVED"]
        if pending:
            repository.update_items(conn, pending, actor, {"status": "APPROVED"})
        return {"items": [item_view(r) for r in extraction.items(conn, collection_id, ids)]}


def reject_collection(conn: Conn, admin: AdminUser, collection_id: uuid.UUID) -> dict[str, object]:
    with transient_errors(), conn.transaction():
        actor = admin_id(conn, admin)
        status = _lock(conn, collection_id)
        if status != "REJECTED":
            _require_reviewable(status)
            published = [
                _item_failure(["items"], row["id"], "published", PUBLISHED_MESSAGE)
                for row in extraction.items(conn, collection_id)
                if row["price_id"] is not None
            ]
            if published:
                raise _conflict(*published)
            repository.finish_collection(
                conn, collection_id, actor, "REJECTED", "COLLECTION_REJECT"
            )
        return read_snapshot(conn, collection_id)


# ───────────────────────────── 공개 (T17) ─────────────────────────────


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time(), price_service.KST)


def period(starts_on: date | None, ends_on: date | None) -> tuple[datetime | None, datetime | None]:
    """적힌 날짜 → [첫날 00:00, 마지막 날의 다음 날 00:00) KST. 모르는 쪽은 None."""
    return (
        None if starts_on is None else _midnight(starts_on),
        None if ends_on is None else _midnight(ends_on + timedelta(days=1)),
    )


def publish_failures(refs: list[ItemRef], rows: Mapping[uuid.UUID, Row]) -> list[ErrorDetail]:
    """가격을 만들어 보기 전에 아는 이유(품목마다 0~1개). 나머지는 가격 입력 규칙이 판정한다."""
    failures: list[ErrorDetail] = []
    for index, ref in enumerate(refs):
        row = rows.get(ref.item_id)
        if row is None:
            field, kind = "item_id", "item_not_found"
            message = "이 수집의 품목이 아닙니다."
        elif row["price_id"] is not None:
            field, kind, message = "item_id", "published", PUBLISHED_MESSAGE
        elif row["version"] != ref.version:
            field, kind, message = "version", "version_mismatch", VERSION_MESSAGE
        elif row["status"] != "APPROVED":
            field, kind = "item_id", "invalid_transition"
            message = "승인한 품목만 공개할 수 있습니다."
        elif (
            compare_spec(
                Spec(row["quantity"], row["quantity_unit"], row["pack_count"]),
                Spec(
                    row["matched_quantity"],
                    row["matched_quantity_unit"],
                    row["matched_pack_count"],
                ),
            )
            == "MISMATCH"
        ):
            field, kind = "quantity", "spec_mismatch"
            message = "상품 규격과 다릅니다. 되돌린 뒤 규격이나 상품을 고치세요."
        else:
            continue
        failures.append(_item_failure(["items", index, field], ref.item_id, kind, message))
    return failures


def _price_body(
    row: Row,
    body: ItemsPublish,
    store_product_id: uuid.UUID,
    source_id: uuid.UUID,
    promotion_id: uuid.UUID | None,
) -> PriceCreate:
    """승인한 품목 → 가격 입력. 직접 입력과 같은 검증을 거친다."""
    promotion = row["price_type"] == "PROMOTION"
    values: dict[str, object] = {
        "store_product_id": store_product_id,
        "source_id": source_id,
        "price_type": row["price_type"],
        "sale_price": str(int(row["sale_price"])),
        "regular_price": None if row["regular_price"] is None else str(int(row["regular_price"])),
        "buy_count": row["buy_count"],
        "free_count": row["free_count"],
        "conditions": {
            "description": (row["condition_description"] or "").strip() or None,
            "bundle_quantity": row["bundle_quantity"],
        },
        "observed_at": body.observed_at.isoformat(),
        "promotion_id": promotion_id if promotion else None,
        "idempotency_key": f"publish:{row['id']}",
    }
    # 행사가의 기간은 행사에서 복사된다. 정상가는 행사 기간과 무관하다
    if row["price_type"] not in ("PROMOTION", "REGULAR"):
        start, end = period(body.starts_on, body.ends_on)
        values["valid_from"] = start and start.isoformat()
        values["valid_until"] = end and end.isoformat()
    # 규격 있는 상품은 상품 규격을 복사한다(위에서 불일치를 막았다)
    if row["matched_quantity"] is None:
        values["quantity"] = format(row["quantity"], "f")
        values["quantity_unit"] = row["quantity_unit"]
        values["pack_count"] = row["pack_count"]
    return PriceCreate.model_validate(values)


# 가격 입력의 필드 → 품목 필드. 나머지는 이름이 같다
_ITEM_FIELD = {"store_product_id": "matched_product_id", "description": "condition_description"}


def _publish_item(
    conn: Conn,
    index: int,
    row: Row,
    price: PriceCreate,
    actor: uuid.UUID,
    now: datetime,
    inserted: dict[uuid.UUID, tuple[int, Row]],
) -> list[ErrorDetail]:
    try:
        record, created = price_service.create(
            conn, price, actor, now, collection_item_id=row["id"]
        )
        # 정상 재시도는 publication 조회에서 끝난다. 선조회·유일 키 경합 모두 신규 행만 허용한다.
        if not created:
            raise price_service.idempotency_mismatch()
        inserted[record["id"]] = (index, row)
    except AppError as exc:
        for detail in exc.details:
            if detail.existing_price_id is not None and detail.existing_price_id in inserted:
                other_index, other = inserted[detail.existing_price_id]
                # 두 행이 함께 롤백되므로 사라질 가격 id 대신 양쪽 품목을 표시한다.
                return [
                    _item_failure(
                        ["items", pos, "sale_price"],
                        current["id"],
                        "duplicate_in_batch",
                        f"{peer['item_no']}번 품목과 가격이 중복됩니다.",
                    )
                    for pos, current, peer in ((other_index, other, row), (index, row, other))
                ]
        return [
            d.model_copy(
                update={
                    "loc": ["body", "items", index, _ITEM_FIELD.get(str(d.loc[-1]), d.loc[-1])],
                    "item_id": row["id"],
                }
            )
            for d in exc.details
        ]
    return []


def _request(body: ItemsPublish) -> dict[str, object]:
    """멱등 비교용 요청 본문. 품목 순서와 관측 시각의 오프셋 표기는 내용이 아니다."""
    ordered = sorted(body.items, key=lambda ref: ref.item_id)
    return {
        **body.model_dump(mode="json", exclude={"idempotency_key"}),
        "items": [ref.model_dump(mode="json") for ref in ordered],
        "observed_at": body.observed_at.astimezone(UTC).isoformat(),
    }


def publish(
    conn: Conn, admin: AdminUser, collection_id: uuid.UUID, body: ItemsPublish, now: datetime
) -> dict[str, object]:
    """승인 품목을 가격 기록으로 만든다. 전부 하거나 하나도 만들지 않는다.

    잠금: 수집 → 지역 → 마트 → 카테고리 → 상품군 → 상품 → 마트별 상품 → 행사(app/db/locks.py 순서).
    """
    ids = [ref.item_id for ref in body.items]
    request = _request(body)
    with transient_errors(), integrity_errors(), conn.transaction():
        actor = admin_id(conn, admin)
        status = _lock(conn, collection_id)
        # 재요청은 상태보다 먼저 본다(응답을 잃은 사이 완료됐어도 같은 결과)
        stored = repository.publication(conn, body.idempotency_key)
        if stored is not None:
            if stored["collection_id"] != collection_id or stored["request"] != request:
                raise price_service.idempotency_mismatch()
            return {"items": [item_view(r) for r in extraction.items(conn, collection_id, ids)]}
        _require_reviewable(status)
        errors = price_service.observed_errors(body.observed_at, now)
        if errors:
            raise price_service.invalid(errors)
        rows = {row["id"]: row for row in extraction.items(conn, collection_id, ids)}
        failures = publish_failures(body.items, rows)
        if failures:
            raise _conflict(*failures)
        valid_from, valid_until = period(body.starts_on, body.ends_on)
        promoted = any(row["price_type"] == "PROMOTION" for row in rows.values())
        if promoted:
            missing = [
                field
                for field in ("promotion_title", "starts_on", "ends_on")
                if getattr(body, field) is None
            ]
            if missing:
                message = "행사가 품목을 공개하려면 행사 이름과 기간이 필요합니다."
                raise price_service.invalid(
                    [price_service.detail(["body", f], message, "missing") for f in missing]
                )

        source = repository.collection_source(conn, collection_id, actor)
        products = {row["matched_product_id"] for row in rows.values()}
        lock_store(conn, source["store_id"])
        lock_products(conn, products)
        store_products = repository.lock_store_products(conn, source["store_id"], list(products))
        promotion_id = None
        if promoted:
            assert body.promotion_title and valid_from and valid_until
            promotion_id = repository.collection_promotion(
                conn, source, body.promotion_title, valid_from, valid_until
            )
            if promotion_id is None:
                message = "같은 이름·기간의 비활성 행사가 있습니다."
                raise price_service.invalid(
                    [price_service.detail(["body", "promotion_title"], message, "inactive")]
                )
        inserted: dict[uuid.UUID, tuple[int, Row]] = {}
        for index, item_id in enumerate(ids):
            row = rows[item_id]
            store_product_id = store_products[row["matched_product_id"]]
            try:
                price = _price_body(row, body, store_product_id, source["id"], promotion_id)
            except ValidationError as exc:
                for error in exc.errors():
                    field = _ITEM_FIELD.get(str(error["loc"][-1]), str(error["loc"][-1]))
                    message = "가격 기록에 저장할 수 없는 값입니다. 되돌린 뒤 고치세요."
                    where: list[str | int] = ["items", index, field]
                    failures.append(_item_failure(where, item_id, error["type"], message))
                continue
            failures += _publish_item(conn, index, row, price, actor, now, inserted)
        if failures:
            raise _conflict(*failures)
        for row in rows.values():  # item_no 순: 한 상품에 이름이 여럿이면 먼저 나온 이름
            try:
                label = clean_text(row["product_name"], "마트 표기", LABEL_MAX)
            except ValueError:
                continue  # 라벨로 저장할 수 없는 이름(200자 초과·제어 문자)은 학습하지 않는다
            repository.learn_label(conn, store_products[row["matched_product_id"]], label)
        repository.insert_publication(conn, collection_id, body.idempotency_key, request, actor)
        return {"items": [item_view(r) for r in extraction.items(conn, collection_id, ids)]}


# ───────────────────────────── 검수 완료 (T17) ─────────────────────────────


def completion_failures(refs: list[ItemRef], rows: list[Row]) -> list[ErrorDetail]:
    """완료할 수 없는 이유 전부. refs(함께 반려할 품목)를 뺀 모든 품목이 공개 또는 반려여야 한다."""
    failures: list[ErrorDetail] = []
    by_id = {row["id"]: row for row in rows}
    for index, ref in enumerate(refs):
        row = by_id.get(ref.item_id)
        if row is None:
            field, kind = "item_id", "item_not_found"
            message = "이 수집의 품목이 아닙니다."
        elif row["version"] != ref.version:
            field, kind, message = "version", "version_mismatch", VERSION_MESSAGE
        elif row["status"] not in EDITABLE:
            field, kind = "item_id", "invalid_transition"
            message = "검수 대기·보류 품목만 완료와 함께 반려합니다."
        else:
            continue
        failures.append(_item_failure(["reject_items", index, field], ref.item_id, kind, message))
    listed = {ref.item_id for ref in refs}
    for row in rows:
        if row["id"] in listed:
            continue
        if row["status"] in EDITABLE:
            message = "아직 검수하지 않은 품목이 있습니다."
            failures.append(_item_failure(["reject_items"], row["id"], "open_item", message))
        elif row["status"] == "APPROVED" and row["price_id"] is None:
            message = "승인했지만 공개하지 않은 품목이 있습니다. 공개하거나 되돌려 반려하세요."
            failures.append(_item_failure(["reject_items"], row["id"], "unpublished_item", message))
    return failures


def complete(
    conn: Conn, admin: AdminUser, collection_id: uuid.UUID, reject_items: list[ItemRef]
) -> dict[str, object]:
    with transient_errors(), conn.transaction():
        actor = admin_id(conn, admin)
        status = _lock(conn, collection_id)
        if status != "COMPLETED":
            _require_reviewable(status)
            failures = completion_failures(reject_items, extraction.items(conn, collection_id))
            if failures:
                raise _conflict(*failures)
            if reject_items:
                ids = [ref.item_id for ref in reject_items]
                repository.update_items(conn, ids, actor, {"status": "REJECTED"})
            repository.finish_collection(
                conn, collection_id, actor, "COMPLETED", "COLLECTION_COMPLETE"
            )
        return read_snapshot(conn, collection_id)


# ───────────────────────────── 검수 이력 조회 (T19, 5.15) ─────────────────────────────

LOG_CURSOR = "admin-review-logs"
PRODUCT_KEY = "matched_product_id"


def _product_ids(values: object) -> set[uuid.UUID]:
    if not isinstance(values, dict):
        return set()
    raw = cast(dict[str, object], values).get(PRODUCT_KEY)
    try:
        return {uuid.UUID(raw)} if isinstance(raw, str) else set()
    except ValueError:
        return set()


def list_logs(
    conn: Conn, collection_id: uuid.UUID, cursor: str | None, limit: int
) -> tuple[list[dict[str, object]], str | None]:
    """검수 이력(5.15). 없는 수집은 404. 이름은 한 페이지에 한 번만 모아 읽는다(N+1 없음)."""
    after = None
    if cursor:
        (seq,) = decode_cursor(cursor, LOG_CURSOR, ["seq"])
        assert isinstance(seq, int)
        after = seq
    with transient_errors(), conn.transaction():
        conn.execute("set transaction isolation level repeatable read, read only")
        if not repository.collection_exists(conn, collection_id):
            raise not_found()
        rows, next_cursor = page(
            repository.list_logs(conn, collection_id, after, limit + 1),
            limit,
            LOG_CURSOR,
            lambda r: [r["seq"]],
        )
        ids = {
            pid
            for r in rows
            for pid in _product_ids(r["before_values"]) | _product_ids(r["after_values"])
        }
        names = repository.product_names(conn, sorted(ids)) if ids else {}
    logs: list[dict[str, object]] = []
    for r in rows:
        mentioned = _product_ids(r["before_values"]) | _product_ids(r["after_values"])
        logs.append({**r, "product_names": {str(pid): names.get(pid) for pid in sorted(mentioned)}})
    return logs, next_cursor
