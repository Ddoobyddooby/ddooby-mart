"""검수 승인·공개·완료 조건과 요청 검증 (T16·T17, docs/api/contract.md 5.12·5.13절).

DB 없이 순수 규칙만 본다.
"""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.modules.extraction.review import approval_errors
from app.modules.review.schemas import (
    ApproveItem,
    CollectionComplete,
    ItemRef,
    ItemsApprove,
    ItemsPublish,
    ItemUpdate,
)
from app.modules.review.service import (
    approval_failures,
    completion_failures,
    period,
    publish_failures,
)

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
        "matched_quantity_unit": "g",
        "matched_pack_count": 1,
        "price_id": None,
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


# ═════════════════════════════ 공개·완료 (T17) ═════════════════════════════


def spec(quantity: int | None, unit: str | None, pack: int | None = 1) -> dict[str, Any]:
    value = None if quantity is None else Decimal(quantity)
    return {"quantity": value, "quantity_unit": unit, "pack_count": pack}


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, None),  # 품목에 규격이 없으면 상품 규격을 쓴다
        (spec(120, "g"), None),
        ({**spec(120, "g"), "matched_quantity": None}, None),  # 규격 없는 상품은 비교하지 않는다
        (spec(120, "g", None), None),  # 입수를 모르면 막지 않는다
        (spec(500, "g"), ("quantity", "spec_mismatch")),
        (spec(120, "mL"), ("quantity", "spec_mismatch")),
        (spec(120, "g", 5), ("quantity", "spec_mismatch")),
        ({"version": 2}, ("version", "version_mismatch")),
        ({"status": "PENDING_REVIEW"}, ("item_id", "invalid_transition")),
        ({"status": "REJECTED"}, ("item_id", "invalid_transition")),
        ({"price_id": uuid.uuid4()}, ("item_id", "published")),
    ],
)
def test_publish_failures(changes: dict[str, Any], expected: tuple[str, str] | None) -> None:
    target = row(**{"status": "APPROVED", **changes})
    got = publish_failures([ItemRef(item_id=target["id"], version=1)], {target["id"]: target})
    assert [(d.loc[3], d.type) for d in got] == ([] if expected is None else [expected])
    assert all(d.item_id == target["id"] for d in got)


def test_publish_failures_same_spec_in_other_unit() -> None:
    target = row(status="APPROVED", **spec(1, "kg"), matched_quantity=Decimal(1000))
    ref = ItemRef(item_id=target["id"], version=1)
    assert publish_failures([ref], {target["id"]: target}) == []
    assert [d.type for d in publish_failures([ref], {})] == ["item_not_found"]


def test_completion_needs_every_item_published_or_rejected() -> None:
    published = row(status="APPROVED", price_id=uuid.uuid4())
    rejected = row(status="REJECTED")
    pending, held, approved = row(), row(status="HELD"), row(status="APPROVED")
    assert completion_failures([], [published, rejected]) == []
    rows = [published, rejected, pending, held, approved]
    assert [(d.type, d.item_id) for d in completion_failures([], rows)] == [
        ("open_item", pending["id"]),
        ("open_item", held["id"]),
        ("unpublished_item", approved["id"]),
    ]
    refs = [ItemRef(item_id=r["id"], version=1) for r in (pending, held)]
    assert completion_failures(refs, rows[:4]) == []
    # 화면이 본 뒤 바뀐 품목·남은 품목이 아닌 것은 반려하지 않는다
    held["version"] = 2
    bad = [*refs, ItemRef(item_id=approved["id"], version=1), ItemRef(item_id=PRODUCT, version=1)]
    assert [(d.loc, d.type) for d in completion_failures(bad, rows)] == [
        (["body", "reject_items", 1, "version"], "version_mismatch"),
        (["body", "reject_items", 2, "item_id"], "invalid_transition"),
        (["body", "reject_items", 3, "item_id"], "item_not_found"),
    ]


def test_period_ends_at_next_midnight_kst() -> None:
    start, end = period(date(2026, 12, 30), date(2026, 12, 31))
    assert start is not None and start.isoformat() == "2026-12-30T00:00:00+09:00"
    assert end is not None and end.isoformat() == "2027-01-01T00:00:00+09:00"
    assert period(None, None) == (None, None)


def publish_body(**changes: Any) -> dict[str, Any]:
    return {
        "items": [{"item_id": str(uuid.uuid4()), "version": 1}],
        "observed_at": "2025-12-01T10:30:00+09:00",
        "idempotency_key": "test:publish",
        **changes,
    }


def test_publish_request_validation() -> None:
    ok = ItemsPublish.model_validate(publish_body(starts_on="2026-12-21", ends_on="2026-12-21"))
    assert ok.promotion_title is None
    ref = ok.items[0].model_dump(mode="json")
    bad_changes: list[dict[str, Any]] = [
        {"items": []},
        {"items": [ref, ref]},
        {"observed_at": "2025-12-01T10:30"},  # 오프셋 없음
        {"starts_on": "2026-12-21", "ends_on": "2026-12-20"},
        {"ends_on": "2100-01-01"},
        {"promotion_title": "  "},
        {"idempotency_key": "short"},
        {"sale_price": "100"},  # 값은 승인한 품목에서만 온다
    ]
    for bad in bad_changes:
        with pytest.raises(ValidationError):
            ItemsPublish.model_validate(publish_body(**bad))
    assert CollectionComplete.model_validate({}).reject_items == []
    with pytest.raises(ValidationError):
        CollectionComplete.model_validate({"reject_items": [ref, ref]})
