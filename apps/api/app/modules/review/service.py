"""검수: 품목 수정·보류·반려·되돌리기·승인, 수집 반려 (T16, docs/api/contract.md 5.12절).

모든 변경은 수집 행을 먼저 잠근다(FOR UPDATE, T14a 재시도·되돌리기·T11 취소와 같은 순서). 그래서
같은 수집의 검수 요청은 줄을 서고, 잠금 뒤에 읽은 품목 버전으로 판정한다. 승인은 검수 확정일 뿐
가격을 만들지 않는다(공개는 T17, BR-005).
"""

import uuid
from typing import Literal

from app.core.errors import DEFAULT_MESSAGES, AppError, ErrorDetail
from app.db.connection import Conn, Row
from app.db.integrity import integrity_errors, transient_errors
from app.db.locks import lock_products
from app.modules.admin.actor import admin_id
from app.modules.admin.repository import AdminUser
from app.modules.extraction import repository as extraction
from app.modules.extraction import review
from app.modules.extraction.service import item_view, not_found, read_snapshot
from app.modules.review import repository
from app.modules.review.schemas import ApproveItem, ItemUpdate

Action = Literal["hold", "reject", "reopen"]

EDITABLE = ("PENDING_REVIEW", "HELD")
# 동작 → (목표 상태, 허용하는 지금 상태). 이미 목표 상태면 그대로 200. DB 트리거와 같은 표다
TRANSITIONS: dict[Action, tuple[str, tuple[str, ...]]] = {
    "hold": ("HELD", ("PENDING_REVIEW",)),
    "reject": ("REJECTED", EDITABLE),
    "reopen": ("PENDING_REVIEW", ("HELD", "REJECTED", "APPROVED")),
}

VERSION_MESSAGE = "그 사이 품목이 바뀌었습니다. 최신 내용을 다시 읽고 요청하세요."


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
        failures.append(
            ErrorDetail(
                loc=["body", "items", index, field],
                message=message,
                type=kind,
                item_id=refs[index].item_id,
            )
        )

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
            repository.reject_collection(conn, collection_id, actor)
        return read_snapshot(conn, collection_id)
