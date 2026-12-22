"""검수 승인 조건·요청 검증 (T16, docs/api/contract.md 5.12절). DB 없이 순수 규칙만 본다."""

import uuid
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.modules.extraction.review import approval_errors
from app.modules.review.schemas import ApproveItem, ItemsApprove, ItemUpdate
from app.modules.review.service import approval_failures

PRODUCT = uuid.uuid4()


def row(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": uuid.uuid4(),
        "version": 1,
        "status": "PENDING_REVIEW",
        "product_name": "신라면",
        "price_type": "REGULAR",
        "sale_price": Decimal(4500),
        "matched_product_id": PRODUCT,
        "matched_active": True,
        "matched_quantity": Decimal(120),
    }
    for field in (
        "brand",
        "quantity",
        "quantity_unit",
        "pack_count",
        "barcode",
        "regular_price",
        "buy_count",
        "free_count",
        "bundle_quantity",
        "condition_description",
    ):
        base[field] = None
    return {**base, **changes}


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, []),
        ({"barcode": "12345"}, []),  # 바코드 오류는 막지 않는다
        ({"product_name": ""}, [("product_name", "missing")]),
        ({"product_name": " \u3000 "}, [("product_name", "missing")]),
        ({"sale_price": None}, [("sale_price", "missing")]),
        ({"sale_price": Decimal(0)}, [("sale_price", "out_of_range")]),
        ({"price_type": None}, [("price_type", "missing")]),
        ({"matched_product_id": None}, [("matched_product_id", "missing")]),
        ({"matched_active": False}, [("matched_product_id", "inactive")]),
        (
            {"matched_quantity": None},
            [("quantity", "missing"), ("quantity_unit", "missing")],
        ),
        ({"matched_quantity": None, "quantity": Decimal(300), "quantity_unit": "g"}, []),
    ],
)
def test_approval_errors(changes: dict[str, Any], expected: list[tuple[str, str]]) -> None:
    assert [(e["field"], e["type"]) for e in approval_errors(row(**changes))] == expected


def test_approval_failures_name_every_blocked_item() -> None:
    ok, held, approved = row(), row(status="HELD"), row(status="APPROVED", sale_price=None)
    stale, rejected, broken = row(version=3), row(status="REJECTED"), row(sale_price=None)
    rows = {r["id"]: r for r in (ok, held, approved, stale, rejected, broken)}
    unknown = uuid.uuid4()
    products = {PRODUCT: {"active": True, "quantity": Decimal(120)}}
    refs = [ApproveItem(item_id=i, version=1, product_id=PRODUCT) for i in (*rows, unknown)]
    got = [(d.loc, d.type, d.item_id) for d in approval_failures(refs, rows, products)]
    assert got == [
        (["body", "items", 3, "version"], "version_mismatch", stale["id"]),
        (["body", "items", 4, "item_id"], "invalid_transition", rejected["id"]),
        (["body", "items", 5, "sale_price"], "missing", broken["id"]),
        (["body", "items", 6, "item_id"], "item_not_found", unknown),
    ]


@pytest.mark.parametrize(
    ("item", "product", "expected"),
    [
        # 저장된 상품·활성 여부가 아니라 요청이 고른, 잠근 상품으로 판정한다
        ({"matched_product_id": None, "matched_active": None}, {"active": True}, []),
        ({"matched_active": True}, {"active": False}, [("matched_product_id", "inactive")]),
        ({"matched_active": True}, None, [("matched_product_id", "inactive")]),
        (
            {},
            {"active": True, "quantity": None},
            [("quantity", "missing"), ("quantity_unit", "missing")],
        ),
        ({"status": "APPROVED"}, None, []),
        (
            {"status": "APPROVED", "matched_product_id": uuid.uuid4()},
            {"active": True},
            [("product_id", "invalid_transition")],
        ),
    ],
)
def test_approval_uses_requested_product(
    item: dict[str, Any], product: dict[str, Any] | None, expected: list[tuple[str, str]]
) -> None:
    target = row(**item)
    products = {} if product is None else {PRODUCT: {"quantity": Decimal(120), **product}}
    refs = [ApproveItem(item_id=target["id"], version=1, product_id=PRODUCT)]
    got = approval_failures(refs, {target["id"]: target}, products)
    assert [(d.loc[3], d.type) for d in got] == expected


@pytest.mark.parametrize(
    "body",
    [
        {},  # version 없음
        {"version": None},
        {"version": 1, "sale_price": "0"},
        {"version": 1, "sale_price": 4500},  # 금액은 문자열
        {"version": 1, "barcode": "12345"},
        {"version": 1, "evidence_images": [1]},  # 근거는 고치지 않는다
        {"version": 1, "status": "APPROVED"},
    ],
)
def test_item_update_rejects(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ItemUpdate.model_validate(body)


def test_item_update_keeps_only_sent_fields() -> None:
    body = ItemUpdate.model_validate({"version": 2, "regular_price": None, "sale_price": "990"})
    assert body.changes() == {"version": 2, "regular_price": None, "sale_price": Decimal(990)}


def test_approve_rejects_duplicates_and_empty() -> None:
    ref = {"item_id": str(uuid.uuid4()), "version": 1, "product_id": str(PRODUCT)}
    no_product = {k: v for k, v in ref.items() if k != "product_id"}
    for items in ([], [ref, ref], [no_product]):
        with pytest.raises(ValidationError):
            ItemsApprove.model_validate({"items": items})
