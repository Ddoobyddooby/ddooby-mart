# ruff: noqa: F811 — T11·T15 픽스처(collector·env·catalog)를 가져와 같은 이름의 인자로 쓴다
"""검수(품목 수정·보류·반려·승인, 수집 반려)를 실제 DB로 확인 (T16, docs/api/contract.md 5.12절)."""

import threading
import time
import uuid
from typing import Any, LiteralString, cast

import httpx2
import psycopg
import pytest

from tests.db.helpers import CHECK, INTEGRITY, PRIVILEGE, violates
from tests.db.test_collection_api import (  # noqa: F401 — 픽스처를 쓴다
    C,
    Env,
    collector,  # pyright: ignore[reportUnusedImport]
    env,  # pyright: ignore[reportUnusedImport]
    err,
)
from tests.db.test_collection_api import pytestmark as collection_pytestmark
from tests.db.test_extraction_api import item, ready_flyer
from tests.db.test_matching_api import (  # noqa: F401 — 픽스처를 쓴다
    Catalog,
    catalog,  # pyright: ignore[reportUnusedImport]
    reviewed,
)
from tests.db.test_redaction_api import api_conn

pytestmark = collection_pytestmark

RULES = "collection_items_review_rules"
TRANSITION = "collection_items_status_transition"


def items(env: Env, cid: str) -> list[dict[str, Any]]:
    r = env.client.get(f"{C}/{cid}/extraction")
    assert r.status_code == 200, r.text
    return r.json()["items"]


def patch(env: Env, cid: str, it: dict[str, Any], **changes: Any) -> httpx2.Response:
    body = {"version": it["version"], **changes}
    return env.client.patch(f"{C}/{cid}/items/{it['id']}", json=body)


def act(env: Env, cid: str, it: dict[str, Any], action: str) -> httpx2.Response:
    return env.client.post(f"{C}/{cid}/items/{it['id']}/{action}", json={"version": it["version"]})


def approve(
    env: Env, cid: str, *its: dict[str, Any], product: uuid.UUID | None = None
) -> httpx2.Response:
    """product를 주지 않으면 이미 확정한 상품으로(없으면 없는 상품 id) 승인한다."""

    def seen(it: dict[str, Any]) -> str:
        return str(product or (it["matched_product"] or {"id": uuid.uuid4()})["id"])

    refs = [{"item_id": it["id"], "version": it["version"], "product_id": seen(it)} for it in its]
    return env.client.post(f"{C}/{cid}/items/approve", json={"items": refs})


def ok(r: httpx2.Response) -> dict[str, Any]:
    assert r.status_code == 200, r.text
    return cast(dict[str, Any], r.json())


def logs(env: Env, cid: str) -> list[tuple[Any, ...]]:
    with env.migration_connect() as conn:
        return conn.execute(
            "select l.action, l.before_values, l.after_values, a.user_id from app.review_logs l"
            " join app.admin_users a on a.id = l.admin_id where l.collection_id = %s"
            " order by l.created_at, l.id",
            (cid,),
        ).fetchall()


def actor(env: Env) -> uuid.UUID:
    with env.migration_connect() as conn:
        row = conn.execute(
            "select id from app.admin_users where user_id = %s", (env.user_id,)
        ).fetchone()
    assert row is not None
    return cast(uuid.UUID, row[0])


# ═════════════════════════════ 수정·상품 확정 ═════════════════════════════


def test_edit_recalculates_errors_and_logs_original(env: Env, catalog: Catalog) -> None:
    cid = reviewed(env, item(sale_price=0, uncertain_fields=["sale_price", "brand"]))
    (it,) = items(env, cid)
    assert it["version"] == 1 and it["matched_product"] is None
    assert it["review_errors"] == [{"field": "sale_price", "type": "out_of_range"}]
    assert {"field": "matched_product_id", "type": "missing"} in it["approval_errors"]

    edited = ok(patch(env, cid, it, sale_price="3900"))
    assert edited["sale_price"] == "3900" and edited["version"] == 2
    assert edited["review_errors"] == [] and edited["uncertain_fields"] == ["brand"]

    product = str(catalog.ids["알파"])
    chosen = ok(patch(env, cid, edited, matched_product_id=product))
    assert chosen["matched_product"]["id"] == product and chosen["matched_product"]["active"]
    assert chosen["approval_errors"] == []
    # 같은 값을 다시 보내면 바꾸지 않는다(버전·이력 그대로)
    assert ok(patch(env, cid, chosen, sale_price="3900")) == chosen
    cleared = ok(patch(env, cid, chosen, matched_product_id=None))
    assert cleared["matched_product"] is None and items(env, cid) == [cleared]

    got = logs(env, cid)
    assert [g[0] for g in got] == ["EDIT", "SELECT_PRODUCT", "SELECT_PRODUCT"]
    assert got[0][1] == {"sale_price": 0, "uncertain_fields": ["sale_price", "brand"]}  # AI 원값
    assert got[0][2] == {"sale_price": 3900, "uncertain_fields": ["brand"]}
    assert got[1][2] == {"matched_product_id": product}
    assert {g[3] for g in got} == {env.user_id}


def test_edit_conflicts(env: Env, catalog: Catalog) -> None:
    cid = reviewed(env, item())
    (it,) = items(env, cid)
    ok(patch(env, cid, it, brand="농심"))
    assert err(patch(env, cid, it, brand="오뚜기")) == (409, "CONFLICT", "version_mismatch")
    (it,) = items(env, cid)
    assert it["brand"] == "농심"
    for product in (catalog.ids["꺼진군"], catalog.ids["꺼진카테고리"], uuid.uuid4()):
        r = patch(env, cid, it, matched_product_id=str(product))
        assert err(r) == (422, "VALIDATION_ERROR", "inactive")
    assert items(env, cid) == [it]

    other = reviewed(env, item())
    assert err(patch(env, other, it, brand="x"))[0] == 404  # 다른 수집의 품목
    assert err(patch(env, str(uuid.uuid4()), it, brand="x"))[0] == 404
    uploaded, _ = ready_flyer(env)
    assert err(patch(env, uploaded, it, brand="x")) == (409, "CONFLICT", "not_reviewable")


# ═════════════════════════════ 전이 ═════════════════════════════


def test_hold_reject_reopen(env: Env) -> None:
    cid = reviewed(env, item())
    (it,) = items(env, cid)
    held = ok(act(env, cid, it, "hold"))
    assert held["status"] == "HELD" and held["version"] == 2
    assert err(act(env, cid, it, "hold")) == (409, "CONFLICT", "version_mismatch")
    assert ok(act(env, cid, held, "hold")) == held  # 이미 보류: 그대로
    held = ok(patch(env, cid, held, brand="농심"))
    assert held["status"] == "HELD"
    rejected = ok(act(env, cid, held, "reject"))
    assert err(act(env, cid, rejected, "hold")) == (409, "CONFLICT", "invalid_transition")
    assert err(patch(env, cid, rejected, brand="x")) == (409, "CONFLICT", "invalid_transition")
    reopened = ok(act(env, cid, rejected, "reopen"))
    assert reopened["status"] == "PENDING_REVIEW" and reopened["brand"] == "농심"
    assert [g[0] for g in logs(env, cid)] == ["HOLD", "EDIT", "REJECT", "REOPEN"]
    missing = {"id": str(uuid.uuid4()), "version": 1}
    for action in ("hold", "reject", "reopen"):
        assert err(act(env, cid, missing, action))[0] == 404
    uploaded, _ = ready_flyer(env)
    assert err(act(env, uploaded, it, "reopen")) == (409, "CONFLICT", "not_reviewable")


# ═════════════════════════════ 승인 ═════════════════════════════


def test_bulk_approve_is_all_or_nothing(env: Env, catalog: Catalog) -> None:
    cid = reviewed(env, item(), item(), item(sale_price=None))
    product = str(catalog.ids["알파"])
    first, second, third = [
        ok(patch(env, cid, it, matched_product_id=product)) for it in items(env, cid)
    ]
    second = ok(act(env, cid, second, "hold"))
    r = approve(env, cid, first, second, third)
    assert r.status_code == 409
    (detail,) = r.json()["error"]["details"]
    assert detail["item_id"] == third["id"] and detail["type"] == "missing"
    assert detail["loc"] == ["body", "items", 2, "sale_price"]
    assert items(env, cid) == [first, second, third]

    done = ok(approve(env, cid, second, first))["items"]
    assert [(d["id"], d["status"]) for d in done] == [
        (first["id"], "APPROVED"),
        (second["id"], "APPROVED"),
    ]
    assert ok(approve(env, cid, *done))["items"] == done  # 이미 승인: 그대로
    assert [g[0] for g in logs(env, cid)].count("APPROVE") == 2
    # 승인은 공개가 아니다(BR-005)
    with env.migration_connect() as conn:
        row = conn.execute(
            "select count(*) from app.price_records where store_id = %s", (env.store_id,)
        ).fetchone()
    assert row is not None and row[0] == 0
    assert env.client.get(f"{C}/{cid}").json()["review_completed_at"] is None
    assert ok(act(env, cid, done[0], "reopen"))["status"] == "PENDING_REVIEW"

    assert err(approve(env, str(uuid.uuid4()), first))[0] == 404


def test_approve_selects_seen_product_in_one_transaction(env: Env, catalog: Catalog) -> None:
    cid = reviewed(env, item(), item(sale_price=None))
    good, bad = items(env, cid)
    product = catalog.ids["알파"]
    # 형제 품목이 막히면 상품 확정도 남지 않는다
    r = approve(env, cid, good, bad, product=product)
    assert r.status_code == 409
    assert [(d["item_id"], d["loc"][3]) for d in r.json()["error"]["details"]] == [
        (bad["id"], "sale_price")
    ]
    assert items(env, cid) == [good, bad] and logs(env, cid) == []

    (done,) = ok(approve(env, cid, good, product=product))["items"]
    assert done["status"] == "APPROVED" and done["version"] == 3
    assert done["matched_product"]["id"] == str(product)
    assert [g[0] for g in logs(env, cid)] == ["SELECT_PRODUCT", "APPROVE"]
    # 승인한 품목의 상품은 승인 요청으로 바뀌지 않는다
    r = approve(env, cid, done, product=catalog.ids["델타"])
    assert err(r) == (409, "CONFLICT", "invalid_transition")
    assert err(approve(env, cid, bad, product=uuid.uuid4()))[0] == 409


def test_matches_carry_item_version(env: Env, catalog: Catalog) -> None:
    cid = reviewed(env, item(), item())
    first, _ = items(env, cid)
    ok(patch(env, cid, first, brand="농심"))
    got = ok(env.client.get(f"{C}/{cid}/matches"))["items"]
    assert [(m["item_id"], m["item_version"]) for m in got] == [
        (it["id"], it["version"]) for it in items(env, cid)
    ]
    assert [m["item_version"] for m in got] == [2, 1]


DEACTIVATE: dict[str, LiteralString] = {
    "product": "update app.products set active = false where id = %s",
    "group": "update app.product_groups set active = false"
    " where id = (select group_id from app.products where id = %s)",
    "category": "update app.categories set active = false where id = (select g.category_id"
    " from app.products p join app.product_groups g on g.id = p.group_id where p.id = %s)",
}


@pytest.mark.parametrize("level", list(DEACTIVATE))
def test_deactivation_during_approval_reports_items(env: Env, catalog: Catalog, level: str) -> None:
    """비활성화가 먼저 잠그고 승인이 기다린다 → 커밋된 값으로 다시 읽어 409 + 품목 상세."""
    cid = reviewed(env, item(), item(sale_price=None))
    its = items(env, cid)
    product = catalog.ids["델타"]
    result: list[httpx2.Response] = []
    thread = threading.Thread(
        target=lambda: result.append(approve(env, cid, *its, product=product))
    )
    with env.migration_connect() as holder, env.migration_connect() as observer:
        observer.autocommit = True
        holder.execute(DEACTIVATE[level], (product,))
        thread.start()
        try:
            deadline = time.monotonic() + 10
            blocked = None
            while blocked is None and time.monotonic() < deadline:
                blocked = observer.execute(
                    "select 1 from pg_stat_activity where %s = any(pg_blocking_pids(pid))",
                    (holder.info.backend_pid,),
                ).fetchone()
                time.sleep(0.01)
        finally:
            holder.commit()
            thread.join(timeout=20)
        assert blocked is not None, "승인이 비활성화를 기다리지 않았다"
    (r,) = result
    assert r.status_code == 409, r.text
    assert [(d["loc"], d["type"], d["item_id"]) for d in r.json()["error"]["details"]] == [
        (["body", "items", 0, "matched_product_id"], "inactive", its[0]["id"]),
        (["body", "items", 1, "sale_price"], "missing", its[1]["id"]),
        (["body", "items", 1, "matched_product_id"], "inactive", its[1]["id"]),
    ]
    assert items(env, cid) == its and logs(env, cid) == []


def test_product_deactivated_before_approval(env: Env, catalog: Catalog) -> None:
    cid = reviewed(env, item())
    product = catalog.ids["델타"]
    it = ok(patch(env, cid, items(env, cid)[0], matched_product_id=str(product)))
    with env.migration_connect() as conn:
        conn.execute("update app.products set active = false where id = %s", (product,))
    assert err(approve(env, cid, it)) == (409, "CONFLICT", "inactive")
    with (
        api_conn(env) as conn,
        violates(cast(Any, conn), INTEGRITY, "collection_items_product_active"),
    ):
        conn.execute(
            "update app.collection_items set status = 'APPROVED', reviewed_by = %s where id = %s",
            (actor(env), it["id"]),
        )


VARIANTS: list[dict[str, Any]] = [
    {},
    {"product_name": None},
    {"product_name": ""},
    {"product_name": " \u3000 "},
    {"price_type": None},
    {"sale_price": None},
    {"sale_price": 0},
    {"sale_price": 99_999_999},
    {"sale_price": 100_000_000},
    {"regular_price": 4500},
    {"regular_price": 4499},
    {"regular_price": 100_000_000},
    {"buy_count": 1},
    {"bundle_quantity": 2},
    {"condition_description": "회원"},
    {"condition_description": "  "},
    {"price_type": "MULTIBUY"},
    {"price_type": "MULTIBUY", "buy_count": 2, "free_count": 1},
    {"price_type": "MULTIBUY", "buy_count": 100, "free_count": 1},
    {"price_type": "BULK"},
    {"price_type": "BULK", "bundle_quantity": 1},
    {"price_type": "BULK", "bundle_quantity": 2},
    {"price_type": "MEMBER"},
    {"price_type": "MEMBER", "condition_description": " \u3000 "},
    {"price_type": "CARD", "condition_description": "OO카드"},
    {"price_type": "PROMOTION", "condition_description": "행사"},
    {"quantity": 0},
    {"quantity_unit": "근"},
    {"pack_count": 0},
    {"pack_count": 999},
    {"pack_count": 1000},
    {"barcode": "12345"},
]


def test_database_and_api_agree_on_approval(env: Env, catalog: Catalog) -> None:
    """DB 승인 조건(CHECK·트리거) = API approval_errors. 규격 없는 상품도 함께 본다."""
    with env.migration_connect() as conn:
        row = conn.execute(
            "insert into app.products (group_id, product_type, name)"
            " select group_id, 'FRESH', %s from app.products where id = %s returning id",
            (catalog.name("무규격"), catalog.ids["알파"]),
        ).fetchone()
    assert row is not None
    catalog.ids["무규격"] = cast(uuid.UUID, row[0])
    blank: dict[str, Any] = dict.fromkeys(
        (
            "quantity",
            "quantity_unit",
            "pack_count",
            "barcode",
            "regular_price",
            "buy_count",
            "free_count",
            "bundle_quantity",
            "condition_description",
        )
    )
    cid = reviewed(env, *[item(**{**blank, "price_type": "REGULAR", **v}) for v in VARIANTS])
    admin = actor(env)
    seen: set[bool] = set()
    for key in ("알파", "무규격"):
        for it in items(env, cid):
            got = ok(patch(env, cid, it, matched_product_id=str(catalog.ids[key])))
            allowed = got["approval_errors"] == []
            seen.add(allowed)
            with api_conn(env) as conn:
                try:
                    with conn.transaction(force_rollback=True):
                        conn.execute(
                            "update app.collection_items set status = 'APPROVED', reviewed_by = %s"
                            " where id = %s",
                            (admin, it["id"]),
                        )
                    accepted = True
                except psycopg.errors.IntegrityError as exc:
                    assert exc.diag.constraint_name in (
                        "collection_items_approved_valid",
                        "collection_items_approved_quantity",
                    )
                    accepted = False
            assert accepted is allowed, (key, VARIANTS[it["item_no"] - 1], got["approval_errors"])
    assert seen == {True, False}


# ═════════════════════════════ 수집 반려 ═════════════════════════════


def test_reject_collection_locks_items_and_releases_images(env: Env) -> None:
    cid = reviewed(env, item())
    (it,) = items(env, cid)
    body = ok(env.client.post(f"{C}/{cid}/reject"))
    assert body["status"] == "REJECTED" and body["items"] == [it]
    assert body["document"]["store_name"] == "다산마트"
    assert ok(env.client.post(f"{C}/{cid}/reject")) == body  # 이미 반려: 그대로
    assert [g[:3] for g in logs(env, cid)] == [
        ("COLLECTION_REJECT", {"status": "PENDING_REVIEW"}, {"status": "REJECTED"})
    ]
    for r in (
        patch(env, cid, it, brand="x"),
        act(env, cid, it, "hold"),
        act(env, cid, it, "reject"),
        approve(env, cid, it),
        env.client.get(f"{C}/{cid}/matches"),
    ):
        assert err(r) == (409, "CONFLICT", "not_reviewable")
    images = env.client.get(f"{C}/{cid}").json()["images"]
    assert all(env.image_row(i["id"])["released_at"] is not None for i in images)
    with api_conn(env) as conn:
        with violates(cast(Any, conn), INTEGRITY, RULES):
            conn.execute(
                "update app.collection_items set status = 'HELD', reviewed_by = %s where id = %s",
                (actor(env), it["id"]),
            )
        with violates(cast(Any, conn), INTEGRITY, "collections_status_transition"):
            conn.execute(
                "update app.collections set status = 'PENDING_REVIEW' where id = %s", (cid,)
            )
    uploaded, _ = ready_flyer(env)
    assert err(env.client.post(f"{C}/{uploaded}/reject")) == (409, "CONFLICT", "not_reviewable")
    assert err(env.client.post(f"{C}/{uuid.uuid4()}/reject"))[0] == 404


def test_item_change_blocks_collection_reject(env: Env) -> None:
    cid = reviewed(env, item())
    (it,) = items(env, cid)
    admin = actor(env)
    with (
        api_conn(env) as editor,
        editor.transaction(force_rollback=True),
        env.migration_connect() as other,
    ):
        editor.execute(
            "update app.collection_items set status = 'HELD', reviewed_by = %s where id = %s",
            (admin, it["id"]),
        )
        other.execute("set lock_timeout = '300ms'")
        with pytest.raises(psycopg.errors.LockNotAvailable):
            other.execute("update app.collections set status = 'REJECTED' where id = %s", (cid,))
        other.rollback()


# ═════════════════════════════ DB 규칙·권한 ═════════════════════════════


def test_database_transition_rules(env: Env) -> None:
    cid = reviewed(env, item())
    (it,) = items(env, cid)
    admin = actor(env)

    def update(conn: Any, assignments: LiteralString) -> None:
        conn.execute(
            f"update app.collection_items set {assignments}, reviewed_by = %s where id = %s",
            (admin, it["id"]),
        )

    with api_conn(env) as conn:
        c = cast(Any, conn)
        with violates(c, INTEGRITY, RULES):  # 상태와 값을 함께 바꾸지 못한다
            update(conn, "status = 'HELD', sale_price = 1")
        with violates(c, CHECK, "collection_items_approved_valid"):  # 확정 상품 없음
            update(conn, "status = 'APPROVED'")
        update(conn, "status = 'REJECTED'")
        for status in ("status = 'HELD'", "status = 'APPROVED'"):
            with violates(c, INTEGRITY, TRANSITION):
                update(conn, cast(LiteralString, status))
        with violates(c, INTEGRITY, RULES):
            update(conn, "sale_price = 1")


def test_review_logs_are_immutable(env: Env) -> None:
    cid = reviewed(env, item())
    ok(act(env, cid, items(env, cid)[0], "hold"))
    with api_conn(env) as conn:
        for statement in (
            "update app.review_logs set action = 'EDIT'",
            "delete from app.review_logs",
        ):
            with violates(cast(Any, conn), PRIVILEGE):
                conn.execute(cast(LiteralString, statement))
    with (
        env.migration_connect() as owner,
        violates(owner, INTEGRITY, "review_logs_immutable"),
    ):
        owner.execute("update app.review_logs set action = 'EDIT' where collection_id = %s", (cid,))
