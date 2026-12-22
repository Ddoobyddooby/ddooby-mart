# ruff: noqa: F811 — T11 픽스처(collector·env)를 가져와 같은 이름의 인자로 쓴다
"""매칭 추천 API를 실제 DB로 확인 (T15, docs/api/contract.md 5.10절).

수집은 T13 경로(Mock provider)로 `PENDING_REVIEW`까지 만든다. 상품·바코드·별칭·마트별 상품은 이
테스트가 고유 태그 이름으로 넣고 끝에 지운다(공유 DB의 다른 상품과 이름이 겹치지 않게).
비관리자 거부는 `tests/test_admin_me.py::test_every_admin_route_requires_token`이 모든 관리자 경로에
대해 확인한다(이 경로도 admin_api에 붙는다).
"""

import secrets
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pytest

from app.modules.extraction.provider import MockFailure
from tests.db.test_collection_api import (  # noqa: F401 — 픽스처(collector·env)를 쓴다
    C,
    Env,
    collector,  # pyright: ignore[reportUnusedImport]
    delete_published,
    env,  # pyright: ignore[reportUnusedImport]
    err,
)
from tests.db.test_collection_api import pytestmark as collection_pytestmark
from tests.db.test_extraction_api import (
    extractor,
    item,
    ready_flyer,
    response,
    start,
    to_processing,
)

pytestmark = collection_pytestmark


def ean13(prefix: str) -> str:
    body = prefix + "".join(secrets.choice("0123456789") for _ in range(12 - len(prefix)))
    total = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(body))
    return body + str((10 - total % 10) % 10)


def fullwidth(text: str) -> str:
    return "".join(chr(ord(ch) + 0xFEE0) if "!" <= ch <= "~" else ch for ch in text)


@dataclass
class Catalog:
    tag: str
    other_store: uuid.UUID
    ids: dict[str, uuid.UUID]
    labels: dict[str, uuid.UUID]  # 상품 키 → env 마트의 store_product id
    barcode: str

    def name(self, key: str) -> str:
        return f"T15{self.tag}{key}"


@pytest.fixture
def catalog(env: Env) -> Iterator[Catalog]:
    tag = secrets.token_hex(4)
    ids: dict[str, uuid.UUID] = {}
    labels: dict[str, uuid.UUID] = {}
    barcode = ean13("880")

    def n(key: str) -> str:
        return f"T15{tag}{key}"

    with env.migration_connect() as conn:

        def one(query: Any, params: tuple[object, ...]) -> uuid.UUID:
            row = conn.execute(query, params).fetchone()
            assert row is not None
            return uuid.UUID(str(row[0]))

        category = one(
            "insert into app.categories (code, name, base_quantity, base_unit)"
            " values (%s, %s, 100, 'g') returning id",
            (f"t15-{tag}", f"매칭{tag}"),
        )
        off_category = one(
            "insert into app.categories (code, name, base_quantity, base_unit, active)"
            " values (%s, %s, 100, 'g', false) returning id",
            (f"t15-off-{tag}", f"매칭끔{tag}"),
        )
        group = one(
            "insert into app.product_groups (category_id, name) values (%s, %s) returning id",
            (category, f"매칭군{tag}"),
        )
        off_group = one(
            "insert into app.product_groups (category_id, name, active)"
            " values (%s, %s, false) returning id",
            (category, f"매칭끈군{tag}"),
        )
        group_in_off = one(
            "insert into app.product_groups (category_id, name) values (%s, %s) returning id",
            (off_category, f"매칭군{tag}"),
        )
        other_store = one(
            "insert into app.stores (region_id, name) values (%s, %s) returning id",
            (env.region_id, f"다른마트{tag}"),
        )

        def product(key: str, group_id: uuid.UUID, qty: int = 120, pack: int = 5) -> None:
            ids[key] = one(
                "insert into app.products (group_id, product_type, name, quantity, quantity_unit,"
                " pack_count) values (%s, 'STANDARD', %s, %s, 'g', %s) returning id",
                (group_id, n(key), Decimal(qty), pack),
            )

        product("알파", group)  # 바코드
        product(" Beta 라면", group, 1000, 1)  # 이름 키(공백·대소문자·전각)
        product("델타", group)  # 별칭
        product("라벨상품원본", group)  # env 마트 라벨
        product("다른마트상품", group)  # 다른 마트 라벨만
        product("꺼진군", off_group)
        product("꺼진카테고리", group_in_off)
        conn.execute(
            "insert into app.product_barcodes (product_id, raw_code) values (%s, %s)",
            (ids["알파"], barcode),
        )
        conn.execute(
            "insert into app.product_aliases (product_id, alias) values (%s, %s)",
            (ids["델타"], n("델타별칭")),
        )
        labels["라벨상품원본"] = one(
            "insert into app.store_products (store_id, product_id, store_label)"
            " values (%s, %s, %s) returning id",
            (env.store_id, ids["라벨상품원본"], n("마트표기")),
        )
        conn.execute(
            "insert into app.store_products (store_id, product_id, store_label)"
            " values (%s, %s, %s)",
            (other_store, ids["다른마트상품"], n("다른마트표기")),
        )
    try:
        yield Catalog(tag, other_store, ids, labels, barcode)
    finally:
        products = list(ids.values())
        with env.migration_connect() as conn:
            delete_published(conn, [env.store_id, str(other_store)])
            # 이 상품으로 확정한 검수 품목(T16, FK restrict)
            conn.execute(
                "delete from app.review_logs where item_id in"
                " (select id from app.collection_items where matched_product_id = any(%s))",
                (products,),
            )
            conn.execute(
                "delete from app.collection_items where matched_product_id = any(%s)", (products,)
            )
            conn.execute("delete from app.store_products where product_id = any(%s)", (products,))
            conn.execute("delete from app.product_aliases where product_id = any(%s)", (products,))
            conn.execute("delete from app.product_barcodes where product_id = any(%s)", (products,))
            conn.execute("delete from app.products where id = any(%s)", (products,))
            conn.execute(
                "delete from app.product_groups where id = any(%s)",
                ([group, off_group, group_in_off],),
            )
            conn.execute(
                "delete from app.categories where id = any(%s)", ([category, off_category],)
            )
            conn.execute("delete from app.stores where id = %s", (other_store,))


def reviewed(env: Env, *items: dict[str, Any]) -> str:
    cid, _ = ready_flyer(env)
    with extractor(env, response(*items)):
        r = start(env, cid)
    assert r.status_code == 200 and r.json()["status"] == "PENDING_REVIEW", r.text
    return cid


def matches(env: Env, cid: str) -> list[dict[str, Any]]:
    r = env.client.get(f"{C}/{cid}/matches")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["collection_id"] == cid
    return body["items"]


def ramen(name: str | None, **changes: Any) -> dict[str, Any]:
    return item(product_name=name, quantity=120, quantity_unit="g", pack_count=5, **changes)


def summary(m: dict[str, Any]) -> tuple[str, list[tuple[str, list[str]]]]:
    return m["decision"], [(c["name"], c["signals"]) for c in m["candidates"]]


# ═════════════════════════════ 상태 ═════════════════════════════


def test_missing_and_not_reviewable_states(env: Env) -> None:
    assert err(env.client.get(f"{C}/{uuid.uuid4()}/matches")) == (404, "NOT_FOUND", None)
    uploading = env.created(1, "FLYER")["collection"]["id"]
    uploaded, _ = ready_flyer(env)
    processing, _ = ready_flyer(env)
    to_processing(env, processing)
    failed, _ = ready_flyer(env)
    with extractor(env, MockFailure("timeout")):
        assert start(env, failed).json()["status"] == "FAILED"
    for cid in (uploading, uploaded, processing, failed):
        r = env.client.get(f"{C}/{cid}/matches")
        assert err(r) == (409, "CONFLICT", "not_reviewable"), cid


# ═════════════════════════════ 신호·판정 ═════════════════════════════


def test_signals_and_decisions(env: Env, catalog: Catalog) -> None:
    c = catalog
    n = c.name
    cid = reviewed(
        env,
        ramen(n("알파"), barcode=c.barcode),  # 1 바코드 + 이름 + 규격 → 미리 선택
        ramen(n("다른이름"), barcode=c.barcode),  # 2 바코드 상품과 이름 다름 → 보류
        ramen(n("알파"), barcode="12345"),  # 3 형식 오류 → 신호 제외, 이름만
        ramen(n("알파"), barcode=c.barcode[:-1] + str((int(c.barcode[-1]) + 1) % 10)),  # 4
        ramen(n("알파"), barcode="0200000000004"),  # 5 매장 내 번호(02 접두)
        item(product_name=fullwidth(f"  t15{c.tag}BETA라면 ")),  # 6 키 정규화 일치
        ramen(n("델타별칭")),  # 7 별칭
        ramen(n("마트표기")),  # 8 그 마트 라벨 → 미리 선택
        ramen(n("다른마트표기")),  # 9 다른 마트 라벨은 신호 아님
        ramen(n("꺼진군")),  # 10 비활성 상품군
        ramen(n("꺼진카테고리")),  # 11 비활성 카테고리
        ramen(None),  # 12 이름 없음
    )
    got = matches(env, cid)
    assert [m["item_no"] for m in got] == list(range(1, 13))

    first = got[0]
    assert first["decision"] == "PRESELECTED"
    assert first["preselected_product_id"] == str(c.ids["알파"])
    assert first["barcode_excluded"] is None and first["hold_reasons"] == []
    alpha = first["candidates"][0]
    assert alpha["signals"] == ["barcode", "name"] and alpha["spec"] == "MATCH"
    assert alpha["active"] is True and alpha["store_product"] is None
    assert alpha["quantity"] == "120" and alpha["quantity_unit"] == "g" and alpha["pack_count"] == 5

    assert got[1]["decision"] == "HOLD" and got[1]["hold_reasons"] == ["barcode_conflict"]
    assert got[1]["preselected_product_id"] is None
    assert summary(got[1])[1] == [(n("알파"), ["barcode"])]

    for m, reason in zip(
        got[2:5], ["barcode_invalid", "barcode_invalid", "barcode_restricted"], strict=True
    ):
        assert m["barcode_excluded"] == reason
        assert summary(m) == ("CANDIDATES", [(n("알파"), ["name"])])

    assert summary(got[5]) == ("CANDIDATES", [(n(" Beta 라면"), ["name"])])
    assert got[5]["candidates"][0]["spec"] == "UNKNOWN"
    # 상품명 "델타"가 품목명 "델타별칭"의 부분 문자열이라 partial도 참(신호는 참인 것 전부)
    assert summary(got[6]) == ("CANDIDATES", [(n("델타"), ["alias", "partial"])])

    label = got[7]
    assert label["decision"] == "PRESELECTED"
    assert label["preselected_product_id"] == str(c.ids["라벨상품원본"])
    assert label["candidates"][0]["store_product"] == {
        "id": str(c.labels["라벨상품원본"]),
        "active": True,
    }
    assert label["candidates"][0]["signals"] == ["store_label"]

    assert summary(got[8]) == ("NO_MATCH", [])
    for m, key in ((got[9], "꺼진군"), (got[10], "꺼진카테고리")):
        assert m["decision"] == "HOLD" and m["hold_reasons"] == ["inactive_only"]
        assert [(x["name"], x["active"]) for x in m["candidates"]] == [(n(key), False)]
    assert summary(got[11]) == ("NO_MATCH", []) and got[11]["barcode_excluded"] is None


def test_partial_match_and_spec_mismatch(env: Env, catalog: Catalog) -> None:
    n = catalog.name
    cid = reviewed(
        env,
        ramen(n("알")),  # 품목명 ⊂ 상품명
        ramen(n("델타 큰봉")),  # 상품명 ⊂ 품목명
        item(product_name=n("알파"), quantity=1, quantity_unit="kg", pack_count=1),
    )
    first, second, third = matches(env, cid)
    assert summary(first) == ("CANDIDATES", [(n("알파"), ["partial"])])
    assert summary(second) == ("CANDIDATES", [(n("델타"), ["partial"])])
    assert third["decision"] == "HOLD" and third["hold_reasons"] == ["spec_mismatch_only"]
    assert third["candidates"][0]["spec"] == "MISMATCH"


def test_same_input_same_response(env: Env, catalog: Catalog) -> None:
    cid = reviewed(env, ramen(catalog.name("알파"), barcode=catalog.barcode), ramen("없는상품"))
    first = env.client.get(f"{C}/{cid}/matches").json()
    assert env.client.get(f"{C}/{cid}/matches").json() == first


# ═════════════════════ 리뷰 1차 S1·S2 ═════════════════════


def test_uncertain_fields_block_preselection(env: Env, catalog: Catalog) -> None:
    c, n = catalog, catalog.name
    cid = reviewed(
        env,
        ramen(n("알파"), barcode=c.barcode, uncertain_fields=["quantity"]),
        ramen(n("알파"), barcode=c.barcode, uncertain_fields=["barcode"]),
        ramen(n("마트표기"), uncertain_fields=["product_name"]),
        ramen(n("알파"), barcode=c.barcode, uncertain_fields=["sale_price"]),  # 대조군
        item(  # 수량은 불확실해도 입수 차이(1 ≠ 5)는 확실
            product_name=n("알파"),
            barcode=c.barcode,
            quantity=120,
            quantity_unit="g",
            pack_count=1,
            uncertain_fields=["quantity"],
        ),
    )
    spec_unsure, barcode_unsure, name_unsure, control, pack_differs = matches(env, cid)
    for m in (spec_unsure, barcode_unsure, name_unsure):
        assert m["decision"] == "CANDIDATES" and m["preselected_product_id"] is None
    assert spec_unsure["candidates"][0]["spec"] == "UNKNOWN"
    assert barcode_unsure["candidates"][0]["spec"] == "MATCH"
    assert control["decision"] == "PRESELECTED"
    assert control["preselected_product_id"] == str(c.ids["알파"])
    assert pack_differs["candidates"][0]["spec"] == "MISMATCH"
    assert pack_differs["hold_reasons"] == ["barcode_conflict", "spec_mismatch_only"]


def test_rival_store_label_blocks_preselection(env: Env, catalog: Catalog) -> None:
    c, n = catalog, catalog.name
    # 다른 활성 상품(델타, 같은 규격)에 이 마트 라벨 = 품목명
    with env.migration_connect() as conn:
        conn.execute(
            "insert into app.store_products (store_id, product_id, store_label)"
            " values (%s, %s, %s)",
            (env.store_id, c.ids["델타"], n("알파")),
        )
    cid = reviewed(env, ramen(n("알파"), barcode=c.barcode))
    (m,) = matches(env, cid)
    assert m["decision"] == "CANDIDATES" and m["hold_reasons"] == []
    assert summary(m)[1] == [(n("알파"), ["barcode", "name"]), (n("델타"), ["store_label"])]
    with env.migration_connect() as conn:  # 대조군: 그 매핑을 끄면 다시 미리 선택
        conn.execute(
            "update app.store_products set active = false where store_id = %s and product_id = %s",
            (env.store_id, c.ids["델타"]),
        )
    (m,) = matches(env, cid)
    assert m["decision"] == "PRESELECTED" and m["preselected_product_id"] == str(c.ids["알파"])
