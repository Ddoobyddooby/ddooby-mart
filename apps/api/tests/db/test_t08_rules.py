"""T08 migration의 DB 규칙을 API를 거치지 않고 확인한다(migration 역할·API 실행 역할 양쪽).

API 동작은 test_price_api.py가 본다. 여기서는 API 밖 쓰기(직접 SQL)도 같은 규칙에 막히는지 본다.
"""

import threading
import time
import uuid
from datetime import UTC, datetime, timedelta, timezone

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from tests.db.conftest import Connect
from tests.db.helpers import (
    CHECK,
    INTEGRITY,
    UNIQUE,
    Conn,
    World,
    accepted,
    build_world,
    cleanup,
    insert,
    insert_price,
    revoke,
    scalar,
    violates,
)

KST = timezone(timedelta(hours=9))
SAME_DAY = datetime(2026, 12, 11, 9, 0, tzinfo=KST)


# ── 정규형 CHECK ──


@pytest.mark.parametrize("label", [" 전단지", "전단지 ", "전단  지", "", "x" * 201])
def test_source_label_must_be_canonical(db: Conn, world: World, label: str) -> None:
    with violates(db, CHECK, "price_sources_label_canonical"):
        insert(
            db,
            "price_sources",
            {"source_type": "MANUAL", "label": label, "created_by": world.admin},
        )


@pytest.mark.parametrize(
    ("column", "value", "constraint"),
    [
        ("title", " 특가", "promotions_title_canonical"),
        ("title", "x" * 201, "promotions_title_canonical"),
        ("description", "설명 ", "promotions_description_canonical"),
        ("description", "x" * 1001, "promotions_description_canonical"),
    ],
)
def test_promotion_text_must_be_canonical(
    db: Conn, world: World, column: str, value: str, constraint: str
) -> None:
    values: dict[str, object] = {"store_id": world.store_a, "source_id": world.source}
    values["title"] = "특가"
    values[column] = value
    with violates(db, CHECK, constraint):
        insert(db, "promotions", values)


def test_revoke_reason_must_be_canonical(db: Conn, world: World) -> None:
    price = insert_price(db, world)
    for reason in (" 오입력", "오입력 ", "오  입력", "x" * 501):
        with violates(db, CHECK, "price_records_revoke_reason_canonical"):
            revoke(db, world, price, reason=reason)


# ── 값 범위·조건 ──


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        (
            {"observed_at": datetime(2019, 12, 31, 23, 59, tzinfo=KST)},
            "price_records_observed_at_min",
        ),
        (
            {"price_type": "MULTIBUY", "buy_count": 100, "free_count": 1},
            "price_records_buy_free_max",
        ),
        ({"pack_count": 1000}, "price_records_pack_count_range"),
        ({"conditions": Jsonb({"color": "red"})}, "price_records_conditions_allowed"),
        ({"conditions": Jsonb({"purchase_limit": "2"})}, "price_records_conditions_allowed"),
        ({"conditions": Jsonb({"description": " 조건"})}, "price_records_conditions_allowed"),
        ({"price_type": "MEMBER"}, "price_records_conditions_by_type"),
        ({"conditions": Jsonb({"description": "조건"})}, "price_records_conditions_by_type"),
        (
            {"price_type": "BULK", "conditions": Jsonb({"description": "묶음"})},
            "price_records_conditions_by_type",
        ),
        (
            {
                "price_type": "MEMBER",
                "conditions": Jsonb({"description": "회원", "card_issuer": "OO"}),
            },
            "price_records_conditions_by_type",
        ),
    ],
)
def test_price_value_rules(
    db: Conn, world: World, overrides: dict[str, object], constraint: str
) -> None:
    with violates(db, CHECK, constraint):
        insert_price(db, world, **overrides)


def test_observed_at_lower_bound_is_kst_2020(db: Conn, world: World) -> None:
    with accepted(db):
        insert_price(db, world, observed_at=datetime(2020, 1, 1, tzinfo=KST))


# ── 같은 관측일 중복 ──


def test_duplicate_current_rejected_with_existing_id(db: Conn, world: World) -> None:
    first = insert_price(db, world, quantity=7, observed_at=SAME_DAY)
    with violates(db, UNIQUE, "price_records_duplicate_current"):
        insert_price(db, world, quantity=7, observed_at=SAME_DAY + timedelta(hours=14))
    with pytest.raises(Exception) as caught, db.transaction():
        insert_price(db, world, quantity=7, observed_at=SAME_DAY + timedelta(hours=1))
    assert f"existing_price_id={first}" in str(caught.value)
    with accepted(db):  # 다음 KST 날짜
        insert_price(db, world, quantity=7, observed_at=SAME_DAY + timedelta(hours=15))


def test_duplicate_nulls_compare_equal(db: Conn, world: World) -> None:
    insert_price(db, world, quantity=8, observed_at=SAME_DAY, regular_price=None)
    with violates(db, UNIQUE, "price_records_duplicate_current"):
        insert_price(db, world, quantity=8, observed_at=SAME_DAY, regular_price=None)
    with accepted(db):
        insert_price(db, world, quantity=8, observed_at=SAME_DAY, regular_price=1500)


def test_duplicate_ignores_revoked(db: Conn, world: World) -> None:
    first = insert_price(db, world, quantity=9, observed_at=SAME_DAY)
    revoke(db, world, first)
    with accepted(db):
        insert_price(db, world, quantity=9, observed_at=SAME_DAY)


@pytest.mark.parametrize("trigger_name", ["price_records_duplicate_current", "zz_duplicate"])
def test_duplicate_check_does_not_depend_on_trigger_order(
    mdb: Conn, mworld: World, trigger_name: str
) -> None:
    """같은 시점의 AFTER 트리거는 이름순으로 실행된다. 이름을 바꿔 mark_superseded보다
    먼저·나중 어느 쪽이어도, 원본과 같은 내용의 정정(출처만 바꿈)은 통과하고 다른 현재 행과의
    중복은 막혀야 한다(보완 2 Q1)."""
    if trigger_name != "price_records_duplicate_current":
        mdb.execute(
            "alter trigger price_records_duplicate_current on app.price_records"
            " rename to zz_duplicate"
        )
    names = [
        row[0]
        for row in mdb.execute(
            "select tgname from pg_trigger where tgrelid = 'app.price_records'::regclass"
            " and not tgisinternal and tgname in ('price_records_mark_superseded', %s)"
            " order by tgname",
            (trigger_name,),
        ).fetchall()
    ]
    assert len(names) == 2
    original = insert_price(mdb, mworld, quantity=11, observed_at=SAME_DAY)
    other_source = insert(
        mdb,
        "price_sources",
        {
            "source_type": "RECEIPT",
            "label": "영수증",
            "store_id": mworld.store_a,
            "created_by": mworld.admin,
        },
    )
    with accepted(mdb):
        insert_price(
            mdb,
            mworld,
            quantity=11,
            observed_at=SAME_DAY,
            source_id=other_source,
            supersedes_id=original,
        )
    # 다른 현재 행과 같은 내용의 정정은 막힌다
    insert_price(mdb, mworld, quantity=12, observed_at=SAME_DAY)
    with violates(mdb, UNIQUE, "price_records_duplicate_current"):
        insert_price(mdb, mworld, quantity=12, observed_at=SAME_DAY, supersedes_id=original)


# ── 행사 대체(기간 확정) ──


def test_promotion_replacement_columns(mdb: Conn, mworld: World) -> None:
    start = datetime(2026, 12, 8, tzinfo=KST)
    end = datetime(2026, 12, 14, tzinfo=KST)
    base: dict[str, object] = {
        "store_id": mworld.store_a,
        "source_id": mworld.source,
        "title": "확정 행사",
        "valid_from": start,
        "valid_until": end,
    }
    with violates(mdb, CHECK, "promotions_confirm_pair"):
        insert(mdb, "promotions", {**base, "replaces_id": mworld.promo_a})
    with violates(mdb, CHECK, "promotions_confirm_pair"):
        insert(
            mdb,
            "promotions",
            {**base, "valid_from": None, "replaces_id": mworld.promo_a, "confirm_key": "confirm-1"},
        )
    with violates(mdb, CHECK, "promotions_confirm_key_format"):
        insert(mdb, "promotions", {**base, "replaces_id": mworld.promo_a, "confirm_key": "short"})
    with violates(mdb, "23503", "promotions_replaces_fkey"):  # 다른 마트의 행사
        insert(
            mdb, "promotions", {**base, "replaces_id": mworld.promo_b, "confirm_key": "confirm-2"}
        )
    new = insert(
        mdb, "promotions", {**base, "replaces_id": mworld.promo_a, "confirm_key": "confirm-3"}
    )
    with violates(mdb, UNIQUE, "promotions_replaces_id_key"):
        insert(
            mdb, "promotions", {**base, "replaces_id": mworld.promo_a, "confirm_key": "confirm-4"}
        )
    with violates(mdb, UNIQUE, "promotions_confirm_key_key"):
        insert(mdb, "promotions", {**base, "replaces_id": new, "confirm_key": "confirm-3"})
    for column, value in (("replaces_id", None), ("confirm_key", "confirm-5")):
        with violates(mdb, INTEGRITY, "promotions_immutable_columns"):
            mdb.execute(
                sql.SQL("update app.promotions set {} = %s where id = %s").format(
                    sql.Identifier(column)
                ),
                (value, new),
            )
    assert (
        scalar(mdb, "select replaces_id from app.promotions where id = %s", (new,))
        == mworld.promo_a
    )


def test_api_role_cannot_call_duplicate_function_directly(adb: Conn) -> None:
    allowed = scalar(
        adb,
        "select has_function_privilege('app.price_records_reject_duplicate_current()', 'execute')",
    )
    assert allowed is False


# ── 리뷰 1차 ──


def test_replaced_promotion_cannot_be_reactivated(mdb: Conn, mworld: World) -> None:
    base: dict[str, object] = {
        "store_id": mworld.store_a,
        "source_id": mworld.source,
        "title": "확정 행사",
        "valid_from": datetime(2026, 12, 8, tzinfo=KST),
        "valid_until": datetime(2026, 12, 14, tzinfo=KST),
    }
    insert(mdb, "promotions", {**base, "replaces_id": mworld.promo_a, "confirm_key": "confirm-r1"})
    mdb.execute("update app.promotions set active = false where id = %s", (mworld.promo_a,))
    with violates(mdb, INTEGRITY, "promotions_replaced_stays_inactive"):
        mdb.execute("update app.promotions set active = true where id = %s", (mworld.promo_a,))
    with accepted(mdb):  # 비활성인 채로 제목 수정은 된다
        mdb.execute("update app.promotions set title = '새 제목' where id = %s", (mworld.promo_a,))


def test_reactivation_waiting_on_confirm_sees_replacement(
    migration_connect: Connect, api_connect: Connect, committed_admin: uuid.UUID
) -> None:
    """READ COMMITTED: 재활성화 UPDATE가 기간 확정의 행 잠금을 기다린 뒤 실행되면, BEFORE 트리거의
    조회는 새 스냅숏으로 막 커밋된 새 행사를 보고 거부한다(리뷰 1차 codex S1-1)."""
    mconn = migration_connect()
    with mconn.transaction():
        world = build_world(mconn, committed_admin)
    confirm, patch, observer = api_connect(), api_connect(), api_connect()
    observer.autocommit = True
    outcome: list[BaseException | None] = [None]
    replacement: object = None
    try:
        replacement = insert(
            confirm,
            "promotions",
            {
                "store_id": world.store_a,
                "source_id": world.source,
                "title": "확정 행사",
                "valid_from": datetime(2026, 12, 8, tzinfo=KST),
                "valid_until": datetime(2026, 12, 14, tzinfo=KST),
                "replaces_id": world.promo_a,
                "confirm_key": f"confirm-{uuid.uuid4().hex}",
            },
        )
        confirm.execute("update app.promotions set active = false where id = %s", (world.promo_a,))

        def reactivate() -> None:
            try:
                with patch.transaction():
                    patch.execute(
                        "update app.promotions set active = true where id = %s", (world.promo_a,)
                    )
            except psycopg.Error as err:
                outcome[0] = err

        thread = threading.Thread(target=reactivate)
        thread.start()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            row = observer.execute(
                "select wait_event_type from pg_stat_activity where pid = %s",
                (patch.info.backend_pid,),
            ).fetchone()
            if row is not None and row[0] == "Lock":
                break
            time.sleep(0.01)
        else:
            raise AssertionError("재활성화가 행 잠금을 기다리지 않았다")
        confirm.commit()
        thread.join(timeout=10)
        err = outcome[0]
        assert isinstance(err, psycopg.Error), err
        assert err.diag.constraint_name == "promotions_replaced_stays_inactive"
        active = scalar(mconn, "select active from app.promotions where id = %s", (world.promo_a,))
        assert active is False
    finally:
        for conn in (confirm, patch, observer):
            conn.close()
        with mconn.transaction():
            if replacement is not None:
                mconn.execute("delete from app.promotions where id = %s", (replacement,))
        cleanup(mconn, world)
        mconn.close()


def test_non_promotion_price_cannot_link_promotion(db: Conn, world: World) -> None:
    """기간 확정은 행사에 연결된 현재 가격을 정정한다.
    비행사가는 행사에 연결될 수 없으므로 만날 일이 없다(리뷰 1차 codex S2-2)."""
    for price_type in ("REGULAR", "MEMBER", "CLEARANCE"):
        extra: dict[str, object] = {}
        if price_type == "MEMBER":
            extra["conditions"] = Jsonb({"description": "회원"})
        with violates(db, CHECK, "price_records_promotion_iff_type"):
            insert_price(db, world, price_type=price_type, promotion_id=world.promo_a, **extra)
    linked = insert_price(db, world, price_type="PROMOTION", promotion_id=world.promo_a)
    types = db.execute(
        "select distinct price_type from app.price_records where promotion_id = %s",
        (world.promo_a,),
    ).fetchall()
    assert types == [("PROMOTION",)] and linked


# ── 재리뷰 1: 현재 기록·활성 행사의 기간 범위 ──

UTC0 = UTC


@pytest.mark.parametrize(
    "overrides",
    [
        {"valid_from": datetime(1999, 12, 31, 23, 59, 59, tzinfo=UTC0)},
        {"valid_until": datetime(2100, 1, 1, tzinfo=UTC0)},
        # 한쪽만 있는 기간의 반대쪽 경계(재리뷰 2 codex S1-R2)
        {"valid_from": datetime(2100, 1, 1, tzinfo=UTC0)},
        {"valid_until": datetime(1999, 12, 31, 23, 59, 59, 999999, tzinfo=UTC0)},
    ],
    ids=["start_before", "end_after", "start_only_after", "end_only_before"],
)
def test_current_price_period_range(db: Conn, world: World, overrides: dict[str, object]) -> None:
    with violates(db, CHECK, "price_records_period_range"):
        insert_price(db, world, **overrides)


@pytest.mark.parametrize("sides", ["both", "start_only", "end_only"])
def test_price_period_range_edges_accepted(db: Conn, world: World, sides: str) -> None:
    period = {
        "valid_from": datetime(2000, 1, 1, tzinfo=UTC0),
        "valid_until": datetime(2099, 12, 31, 23, 59, 59, 999999, tzinfo=UTC0),
    }
    if sides == "start_only":
        del period["valid_until"]
    elif sides == "end_only":
        del period["valid_from"]
    with accepted(db):
        insert_price(db, world, **period)


def test_current_price_observed_at_max(db: Conn, world: World) -> None:
    with violates(db, CHECK, "price_records_observed_at_max"):
        insert_price(db, world, observed_at=datetime(2100, 1, 1, tzinfo=UTC0))


@pytest.mark.parametrize(
    "period",
    [
        {"valid_until": datetime(2100, 1, 1, 3, tzinfo=UTC0)},
        {"valid_from": datetime(1999, 12, 31, tzinfo=UTC0)},
        {"valid_from": datetime(2100, 1, 1, tzinfo=UTC0)},
        {"valid_until": datetime(1999, 12, 31, 23, 59, 59, 999999, tzinfo=UTC0)},
    ],
    ids=["end_after", "start_before", "start_only_after", "end_only_before"],
)
def test_active_promotion_period_range(mdb: Conn, mworld: World, period: dict[str, object]) -> None:
    base: dict[str, object] = {
        "store_id": mworld.store_a,
        "source_id": mworld.source,
        "title": "긴 행사",
        **period,
    }
    with violates(mdb, CHECK, "promotions_period_range"):
        insert(mdb, "promotions", base)
    inactive = insert(mdb, "promotions", {**base, "active": False})  # 비활성은 둔다
    with violates(mdb, CHECK, "promotions_period_range"):  # 다시 활성화는 막힌다
        mdb.execute("update app.promotions set active = true where id = %s", (inactive,))


def test_correcting_and_revoking_current_rows_pass_new_checks(db: Conn, world: World) -> None:
    """정정(superseded_at 설정)·철회 UPDATE는 행을 과거로 만들 뿐이라 새 CHECK에 걸리지 않는다."""
    edge = {
        "valid_from": datetime(2000, 1, 1, tzinfo=UTC0),
        "valid_until": datetime(2099, 12, 31, 23, 59, 59, 999999, tzinfo=UTC0),
    }
    original = insert_price(db, world, quantity=31, **edge)
    with accepted(db):
        insert_price(db, world, quantity=31, sale_price=1190, supersedes_id=original, **edge)
    with accepted(db):
        revoke(db, world, original)
