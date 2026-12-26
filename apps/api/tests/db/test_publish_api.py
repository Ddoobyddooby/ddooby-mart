# ruff: noqa: F811 — T11·T15 픽스처(collector·env·catalog)를 가져와 같은 이름의 인자로 쓴다
"""공개(가격 기록 생성)·검수 완료·마트 라벨 학습을 실제 DB로 확인 (T17, contract.md 5.13절)."""

import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta
from typing import Any, LiteralString, cast

import httpx2
import psycopg
import pytest

from tests.db.helpers import INTEGRITY, PRIVILEGE, UNIQUE, violates
from tests.db.test_collection_api import (  # noqa: F401 — 픽스처를 쓴다
    C,
    Env,
    collection_objects,
    collector,  # pyright: ignore[reportUnusedImport]
    env,  # pyright: ignore[reportUnusedImport]
    err,
)
from tests.db.test_collection_api import pytestmark as collection_pytestmark
from tests.db.test_extraction_api import item
from tests.db.test_matching_api import (  # noqa: F401 — 픽스처를 쓴다
    Catalog,
    catalog,  # pyright: ignore[reportUnusedImport]
    reviewed,
)
from tests.db.test_redaction_api import api_conn
from tests.db.test_review_api import act, actor, approve, items, logs, ok, patch

pytestmark = collection_pytestmark

PRICES = "/api/v1/admin/prices"
OBSERVED = "2025-12-01T10:30:00+09:00"
PROMOTION = {"promotion_title": "주말 행사", "starts_on": "2025-12-01", "ends_on": "2025-12-07"}
TRANSITION = "collections_status_transition"


def publish(
    env: Env, cid: str, *its: dict[str, Any], key: str | None = None, **changes: Any
) -> httpx2.Response:
    body = {
        "items": [{"item_id": it["id"], "version": it["version"]} for it in its],
        "observed_at": OBSERVED,
        "idempotency_key": key or f"t17:{secrets.token_hex(8)}",
        **changes,
    }
    return env.client.post(f"{C}/{cid}/items/publish", json=body)


def complete(env: Env, cid: str, *its: dict[str, Any]) -> httpx2.Response:
    refs = [{"item_id": it["id"], "version": it["version"]} for it in its]
    return env.client.post(f"{C}/{cid}/complete", json={"reject_items": refs})


def approved(
    env: Env, product: uuid.UUID, *candidates: dict[str, Any]
) -> tuple[str, list[dict[str, Any]]]:
    """품목을 모두 `product`로 승인한 수집."""
    cid = reviewed(env, *candidates)
    return cid, ok(approve(env, cid, *items(env, cid), product=product))["items"]


def rows(env: Env, query: LiteralString, *params: object) -> list[tuple[Any, ...]]:
    with env.migration_connect() as conn:
        return conn.execute(query, params).fetchall()


def run(env: Env, statement: LiteralString, *params: object) -> None:
    with env.migration_connect() as conn:
        conn.execute(statement, params)


def published_count(env: Env) -> int:
    return len(rows(env, "select 1 from app.price_records where store_id = %s", env.store_id))


def label_of(env: Env, product: uuid.UUID) -> str | None:
    ((label,),) = rows(
        env,
        "select store_label from app.store_products where store_id = %s and product_id = %s",
        env.store_id,
        product,
    )
    return cast(str | None, label)


def failures(r: httpx2.Response) -> list[tuple[Any, ...]]:
    assert r.status_code == 409, r.text
    return [(d.get("item_id"), d["loc"][-1], d["type"]) for d in r.json()["error"]["details"]]


# ═════════════════════════════ 공개 ═════════════════════════════


def test_publish_creates_price_and_locks_item(env: Env, catalog: Catalog) -> None:
    product = catalog.ids["알파"]
    name = catalog.name("새이름")
    cid, [it] = approved(env, product, item(product_name=name, regular_price=5000))
    assert it["price_id"] is None
    (done,) = ok(publish(env, cid, it))["items"]
    assert {**done, "price_id": None} == it  # 품목은 그대로, 가격만 생긴다
    assert items(env, cid) == [done]

    price = ok(env.client.get(f"{PRICES}/{done['price_id']}"))
    assert (price["sale_price"], price["regular_price"]) == ("4500", "5000")
    assert (price["quantity"], price["quantity_unit"], price["pack_count"]) == ("120", "g", 5)
    assert price["product_id"] == str(product) and price["store_id"] == env.store_id
    assert datetime.fromisoformat(price["observed_at"]) == datetime.fromisoformat(OBSERVED)
    assert price["source_type"] == "FLYER" and price["state"] == "CURRENT"
    ((collection_id,),) = rows(
        env, "select collection_id from app.price_sources where id = %s", price["source_id"]
    )
    assert str(collection_id) == cid  # BR-013
    assert label_of(env, product) == name

    # 공개 뒤: 되돌리기·수정·수집 반려 금지
    for r in (act(env, cid, done, "reopen"), act(env, cid, done, "hold")):
        assert err(r) == (409, "CONFLICT", "published")
    assert err(patch(env, cid, done, brand="x")) == (409, "CONFLICT", "published")
    assert failures(env.client.post(f"{C}/{cid}/reject")) == [(it["id"], "items", "published")]
    assert items(env, cid) == [done]


def test_correction_and_revocation_keep_item_published(env: Env, catalog: Catalog) -> None:
    cid, [it] = approved(env, catalog.ids["알파"], item())
    (done,) = ok(publish(env, cid, it))["items"]
    price = ok(env.client.get(f"{PRICES}/{done['price_id']}"))
    body = {
        "price_type": "REGULAR",
        "sale_price": "4400",
        "source_id": price["source_id"],
        "observed_at": OBSERVED,
        "idempotency_key": f"t17:{secrets.token_hex(8)}",
    }
    fixed = env.client.post(f"{PRICES}/{done['price_id']}/correct", json=body)
    assert fixed.status_code == 201, fixed.text
    ok(env.client.post(f"{PRICES}/{fixed.json()['id']}/revoke", json={"reason": "오입력"}))
    assert items(env, cid) == [done]
    assert failures(publish(env, cid, it)) == [(it["id"], "item_id", "published")]


def test_idempotent_replay(env: Env, catalog: Catalog) -> None:
    cid, [first, second] = approved(env, catalog.ids["알파"], item(), item(sale_price=4600))
    key = f"t17:{secrets.token_hex(8)}"
    body = ok(publish(env, cid, first, second, key=key))
    # 품목 순서·오프셋 표기만 다른 같은 요청
    assert ok(publish(env, cid, second, first, key=key, observed_at="2025-12-01T01:30:00Z")) == body
    assert published_count(env) == 2
    for r in (
        publish(env, cid, first, key=key),
        publish(env, cid, first, second, key=key, observed_at="2025-12-02T10:30:00+09:00"),
        publish(env, cid, first, second, key=key, ends_on="2025-12-07"),
    ):
        assert err(r) == (409, "CONFLICT", "idempotency_mismatch")
    other, [it] = approved(env, catalog.ids["델타"], item())
    assert err(publish(env, other, it, key=key)) == (409, "CONFLICT", "idempotency_mismatch")
    # 새 키로 다시 공개해도 같은 품목은 한 번뿐이다
    assert failures(publish(env, cid, first)) == [(first["id"], "item_id", "published")]
    assert published_count(env) == 2
    ok(complete(env, cid))
    assert ok(publish(env, cid, first, second, key=key)) == body  # 완료 뒤 재요청도 같은 결과


@pytest.mark.parametrize("same_key", [True, False])
def test_concurrent_publish_creates_one_price(env: Env, catalog: Catalog, same_key: bool) -> None:
    cid, [it] = approved(env, catalog.ids["알파"], item())
    barrier = threading.Barrier(2, timeout=20)
    results: list[httpx2.Response] = []
    shared = f"t17:{secrets.token_hex(8)}"

    def call() -> None:
        barrier.wait()
        results.append(publish(env, cid, it, key=shared if same_key else None))

    threads = [threading.Thread(target=call) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert len(results) == 2
    assert published_count(env) == 1
    if same_key:
        assert ok(results[0]) == ok(results[1])
    else:
        assert sorted(r.status_code for r in results) == [200, 409]
        (loser,) = [r for r in results if r.status_code == 409]
        assert failures(loser) == [(it["id"], "item_id", "published")]


def test_direct_price_key_cannot_substitute_for_publication(env: Env, catalog: Catalog) -> None:
    product, other = catalog.ids["알파"], catalog.ids["델타"]
    cid = reviewed(
        env, item(sale_price=4600), item(regular_price=None), item(product_name="롤백라벨")
    )
    a, b, c = items(env, cid)
    a, b = ok(approve(env, cid, a, b, product=product))["items"]
    (c,) = ok(approve(env, cid, c, product=other))["items"]
    (first,) = ok(publish(env, cid, a))["items"]
    price = ok(env.client.get(f"{PRICES}/{first['price_id']}"))
    direct_response = env.client.post(
        PRICES,
        json={
            "source_id": price["source_id"],
            "store_product_id": price["store_product_id"],
            "observed_at": OBSERVED,
            "sale_price": "4500",
            "price_type": "REGULAR",
            "idempotency_key": f"publish:{b['id']}",
        },
    )
    assert direct_response.status_code == 201, direct_response.text
    direct_price = direct_response.json()
    key = f"t17:{secrets.token_hex(8)}"
    for _ in range(2):
        assert failures(publish(env, cid, c, b, key=key)) == [
            (b["id"], "idempotency_key", "idempotency_mismatch")
        ]
    assert published_count(env) == 2
    assert [i["price_id"] for i in items(env, cid)] == [first["price_id"], None, None]
    assert rows(
        env, "select collection_item_id from app.price_records where id = %s", direct_price["id"]
    ) == [(None,)]
    assert not rows(
        env,
        "select 1 from app.store_products where store_id = %s and product_id = %s",
        env.store_id,
        other,
    )
    assert not rows(
        env, "select 1 from app.collection_publications where idempotency_key = %s", key
    )
    result = ok(publish(env, cid, c, key=key))
    assert result == ok(publish(env, cid, c, key=key))
    assert published_count(env) == 3


def test_bulk_publish_is_all_or_nothing(env: Env, catalog: Catalog) -> None:
    product = catalog.ids["알파"]
    cid = reviewed(
        env,
        item(),
        item(quantity=500, quantity_unit="g", pack_count=5),
        item(),
        item(sale_price=4700),
    )
    good, other_spec, pending, stale = items(env, cid)
    good, other_spec, stale = ok(approve(env, cid, good, other_spec, stale, product=product))[
        "items"
    ]
    missing = {"id": str(uuid.uuid4()), "version": 1}
    r = publish(env, cid, good, other_spec, pending, {**stale, "version": 1}, missing)
    assert failures(r) == [
        (other_spec["id"], "quantity", "spec_mismatch"),
        (pending["id"], "item_id", "invalid_transition"),
        (stale["id"], "version", "version_mismatch"),
        (missing["id"], "item_id", "item_not_found"),
    ]
    assert r.json()["error"]["details"][0]["loc"] == ["body", "items", 1, "quantity"]

    # 가격을 하나 만든 뒤 막혀도(같은 날 같은 내용) 앞의 가격·출처·연결·라벨이 남지 않는다
    twin = ok(approve(env, cid, pending, product=product))["items"][0]
    r = publish(env, cid, good, twin)
    assert failures(r) == [(it["id"], "sale_price", "duplicate_in_batch") for it in (good, twin)]
    assert all("existing_price_id" not in d for d in r.json()["error"]["details"])
    for table in ("price_records", "price_sources", "store_products"):
        count = rows(
            env,
            f"select 1 from app.{table} where store_id = %s",
            env.store_id,
        )
        # catalog가 만든 라벨 연결 1건(라벨상품원본)만 있다
        assert len(count) == (1 if table == "store_products" else 0), table
    assert rows(env, "select 1 from app.collection_publications where collection_id = %s", cid) == (
        []
    )
    ok(publish(env, cid, good, stale))
    assert published_count(env) == 2
    duplicate = publish(env, cid, twin)
    assert failures(duplicate) == [(twin["id"], "sale_price", "duplicate_price")]
    assert (
        duplicate.json()["error"]["details"][0]["existing_price_id"]
        == items(env, cid)[0]["price_id"]
    )


def test_inactive_and_missing_targets(env: Env, catalog: Catalog) -> None:
    mapped = catalog.ids["라벨상품원본"]
    cid, [it] = approved(env, mapped, item())
    mapping = catalog.labels["라벨상품원본"]
    run(env, "update app.store_products set active = false where id = %s", mapping)
    assert failures(publish(env, cid, it)) == [(it["id"], "matched_product_id", "inactive")]
    run(env, "update app.store_products set active = true where id = %s", mapping)
    run(env, "update app.products set active = false where id = %s", mapped)
    assert failures(publish(env, cid, it)) == [(it["id"], "matched_product_id", "inactive")]
    run(env, "update app.products set active = true where id = %s", mapped)
    run(env, "update app.stores set active = false where id = %s", env.store_id)
    assert failures(publish(env, cid, it)) == [(it["id"], "matched_product_id", "inactive")]
    run(env, "update app.stores set active = true where id = %s", env.store_id)
    ok(publish(env, cid, it))

    assert err(publish(env, str(uuid.uuid4()), it))[0] == 404
    pending = reviewed(env, item())
    ok(env.client.post(f"{C}/{pending}/reject"))
    r = publish(env, pending, items(env, pending)[0])
    assert err(r) == (409, "CONFLICT", "not_reviewable")


def test_product_without_spec_uses_item_quantity(env: Env, catalog: Catalog) -> None:
    ((product,),) = rows(
        env,
        "insert into app.products (group_id, product_type, name)"
        " select group_id, 'FRESH', %s from app.products where id = %s returning id",
        catalog.name("무규격"),
        catalog.ids["알파"],
    )
    catalog.ids["무규격"] = product
    cid, its = approved(
        env,
        product,
        item(quantity=300, quantity_unit="g"),
        item(quantity=300, quantity_unit="mL"),
        item(quantity=0.12345, quantity_unit="kg"),
        item(quantity=1, quantity_unit="bunch"),
    )
    gram, milli, precise, bunch = its
    assert failures(publish(env, cid, *its)) == [
        (milli["id"], "quantity_unit", "incompatible_unit"),
        (precise["id"], "quantity", "value_error"),  # 소수 3자리까지만 저장한다
    ]
    got = ok(publish(env, cid, gram, bunch))["items"]
    specs = [ok(env.client.get(f"{PRICES}/{d['price_id']}")) for d in got]
    assert [(p["quantity"], p["quantity_unit"], p["pack_count"]) for p in specs] == [
        ("300", "g", 1),
        ("1", "bunch", 1),
    ]


def test_observed_at_rules(env: Env, catalog: Catalog) -> None:
    cid, [it] = approved(env, catalog.ids["알파"], item())
    for observed, kind in (
        ("2099-01-01T00:00:00+09:00", "future"),
        ("2019-12-31T23:59:59+09:00", "range"),
        ("2025-12-01T10:30", "timestamp_format"),
    ):
        r = publish(env, cid, it, observed_at=observed)
        assert err(r) == (422, "VALIDATION_ERROR", kind)
        assert r.json()["error"]["details"][0]["loc"] == ["body", "observed_at"]
    assert published_count(env) == 0


def test_promotion_and_period(env: Env, catalog: Catalog) -> None:
    cid, its = approved(
        env,
        catalog.ids["알파"],
        item(price_type="PROMOTION", sale_price=4000),
        item(price_type="PROMOTION", sale_price=3900),
        item(price_type="MEMBER", sale_price=3800, condition_description="  회원 "),
        item(),
    )
    r = publish(env, cid, *its, ends_on="2025-12-07")
    assert r.status_code == 422
    assert [(d["loc"], d["type"]) for d in r.json()["error"]["details"]] == [
        (["body", "promotion_title"], "missing"),
        (["body", "starts_on"], "missing"),
    ]
    first, second, member, regular = its
    done = ok(publish(env, cid, first, member, regular, **PROMOTION))["items"]
    # 나눠 공개해도 같은 행사에 붙는다
    done += ok(publish(env, cid, second, **PROMOTION))["items"]
    promo, by_member, plain, again = [ok(env.client.get(f"{PRICES}/{d['price_id']}")) for d in done]
    start = datetime.fromisoformat("2025-12-01T00:00:00+09:00")
    end = datetime.fromisoformat("2025-12-08T00:00:00+09:00")  # 마지막 날의 다음 날
    for price in (promo, by_member, again):
        assert datetime.fromisoformat(price["valid_from"]) == start
        assert datetime.fromisoformat(price["valid_until"]) == end
    assert promo["promotion_title"] == "주말 행사"
    assert again["promotion_id"] == promo["promotion_id"]
    assert by_member["promotion_id"] is None
    assert by_member["conditions"] == {"description": "회원"}
    assert (plain["valid_from"], plain["valid_until"], plain["promotion_id"]) == (None, None, None)
    assert {p["source_id"] for p in (promo, by_member, plain, again)} == {promo["source_id"]}


def promotions(env: Env, cid: str) -> list[tuple[Any, ...]]:
    return rows(
        env,
        "select pm.id, pm.active from app.promotions pm join app.price_sources ps"
        " on ps.id = pm.source_id where ps.collection_id = %s order by pm.created_at, pm.id",
        cid,
    )


def wait_blocked_by(env: Env, pid: int) -> None:
    with env.migration_connect() as observer:
        observer.autocommit = True
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if observer.execute(
                "select 1 from pg_stat_activity where %s = any(pg_blocking_pids(pid))", (pid,)
            ).fetchone():
                return
            time.sleep(0.01)
    raise AssertionError("공개가 비활성화를 기다리지 않았다")


def assert_inactive_promotion(r: httpx2.Response) -> None:
    assert r.status_code == 422, r.text
    (error,) = r.json()["error"]["details"]
    assert (error["loc"], error["type"]) == (["body", "promotion_title"], "inactive")


def test_inactive_promotion_is_not_recreated(env: Env, catalog: Catalog) -> None:
    """꺼 둔 행사를 같은 이름의 새 활성 행사로 되살리지 않는다(2026-12-26 점검 S3-3)."""
    cid, its = approved(
        env,
        catalog.ids["알파"],
        *(item(price_type="PROMOTION", sale_price=price) for price in (4000, 3900, 3800, 3700)),
        item(),
    )
    first, second, third, fourth, regular = its
    ok(publish(env, cid, first, **PROMOTION))
    ((hidden, _),) = promotions(env, cid)
    run(env, "update app.promotions set active = false where id = %s", hidden)
    key = f"t17:{secrets.token_hex(8)}"
    # 함께 보낸 정상가도 공개하지 않는다
    assert_inactive_promotion(publish(env, cid, second, regular, key=key, **PROMOTION))
    assert promotions(env, cid) == [(hidden, False)] and published_count(env) == 1
    # 이름이나 기간이 다르면 다른 행사다
    ok(publish(env, cid, third, **{**PROMOTION, "ends_on": "2025-12-08"}))
    assert [active for _, active in promotions(env, cid)] == [False, True]
    # 다시 켜면 같은 요청이 그 행사에 붙는다
    run(env, "update app.promotions set active = true where id = %s", hidden)
    done = ok(publish(env, cid, second, regular, key=key, **PROMOTION))["items"]
    assert ok(env.client.get(f"{PRICES}/{done[0]['price_id']}"))["promotion_id"] == str(hidden)
    # 활성과 비활성이 함께 있으면 나중에 만든 것이라도 활성을 쓴다
    run(env, "update app.promotions set active = false where id = %s", hidden)
    ((twin,),) = rows(
        env,
        "insert into app.promotions (store_id, source_id, title, valid_from, valid_until)"
        " select store_id, source_id, title, valid_from, valid_until from app.promotions"
        " where id = %s returning id",
        hidden,
    )
    (last,) = ok(publish(env, cid, fourth, **PROMOTION))["items"]
    assert ok(env.client.get(f"{PRICES}/{last['price_id']}"))["promotion_id"] == str(twin)


@pytest.mark.parametrize("commit", [True, False])
def test_publish_waits_for_promotion_deactivation(env: Env, catalog: Catalog, commit: bool) -> None:
    """비활성화가 먼저 행을 잡았으면 끝나기를 기다린 뒤 판정한다."""
    cid, (first, second) = approved(
        env,
        catalog.ids["알파"],
        item(price_type="PROMOTION", sale_price=4000),
        item(price_type="PROMOTION", sale_price=3900),
    )
    ok(publish(env, cid, first, **PROMOTION))
    ((promotion, _),) = promotions(env, cid)
    results: list[httpx2.Response] = []
    thread = threading.Thread(target=lambda: results.append(publish(env, cid, second, **PROMOTION)))
    with env.migration_connect() as conn:
        conn.execute("update app.promotions set active = false where id = %s", (promotion,))
        thread.start()
        wait_blocked_by(env, conn.info.backend_pid)
        if commit:
            conn.commit()
        else:
            conn.rollback()
    thread.join(timeout=30)
    (result,) = results
    if commit:
        assert_inactive_promotion(result)
        assert promotions(env, cid) == [(promotion, False)] and published_count(env) == 1
    else:
        ok(result)
        assert promotions(env, cid) == [(promotion, True)] and published_count(env) == 2


# ═════════════════════════════ 학습 ═════════════════════════════


def test_conflicting_published_name_cannot_preselect_first_label(
    env: Env, catalog: Catalog
) -> None:
    name = catalog.name("충돌라벨")
    first, other = catalog.ids["알파"], catalog.ids["델타"]
    for product, text in ((first, name), (other, f"{name[:3]} {name[3:]}")):
        cid, its = approved(env, product, item(product_name=text))
        ok(publish(env, cid, *its))
        target = reviewed(
            env, item(product_name=name, quantity=120, quantity_unit="g", pack_count=5)
        )
        (match,) = ok(env.client.get(f"{C}/{target}/matches"))["items"]
        if product == first:
            assert match["preselected_product_id"] == str(first)
        else:
            assert match["preselected_product_id"] is None
    assert label_of(env, first) == name
    assert label_of(env, other) is None


def test_store_label_learning(env: Env, catalog: Catalog) -> None:
    alpha, beta, delta = (catalog.ids[k] for k in ("알파", " Beta 라면", "델타"))
    labelled = catalog.ids["라벨상품원본"]
    taken = catalog.name("마트표기")  # 이미 라벨상품원본의 라벨

    # 다른 상품이 쓰는 이름(공백만 다름)은 저장하지 않는다. 가격은 공개된다
    cid, its = approved(env, alpha, item(product_name=f" {taken[:5]} {taken[5:]}"))
    ok(publish(env, cid, *its))
    assert label_of(env, alpha) is None and label_of(env, labelled) == taken

    # 이미 있는 라벨은 바꾸지 않는다
    cid, its = approved(env, labelled, item(product_name=catalog.name("딴이름")))
    ok(publish(env, cid, *its))
    assert label_of(env, labelled) == taken

    # 한 요청에 이름이 여럿이면 먼저 나온 품목의 이름, 정리한 글자로
    first, second = catalog.name("이름1"), catalog.name("이름2")
    cid, its = approved(
        env, delta, item(product_name=f"  {first}  "), item(product_name=second, sale_price=4600)
    )
    ok(publish(env, cid, *reversed(its)))
    assert label_of(env, delta) == first

    # 라벨로 저장할 수 없는 이름은 건너뛴다
    cid, its = approved(env, beta, item(product_name="가" * 201))
    ok(publish(env, cid, *its))
    assert label_of(env, beta) is None
    # 전체 별칭은 자동으로 만들지 않는다
    aliases = rows(
        env,
        "select 1 from app.product_aliases where product_id = any(%s)",
        [alpha, beta, labelled],
    )
    assert aliases == []

    # 배운 라벨은 다음 추천의 신호가 된다
    cid = reviewed(env, item(product_name=first))
    (match,) = ok(env.client.get(f"{C}/{cid}/matches"))["items"]
    assert [(c["product_id"], c["signals"]) for c in match["candidates"]] == [
        (str(delta), ["store_label"])
    ]


# ═════════════════════════════ 검수 완료·보관 기한 ═════════════════════════════


def retention(env: Env, cid: str) -> tuple[datetime | None, datetime | None]:
    body = ok(env.client.get(f"{C}/{cid}"))
    done, after = body["review_completed_at"], body["originals_delete_after"]
    return done and datetime.fromisoformat(done), after and datetime.fromisoformat(after)


def test_completion_rejects_remaining_items(env: Env, catalog: Catalog) -> None:
    cid = reviewed(env, item(), item(), item(sale_price=4600))
    first, second, third = items(env, cid)
    held = ok(act(env, cid, second, "hold"))
    first, third = ok(approve(env, cid, first, third, product=catalog.ids["알파"]))["items"]
    (first,) = ok(publish(env, cid, first))["items"]  # 남은 품목이 있어도 먼저 공개한다

    assert failures(complete(env, cid)) == [
        (held["id"], "reject_items", "open_item"),
        (third["id"], "reject_items", "unpublished_item"),
    ]
    ok(publish(env, cid, third))
    # 화면이 본 뒤 바뀐 품목은 반려하지 않는다
    assert failures(complete(env, cid, second)) == [(held["id"], "version", "version_mismatch")]
    assert retention(env, cid) == (None, None)

    body = ok(complete(env, cid, held))
    assert body["status"] == "COMPLETED" and body["document"]["store_name"] == "다산마트"
    assert [it["status"] for it in body["items"]] == ["APPROVED", "REJECTED", "APPROVED"]
    done, after = retention(env, cid)
    assert done is not None and after == done + timedelta(days=30)
    assert [g[0] for g in logs(env, cid)][-2:] == ["REJECT", "COLLECTION_COMPLETE"]

    assert ok(complete(env, cid)) == body and retention(env, cid) == (done, after)
    rejected = body["items"][1]
    for r in (
        act(env, cid, rejected, "reopen"),
        patch(env, cid, rejected, brand="x"),
        publish(env, cid, rejected),
        env.client.post(f"{C}/{cid}/reject"),
        env.client.get(f"{C}/{cid}/matches"),
    ):
        assert err(r) == (409, "CONFLICT", "not_reviewable")
    # 공개하고 완료한 수집은 취소·확정으로도 바뀌지 않고 사진도 남는다
    before, objects = env.client.get(f"{C}/{cid}").json(), collection_objects(cid)
    assert objects
    for action in ("cancel", "finalize"):
        r = env.client.post(f"{C}/{cid}/{action}")
        assert err(r) == (409, "CONFLICT", "not_uploading"), action
    assert env.client.get(f"{C}/{cid}").json() == before and collection_objects(cid) == objects
    # 공개한 사진은 다시 올릴 수 없다(중복 판정을 풀지 않는다, BR-009)
    images = env.client.get(f"{C}/{cid}").json()["images"]
    assert all(env.image_row(i["id"])["released_at"] is None for i in images)
    listed = ok(env.client.get(C, params={"status": "COMPLETED", "store_id": env.store_id}))
    assert [c["id"] for c in listed["items"]] == [cid]


def test_complete_states(env: Env) -> None:
    assert err(complete(env, str(uuid.uuid4())))[0] == 404
    uploading = env.created(1, "FLYER")["collection"]["id"]
    assert err(complete(env, uploading)) == (409, "CONFLICT", "not_reviewable")


def test_rejected_collection_gets_retention(env: Env) -> None:
    cid = reviewed(env, item())
    ok(env.client.post(f"{C}/{cid}/reject"))
    done, after = retention(env, cid)
    assert done is not None and after == done + timedelta(days=30)
    ok(env.client.post(f"{C}/{cid}/reject"))
    assert retention(env, cid) == (done, after)  # 다시 반려해도 기한이 밀리지 않는다


# ═════════════════════════════ DB 규칙·권한 ═════════════════════════════

INSERT_PRICE: LiteralString = (
    "insert into app.price_records (store_id, store_product_id, source_id, price_type, sale_price,"
    " quantity, quantity_unit, pack_count, observed_at, idempotency_key, created_by,"
    " collection_item_id) values (%(store)s, %(sp)s, %(source)s, 'REGULAR', %(sale)s, 120, 'g', 5,"
    " %(at)s, %(key)s, %(admin)s, %(item)s)"
)


def direct(env: Env, cid: str, it: dict[str, Any], product: uuid.UUID) -> dict[str, Any]:
    """API를 거치지 않는 가격 INSERT의 인자(그 수집의 출처·연결을 만들어 둔다)."""
    admin = actor(env)
    ((source,),) = rows(
        env,
        "insert into app.price_sources (source_type, label, store_id, created_by, collection_id)"
        " values ('FLYER', '전단', %s, %s, %s) returning id",
        env.store_id,
        admin,
        cid,
    )
    ((sp,),) = rows(
        env,
        "insert into app.store_products (store_id, product_id) values (%s, %s) returning id",
        env.store_id,
        product,
    )
    return {
        "store": env.store_id,
        "sp": sp,
        "source": source,
        "sale": 4500,
        "at": OBSERVED,
        "key": f"t17:{secrets.token_hex(8)}",
        "admin": admin,
        "item": it["id"],
    }


def test_db_checks_normalized_condition_description(env: Env, catalog: Catalog) -> None:
    product = catalog.ids["알파"]
    cid, [it] = approved(env, product, item(price_type="CARD", condition_description="  A   카드 "))
    values = direct(env, cid, it, product)
    insert: LiteralString = (
        "insert into app.price_records (store_id, store_product_id, source_id,"
        " price_type, sale_price,"
        " quantity, quantity_unit, pack_count, observed_at, idempotency_key, created_by,"
        " collection_item_id, conditions) values (%(store)s, %(sp)s, %(source)s, 'CARD', %(sale)s,"
        " 120, 'g', 5, %(at)s, %(key)s, %(admin)s, %(item)s,"
        " jsonb_build_object('description', %(description)s::text))"
    )
    with api_conn(env) as conn:
        with violates(cast(Any, conn), INTEGRITY, "price_records_published_item"):
            conn.execute(insert, {**values, "description": "B 카드"})
        conn.execute(insert, {**values, "description": "A 카드"})


def test_database_guards_published_price(env: Env, catalog: Catalog) -> None:
    product = catalog.ids["알파"]
    cid, [it] = approved(env, product, item())
    values = direct(env, cid, it, product)
    ((other_source,),) = rows(
        env,
        "insert into app.price_sources (source_type, label, store_id, created_by)"
        " values ('FLYER', '다른 전단', %s, %s) returning id",
        env.store_id,
        values["admin"],
    )
    update_item: LiteralString = (
        "update app.collection_items set status = 'PENDING_REVIEW', reviewed_by = %s where id = %s"
    )
    with api_conn(env) as conn:
        c = cast(Any, conn)
        for bad in (
            {"sale": 4400},  # 승인한 값과 다름
            {"source": other_source},  # 그 수집의 출처가 아님
            {"sp": catalog.labels["라벨상품원본"]},  # 확정 상품이 아님
        ):
            with violates(c, INTEGRITY, "price_records_published_item"):
                conn.execute(INSERT_PRICE, {**values, **bad})
        with violates(c, INTEGRITY, TRANSITION):  # 승인했지만 공개 전
            conn.execute("update app.collections set status = 'COMPLETED' where id = %s", (cid,))
        conn.execute(INSERT_PRICE, values)
        # 다른 날 관측으로 바꿔도 한 품목은 한 번만 공개된다(BR-009·BR-018)
        again = {**values, "at": "2025-12-02T10:30:00+09:00", "key": f"t17:{secrets.token_hex(8)}"}
        with violates(c, UNIQUE, "price_records_collection_item_id_key"):
            conn.execute(INSERT_PRICE, again)
        with violates(c, INTEGRITY, "collection_items_review_rules"):
            conn.execute(update_item, (values["admin"], it["id"]))
        with violates(c, INTEGRITY, TRANSITION):
            conn.execute("update app.collections set status = 'REJECTED' where id = %s", (cid,))
        with violates(c, PRIVILEGE):  # 보관 기한은 전이 트리거만 쓴다
            conn.execute(
                "update app.collections set originals_delete_after = now() where id = %s", (cid,)
            )
        with violates(c, PRIVILEGE):
            conn.execute("update app.collection_publications set request = '{}'")
    with (
        env.migration_connect() as owner,
        violates(owner, INTEGRITY, "price_sources_immutable_columns"),
    ):
        owner.execute(
            "update app.price_sources set collection_id = null where id = %s", (values["source"],)
        )


def test_database_requires_approved_item(env: Env, catalog: Catalog) -> None:
    product = catalog.ids["알파"]
    cid = reviewed(env, item())
    it = ok(patch(env, cid, items(env, cid)[0], matched_product_id=str(product)))
    values = direct(env, cid, it, product)
    with (
        api_conn(env) as conn,
        violates(cast(Any, conn), INTEGRITY, "price_records_published_item"),
    ):
        conn.execute(INSERT_PRICE, values)


def test_publishing_blocks_reopen_and_reject(env: Env, catalog: Catalog) -> None:
    """공개가 커밋되기 전에는 되돌리기·수집 반려가 기다린다(커밋 뒤 다시 판정해 거부)."""
    product = catalog.ids["알파"]
    cid, [it] = approved(env, product, item())
    values = direct(env, cid, it, product)
    with (
        api_conn(env) as publisher,
        publisher.transaction(force_rollback=True),
        env.migration_connect() as other,
    ):
        publisher.execute(INSERT_PRICE, values)
        for statement, params in (
            (
                "update app.collection_items set status = 'PENDING_REVIEW', reviewed_by = %s"
                " where id = %s",
                (values["admin"], it["id"]),
            ),
            ("update app.collections set status = 'REJECTED' where id = %s", (cid,)),
        ):
            other.execute("set lock_timeout = '300ms'")
            with pytest.raises(psycopg.errors.LockNotAvailable):
                other.execute(cast(LiteralString, statement), params)
            other.rollback()
