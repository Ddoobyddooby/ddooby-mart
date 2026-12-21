"""AI 추출 구조 검증·검수 오류 (T13, docs/api/contract.md 5.7.3·5.7.4절, T13 테스트 전략 2절).

완전한 정상 응답에서 한 곳씩 바꾼다. 구조 오류는 강제 변환 없이 거부하고, 값 오류(범위·유형별
조건)는 구조상 통과한 뒤 검수 오류로 표시하며 값을 바꾸지 않는다.
"""

import copy
import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any, cast

import pytest

from app.modules.extraction.output import (
    ITEM_FIELDS,
    ExtractionOutput,
    StructureError,
    parse_output,
    response_schema,
)
from app.modules.extraction.review import document_errors, item_errors


def item(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "product_name": "신라면 120g",
        "brand": "농심",
        "quantity": 120,
        "quantity_unit": "g",
        "pack_count": 5,
        "barcode": "8801043014809",
        "price_type": "REGULAR",
        "sale_price": 4500,
        "regular_price": None,
        "buy_count": None,
        "free_count": None,
        "bundle_quantity": None,
        "condition_description": None,
        "evidence_images": [1],
        "uncertain_fields": [],
    }
    base.update(changes)
    return base


def response(*items: dict[str, Any], **document: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "store_name": "다산마트",
        "observed_at": "2026-12-21T10:30",
        "promotion_start": "2026-12-20",
        "promotion_end": "2026-12-27",
    }
    doc.update(document)
    return {"document": doc, "items": list(items) if items else [item()]}


def parse(data: object, images: int = 2) -> ExtractionOutput:
    return parse_output(json.dumps(data, ensure_ascii=False), images)


def as_row(output: ExtractionOutput, index: int = 0) -> dict[str, object]:
    """저장 뒤 읽은 행과 같은 모양(금액 numeric → Decimal, 수량 Decimal)."""
    values = output.items[index].model_dump()
    for key in ("sale_price", "regular_price"):
        if values[key] is not None:
            values[key] = Decimal(values[key])
    if values["quantity"] is not None:
        values["quantity"] = Decimal(repr(values["quantity"]))
    return values


def errors_for(**changes: Any) -> list[dict[str, str]]:
    return item_errors(as_row(parse(response(item(**changes)))))


# ═════════════════════════════ 구조 ═════════════════════════════


def test_valid_response_parses_without_changing_values() -> None:
    out = parse(response())
    assert out.items[0].sale_price == 4500 and out.items[0].quantity == 120.0
    assert out.document.store_name == "다산마트"


@pytest.mark.parametrize("field", ITEM_FIELDS)
def test_unreadable_item_field_is_explicit_null(field: str) -> None:
    """판독 불가는 그 값만 null. 다른 값·근거·불확실 필드는 그대로(보충 없음)."""
    out = parse(response(item(**{field: None}, uncertain_fields=["brand"])))
    assert getattr(out.items[0], field) is None
    assert out.items[0].evidence_images == [1] and out.items[0].uncertain_fields == ["brand"]


@pytest.mark.parametrize("field", ["store_name", "observed_at", "promotion_start", "promotion_end"])
def test_unreadable_document_field_is_null(field: str) -> None:
    out = parse(response(**{field: None}))
    assert getattr(out.document, field) is None


def _drop(key: str) -> Callable[[dict[str, Any]], None]:
    return lambda d: d["items"][0].pop(key)


STRUCTURE_BREAKS: dict[str, Callable[[dict[str, Any]], None]] = {
    "missing_item_key": _drop("brand"),  # 값 null과 다르다
    "missing_evidence": _drop("evidence_images"),
    "missing_document_key": lambda d: d["document"].pop("promotion_end"),
    "missing_document": lambda d: d.pop("document"),
    "extra_item_key": lambda d: d["items"][0].update(card_number="1234"),
    "extra_top_key": lambda d: d.update(publish=True),
    "items_object": lambda d: d.update(items={"0": d["items"][0]}),
    "count_bool": lambda d: d["items"][0].update(pack_count=True),
    "price_string": lambda d: d["items"][0].update(sale_price="4500"),
    "price_float": lambda d: d["items"][0].update(sale_price=4500.0),
    "price_huge": lambda d: d["items"][0].update(sale_price=2**53),
    "count_string": lambda d: d["items"][0].update(buy_count="2"),
    "quantity_string": lambda d: d["items"][0].update(quantity="120"),
    "quantity_bool": lambda d: d["items"][0].update(quantity=False),
    "quantity_huge": lambda d: d["items"][0].update(quantity=1e12),
    # 응답(DecimalStr 40자)으로 돌려줄 수 없는 값(1e-39 → "0." + 39자리 = 41자)
    "quantity_unrepresentable": lambda d: d["items"][0].update(quantity=1e-39),
    "quantity_unrepresentable_tiny": lambda d: d["items"][0].update(quantity=1e-40),
    "quantity_unrepresentable_negative": lambda d: d["items"][0].update(quantity=-1e-38),
    "unknown_price_type": lambda d: d["items"][0].update(price_type="DISCOUNT"),
    "lowercase_price_type": lambda d: d["items"][0].update(price_type="regular"),
    "name_number": lambda d: d["items"][0].update(product_name=123),
    "name_too_long": lambda d: d["items"][0].update(product_name="가" * 501),
    "name_nul": lambda d: d["items"][0].update(product_name="라면\x00"),
    "evidence_empty": lambda d: d["items"][0].update(evidence_images=[]),
    "evidence_zero": lambda d: d["items"][0].update(evidence_images=[0]),
    "evidence_outside": lambda d: d["items"][0].update(evidence_images=[3]),
    "evidence_duplicate": lambda d: d["items"][0].update(evidence_images=[1, 1]),
    "evidence_string": lambda d: d["items"][0].update(evidence_images=["1"]),
    "uncertain_unknown": lambda d: d["items"][0].update(uncertain_fields=["origin"]),
    "uncertain_duplicate": lambda d: d["items"][0].update(uncertain_fields=["brand", "brand"]),
    "observed_number": lambda d: d["document"].update(observed_at=20261221),
}


@pytest.mark.parametrize("name", sorted(STRUCTURE_BREAKS))
def test_structure_errors_are_strict(name: str) -> None:
    data = response(item(), item(product_name="둘째"))
    STRUCTURE_BREAKS[name](data)
    with pytest.raises(StructureError):
        parse(data, images=2)


def test_one_bad_item_fails_whole_response() -> None:
    """일부 정상 행을 먼저 살리지 않는다."""
    with pytest.raises(StructureError):
        parse(response(item(), item(sale_price="1")))


@pytest.mark.parametrize("text", ["", "   ", "{", "[]", "null", '{"document": null}', "not json"])
def test_broken_json_is_structure_error(text: str) -> None:
    with pytest.raises(StructureError):
        parse_output(text, 1)


def test_structure_error_has_no_response_text() -> None:
    secret = "sk-test-SECRET-in-response"
    with pytest.raises(StructureError) as raised:
        parse_output(json.dumps({"x": secret}), 1)
    assert secret not in repr(raised.value) and str(raised.value) == ""


def test_empty_items_is_structurally_valid() -> None:
    """빈 품목 배열은 구조상 맞다(서비스가 FAILED no_items로 기록)."""
    assert parse({"document": response()["document"], "items": []}).items == []


def test_evidence_may_reference_any_image_up_to_count() -> None:
    out = parse(response(item(evidence_images=[1, 10])), images=10)
    assert out.items[0].evidence_images == [1, 10]


@pytest.mark.parametrize("quantity", [1e-38, -1e-37, 0.1 + 0.2, 999999999999.9, -0.0])
def test_quantity_at_response_limit_is_kept_and_serializable(quantity: float) -> None:
    """구조 검증을 통과한 수량은 저장값(Decimal(repr))을 응답 DecimalStr로 돌려줄 수 있다(40자)."""
    from pydantic import TypeAdapter

    from app.core.money import DecimalStr

    out = parse(response(item(quantity=quantity)))
    stored = Decimal(repr(out.items[0].quantity))
    text = TypeAdapter(DecimalStr).dump_json(TypeAdapter(DecimalStr).validate_python(stored))
    assert len(text) - 2 <= 40  # 따옴표 제외


def test_integer_quantity_is_float_not_rejected() -> None:
    assert parse(response(item(quantity=1.5))).items[0].quantity == 1.5


# ═════════════════════════════ OpenAI 스키마 ═════════════════════════════


def _objects(node: object) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        obj = cast(dict[str, Any], node)
        if obj.get("type") == "object":
            found.append(obj)
        for value in obj.values():
            found += _objects(value)
    elif isinstance(node, list):
        for value in cast(list[object], node):
            found += _objects(value)
    return found


def test_response_schema_is_strict_mode_shaped() -> None:
    schema = response_schema()
    objects = _objects(schema)
    assert len(objects) == 3  # 최상위·문서·품목
    for obj in objects:
        assert obj["additionalProperties"] is False
        assert sorted(obj["required"]) == sorted(obj["properties"])
    text = json.dumps(schema)
    for banned in ("maxLength", "minimum", "maximum", "maxItems", "minItems", "title", "default"):
        assert f'"{banned}"' not in text


def test_schema_has_no_extracted_payment_or_origin_fields() -> None:
    props = response_schema()["$defs"]["ExtractedItem"]["properties"]
    assert set(props) == {*ITEM_FIELDS, "evidence_images", "uncertain_fields"}


# ═════════════════════════════ 검수 오류 ═════════════════════════════


def test_clean_item_has_no_review_errors() -> None:
    assert errors_for() == []


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1, []),
        (99_999_999, []),
        (0, [{"field": "sale_price", "type": "out_of_range"}]),
        (-1, [{"field": "sale_price", "type": "out_of_range"}]),
        (100_000_000, [{"field": "sale_price", "type": "out_of_range"}]),
        (None, [{"field": "sale_price", "type": "missing"}]),
    ],
)
def test_sale_price_boundaries(value: int | None, expected: list[dict[str, str]]) -> None:
    assert errors_for(sale_price=value) == expected


def test_review_error_keeps_value() -> None:
    out = parse(response(item(sale_price=0), item(sale_price=1200)))
    assert out.items[0].sale_price == 0 and out.items[1].sale_price == 1200
    assert item_errors(as_row(out, 1)) == []


@pytest.mark.parametrize(
    ("regular", "expected"),
    [
        (4500, []),
        (4501, []),
        (4499, [{"field": "regular_price", "type": "below_sale"}]),
        (0, [{"field": "regular_price", "type": "out_of_range"}]),
        (100_000_000, [{"field": "regular_price", "type": "out_of_range"}]),
        (None, []),
    ],
)
def test_regular_price_rules(regular: int | None, expected: list[dict[str, str]]) -> None:
    assert errors_for(regular_price=regular) == expected


def test_below_sale_not_compared_when_sale_out_of_range() -> None:
    assert errors_for(sale_price=100_000_000, regular_price=5000) == [
        {"field": "sale_price", "type": "out_of_range"}
    ]


@pytest.mark.parametrize(
    ("buy", "free", "expected"),
    [
        (2, 1, []),
        (1, 99, []),
        (99, 1, []),
        (None, 1, [{"field": "buy_count", "type": "missing"}]),
        (2, None, [{"field": "free_count", "type": "missing"}]),
        (0, 1, [{"field": "buy_count", "type": "out_of_range"}]),
        (2, 100, [{"field": "free_count", "type": "out_of_range"}]),
    ],
)
def test_multibuy_counts(buy: int | None, free: int | None, expected: list[dict[str, str]]) -> None:
    assert errors_for(price_type="MULTIBUY", buy_count=buy, free_count=free) == expected


@pytest.mark.parametrize(
    ("bundle", "expected"),
    [
        (2, []),
        (99, []),
        (1, [{"field": "bundle_quantity", "type": "out_of_range"}]),
        (100, [{"field": "bundle_quantity", "type": "out_of_range"}]),
        (None, [{"field": "bundle_quantity", "type": "missing"}]),
    ],
)
def test_bulk_bundle_quantity(bundle: int | None, expected: list[dict[str, str]]) -> None:
    assert errors_for(price_type="BULK", bundle_quantity=bundle) == expected


@pytest.mark.parametrize("kind", ["REGULAR", "CLEARANCE", "PROMOTION"])
def test_counts_not_allowed_on_other_types(kind: str) -> None:
    errors = errors_for(price_type=kind, buy_count=2, free_count=1, bundle_quantity=3)
    assert errors == [
        {"field": "buy_count", "type": "not_allowed"},
        {"field": "free_count", "type": "not_allowed"},
        {"field": "bundle_quantity", "type": "not_allowed"},
    ]


@pytest.mark.parametrize("kind", ["MEMBER", "CARD"])
@pytest.mark.parametrize("description", [None, "", "   "])
def test_member_card_need_description(kind: str, description: str | None) -> None:
    assert errors_for(price_type=kind, condition_description=description) == [
        {"field": "condition_description", "type": "missing"}
    ]


def test_card_with_description_is_fine() -> None:
    assert errors_for(price_type="CARD", condition_description="OO카드 결제 시") == []


def test_regular_with_description_not_allowed() -> None:
    assert errors_for(condition_description="1인 2개 한정") == [
        {"field": "condition_description", "type": "not_allowed"}
    ]


def test_unknown_price_type_is_missing_not_guessed() -> None:
    assert errors_for(price_type=None) == [{"field": "price_type", "type": "missing"}]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"quantity": 0}, [{"field": "quantity", "type": "out_of_range"}]),
        ({"quantity": -1.5}, [{"field": "quantity", "type": "out_of_range"}]),
        ({"quantity_unit": "개"}, [{"field": "quantity_unit", "type": "unknown_unit"}]),
        ({"pack_count": 0}, [{"field": "pack_count", "type": "out_of_range"}]),
        ({"pack_count": 1000}, [{"field": "pack_count", "type": "out_of_range"}]),
        ({"product_name": None}, [{"field": "product_name", "type": "missing"}]),
        ({"barcode": "8801043014808"}, [{"field": "barcode", "type": "invalid_check_digit"}]),
        ({"barcode": "12345"}, [{"field": "barcode", "type": "value_error"}]),
    ],
)
def test_spec_field_errors(changes: dict[str, Any], expected: list[dict[str, str]]) -> None:
    assert errors_for(**changes) == expected


def test_leading_zero_barcode_kept_as_text() -> None:
    out = parse(response(item(barcode="0012345678905")))
    assert out.items[0].barcode == "0012345678905"
    assert item_errors(as_row(out)) == []


@pytest.mark.parametrize(
    ("document", "expected"),
    [
        ({}, []),
        ({"observed_at": "2026-12-21"}, []),
        ({"observed_at": "2026-12-21T10:30"}, []),
        ({"observed_at": "2028-02-29"}, []),  # 윤일
        ({"observed_at": "12월 21일"}, [{"field": "observed_at", "type": "invalid_format"}]),
        *[
            ({"observed_at": bad}, [{"field": "observed_at", "type": "invalid_format"}])
            for bad in (
                "2026-12-21T10:30:15",  # 초 불허(계약 표기대로)
                "20261221",
                "2026-W51-1",
                "2026-12-21T10:30+09:00",
                "2026-12-21 10:30",
                "2026-12-21T10",
                "2026-12-21X10:30",
                "2026-12-21T24:00",
                "2027-02-29",
                "\uff12\uff10\uff12\uff16-12-21",  # 전각 숫자
                "2026-12-21\n",
            )
        ],
        *[
            ({"promotion_start": bad}, [{"field": "promotion_start", "type": "invalid_format"}])
            for bad in ("20261221", "2026-W51-1", "2026-12-21T00:00", "2026-1-5", "2027-02-29")
        ],
        ({"promotion_start": "2028-02-29", "promotion_end": "2028-03-01"}, []),
        ({"promotion_end": "2026-12-13", "promotion_start": "2026-12-13"}, []),
        ({"promotion_end": "2026-12-19"}, [{"field": "promotion_end", "type": "range"}]),
        ({"promotion_start": "12/20"}, [{"field": "promotion_start", "type": "invalid_format"}]),
        ({"promotion_start": None, "promotion_end": None, "observed_at": None}, []),
    ],
)
def test_document_errors(document: dict[str, Any], expected: list[dict[str, str]]) -> None:
    out = parse(response(**document))
    assert document_errors(out.document.model_dump()) == expected


def test_review_does_not_mutate_values() -> None:
    row = as_row(parse(response(item(sale_price=-5, price_type="MULTIBUY"))))
    before = copy.deepcopy(row)
    item_errors(row)
    assert row == before
