"""DB 테스트 도우미: 기준 행 만들기와 제약 위반 단언."""

import itertools
import os
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import LiteralString

import psycopg
import pytest
from psycopg import sql

Conn = psycopg.Connection[tuple[object, ...]]

# SQLSTATE
CHECK = "23514"
UNIQUE = "23505"
FK = "23503"
NOT_NULL = "23502"
INTEGRITY = "23000"  # 트리거가 올리는 무결성 위반(제약 이름 포함)
PRIVILEGE = "42501"
OUT_OF_RANGE = "22003"

_QUANTITY_SEQ = itertools.count(1)
OBSERVED_AT = datetime(2026, 12, 11, 3, 0, tzinfo=UTC)


def new_key() -> str:
    return f"t04-{uuid.uuid4().hex}"


def insert(conn: Conn, table: str, values: dict[str, object]) -> uuid.UUID:
    query = sql.SQL("insert into app.{} ({}) values ({}) returning id").format(
        sql.Identifier(table),
        sql.SQL(", ").join(sql.Identifier(c) for c in values),
        sql.SQL(", ").join(sql.Placeholder() * len(values)),
    )
    row = conn.execute(query, list(values.values())).fetchone()
    assert row is not None
    value = row[0]
    assert isinstance(value, uuid.UUID)
    return value


def scalar(conn: Conn, query: LiteralString, params: tuple[object, ...] = ()) -> object:
    row = conn.execute(query, params).fetchone()
    assert row is not None
    return row[0]


@contextmanager
def violates(
    conn: Conn, sqlstate: str, constraint: str | None = None, *, column: str | None = None
) -> Generator[None]:
    """블록이 정확히 이 SQLSTATE(+제약 이름 또는 열)로 실패하는지 본다. 세이브포인트로 감싼다."""
    with pytest.raises(psycopg.Error) as caught, conn.transaction():
        yield
    err = caught.value
    assert err.sqlstate == sqlstate, f"{err.sqlstate} {err.diag.constraint_name}: {err}"
    if constraint is not None:
        assert err.diag.constraint_name == constraint, str(err)
    if column is not None:
        assert err.diag.column_name == column, str(err)


@contextmanager
def accepted(conn: Conn) -> Generator[None]:
    """성공 케이스도 세이브포인트 안에서 실행해 같은 테스트의 다음 케이스에 영향이 없게 한다."""
    with conn.transaction(force_rollback=True):
        yield


@dataclass(frozen=True)
class World:
    admin: uuid.UUID
    region: uuid.UUID
    store_a: uuid.UUID
    store_b: uuid.UUID
    category: uuid.UUID
    group: uuid.UUID
    product: uuid.UUID
    product2: uuid.UUID
    sp_a: uuid.UUID  # store_a x product
    sp_a2: uuid.UUID  # store_a x product2
    sp_b: uuid.UUID  # store_b x product
    source: uuid.UUID
    promo_a: uuid.UUID
    promo_b: uuid.UUID


def build_world(conn: Conn, admin: uuid.UUID) -> World:
    tag = uuid.uuid4().hex[:10]
    region = insert(conn, "regions", {"code": f"t04-{tag}", "name": "테스트 지역"})
    store_a = insert(conn, "stores", {"region_id": region, "name": "A마트"})
    store_b = insert(conn, "stores", {"region_id": region, "name": "B마트"})
    category = insert(
        conn,
        "categories",
        {"code": f"t04-{tag}", "name": "라면", "base_quantity": Decimal(100), "base_unit": "g"},
    )
    group = insert(conn, "product_groups", {"category_id": category, "name": "신라면"})
    product = insert(conn, "products", product_values(group))
    product2 = insert(conn, "products", product_values(group, name="신라면 멀티"))
    sp_a = insert(conn, "store_products", {"store_id": store_a, "product_id": product})
    sp_a2 = insert(conn, "store_products", {"store_id": store_a, "product_id": product2})
    sp_b = insert(conn, "store_products", {"store_id": store_b, "product_id": product})
    source = insert(
        conn, "price_sources", {"source_type": "MANUAL", "label": "직접 입력", "created_by": admin}
    )
    promo_a = insert(
        conn, "promotions", {"store_id": store_a, "source_id": source, "title": "A 주말 특가"}
    )
    promo_b = insert(
        conn, "promotions", {"store_id": store_b, "source_id": source, "title": "B 주말 특가"}
    )
    return World(
        admin=admin,
        region=region,
        store_a=store_a,
        store_b=store_b,
        category=category,
        group=group,
        product=product,
        product2=product2,
        sp_a=sp_a,
        sp_a2=sp_a2,
        sp_b=sp_b,
        source=source,
        promo_a=promo_a,
        promo_b=promo_b,
    )


def product_values(group: uuid.UUID, **overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "group_id": group,
        "product_type": "STANDARD",
        # 같은 상품군 안 중복 판정(T07 products_identity_key)에 걸리지 않게 이름을 매번 다르게 한다
        "name": f"신라면 {uuid.uuid4().hex[:8]}",
        "quantity": Decimal(120),
        "quantity_unit": "g",
    }
    values.update(overrides)
    return values


def price_values(w: World, **overrides: object) -> dict[str, object]:
    """모든 제약을 통과하는 기준 가격 행. 실패 케이스는 한 필드만 바꾼다."""
    values: dict[str, object] = {
        "store_id": w.store_a,
        "store_product_id": w.sp_a,
        "source_id": w.source,
        "price_type": "REGULAR",
        "sale_price": 1290,
        # 기본 행마다 내용이 달라야 같은 관측일 중복 거부(T08 price_records_duplicate_current)에
        # 걸리지 않는다. 내용량만 행마다 다르게 둔다(다른 값을 보는 테스트는 직접 넘긴다)
        "quantity": Decimal(next(_QUANTITY_SEQ)),
        "quantity_unit": "ea",
        "observed_at": OBSERVED_AT,
        "idempotency_key": new_key(),
        "created_by": w.admin,
    }
    values.update(overrides)
    return values


def insert_price(conn: Conn, w: World, **overrides: object) -> uuid.UUID:
    return insert(conn, "price_records", price_values(w, **overrides))


def revoke(conn: Conn, w: World, price_id: uuid.UUID, reason: str = "오입력") -> None:
    conn.execute(
        "update app.price_records set revoked_at = now(), revoked_by = %s, revoke_reason = %s"
        " where id = %s",
        (w.admin, reason, price_id),
    )


def check_speed(limit_ms: float, **took_ms: float) -> None:
    """시간 상한은 CI에서만 강제한다. 로컬은 다른 탭의 부하로 흔들려 재기만 한다(점검 S3-6).

    로컬에서도 지키는 것은 쿼리 수(CountingConn)와 결과다. CI=true는 GitHub Actions가 넣는다.
    """
    print(", ".join(f"{name} {ms:.1f}ms" for name, ms in took_ms.items()))
    if os.environ.get("CI") == "true":
        slow = {name: ms for name, ms in took_ms.items() if ms >= limit_ms}
        assert not slow, f"{limit_ms}ms를 넘었다"


def insert_many(conn: Conn, table: str, rows: list[dict[str, object]]) -> None:
    """여러 행을 INSERT 한 문장으로 넣는다(행마다 같은 열)."""
    columns = list(rows[0])
    row_sql = sql.SQL("({})").format(sql.SQL(", ").join(sql.Placeholder() * len(columns)))
    query = sql.SQL("insert into app.{} ({}) values {}").format(
        sql.Identifier(table),
        sql.SQL(", ").join(sql.Identifier(c) for c in columns),
        sql.SQL(", ").join([row_sql] * len(rows)),
    )
    conn.execute(query, [row[c] for row in rows for c in columns])


def add_source(
    conn: Conn, w: World, source_type: str = "RECEIPT", store: uuid.UUID | None = None
) -> uuid.UUID:
    values: dict[str, object] = {
        "source_type": source_type,
        "label": f"{source_type} 출처",
        "store_id": store,
        "created_by": w.admin,
    }
    return insert(conn, "price_sources", values)


def cleanup(conn: Conn, world: World) -> None:
    """커밋한 기준 행과 거기에 붙은 가격·행사·출처를 migration 역할로 지운다."""
    stores = [world.store_a, world.store_b]
    conn.rollback()  # 실패한 단언이 남긴 중단 트랜잭션을 정리한다
    with conn.transaction():
        # 정정 체인은 RESTRICT라 끝(정정되지 않은 행)부터 지운다.
        while True:
            cur = conn.execute(
                "delete from app.price_records p where p.store_id = any(%s) and not exists"
                " (select 1 from app.price_records c where c.supersedes_id = p.id)",
                (stores,),
            )
            if cur.rowcount == 0:
                break
        conn.execute("delete from app.promotions where store_id = any(%s)", (stores,))
        conn.execute("delete from app.store_products where store_id = any(%s)", (stores,))
        conn.execute(
            "delete from app.price_sources where id = %s or store_id = any(%s)",
            (world.source, stores),
        )
        conn.execute("delete from app.products where group_id = %s", (world.group,))
        conn.execute("delete from app.product_groups where id = %s", (world.group,))
        conn.execute("delete from app.categories where id = %s", (world.category,))
        conn.execute("delete from app.stores where id = any(%s)", (stores,))
        conn.execute("delete from app.regions where id = %s", (world.region,))
