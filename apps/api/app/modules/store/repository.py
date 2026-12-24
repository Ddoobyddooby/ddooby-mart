import uuid
from datetime import datetime

from psycopg import sql

from app.db.connection import Conn, Row

PUBLIC_SELECT = sql.SQL(
    "select s.id, r.code as region_code, s.name, s.address"
    " from app.stores s join app.regions r on r.id = s.region_id"
)
ADMIN_SELECT = sql.SQL(
    "select s.id, s.region_id, r.code as region_code, s.name, s.address, s.active,"
    " s.created_at, s.updated_at from app.stores s join app.regions r on r.id = s.region_id"
)


def list_public(
    conn: Conn, region_code: str | None, after: tuple[str, uuid.UUID] | None, limit: int
) -> list[Row]:
    # 비활성 마트와 비활성 지역의 마트는 소비자에게 보이지 않는다(2026-12-11 사용자 결정).
    query = sql.SQL(
        "{select} where s.active and r.active"
        " and (%(region)s::text is null or r.code = %(region)s)"
        " and (%(after_name)s::text is null or (s.name, s.id) > (%(after_name)s, %(after_id)s))"
        " order by s.name, s.id limit %(limit)s"
    ).format(select=PUBLIC_SELECT)
    return conn.execute(
        query,
        {
            "region": region_code,
            "after_name": after[0] if after else None,
            "after_id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def get_public(conn: Conn, store_id: uuid.UUID) -> Row | None:
    query = sql.SQL("{select} where s.id = %s and s.active and r.active").format(
        select=PUBLIC_SELECT
    )
    return conn.execute(query, (store_id,)).fetchone()


def list_admin(
    conn: Conn,
    active: bool | None,
    region_id: uuid.UUID | None,
    after: tuple[str, uuid.UUID] | None,
    limit: int,
) -> list[Row]:
    query = sql.SQL(
        "{select} where (%(active)s::boolean is null or s.active = %(active)s)"
        " and (%(region_id)s::uuid is null or s.region_id = %(region_id)s)"
        " and (%(after_name)s::text is null or (s.name, s.id) > (%(after_name)s, %(after_id)s))"
        " order by s.name, s.id limit %(limit)s"
    ).format(select=ADMIN_SELECT)
    return conn.execute(
        query,
        {
            "active": active,
            "region_id": region_id,
            "after_name": after[0] if after else None,
            "after_id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def get_admin(conn: Conn, store_id: uuid.UUID) -> Row | None:
    return conn.execute(
        sql.SQL("{select} where s.id = %s").format(select=ADMIN_SELECT), (store_id,)
    ).fetchone()


def lock_active_region(conn: Conn, region_id: uuid.UUID) -> bool:
    """지역이 있고 활성이면 True.

    행을 FOR SHARE로 잠가 이 트랜잭션이 끝날 때까지 지역 비활성화(UPDATE)를 기다리게 한다.
    """
    row = conn.execute(
        "select active from app.regions where id = %s for share", (region_id,)
    ).fetchone()
    return row is not None and row["active"] is True


def insert(conn: Conn, region_id: uuid.UUID, name: str, address: str | None) -> uuid.UUID:
    row = conn.execute(
        "insert into app.stores (region_id, name, address) values (%s, %s, %s) returning id",
        (region_id, name, address),
    ).fetchone()
    assert row is not None
    store_id = row["id"]
    assert isinstance(store_id, uuid.UUID)
    return store_id


def update(conn: Conn, store_id: uuid.UUID, changes: dict[str, object]) -> bool:
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder(k)) for k in changes
    )
    cur = conn.execute(
        sql.SQL("update app.stores set {sets} where id = %(id)s").format(sets=assignments),
        {**changes, "id": store_id},
    )
    return cur.rowcount == 1


def regular_records(conn: Conn, store_id: uuid.UUID, since: datetime, until: datetime) -> list[Row]:
    """마트 일반가(T26) 후보: 이 마트의 활성 매핑·실효 활성 상품의 현재 `REGULAR` 기록 중 관측이
    [now - 168시간, now + 5분]인 것. 상품·카테고리 정보를 함께 읽는다(상품마다 추가 쿼리 없음).

    그 밖의 기록은 엔진도 제외하므로(stale·future_observed) 걸러도 결과가 같다. 기간·금액·규격
    판정과 대표 선정은 엔진이 한다. 마트·지역 활성은 호출 전에 확인한다.
    """
    return conn.execute(
        "select pr.id, pr.store_id, sp.product_id, pr.price_type, pr.sale_price,"
        " pr.regular_price, pr.quantity, pr.quantity_unit, pr.pack_count, pr.buy_count,"
        " pr.free_count, pr.conditions, pr.observed_at, pr.valid_from, pr.valid_until,"
        " ps.source_type,"
        " p.group_id, p.product_type, p.name as product_name, p.brand, p.origin,"
        " p.quantity as product_quantity, p.quantity_unit as product_quantity_unit,"
        " p.pack_count as product_pack_count,"
        " c.code as category_code, c.name as category_name, c.sort_order as category_sort_order,"
        " coalesce(p.base_quantity, c.base_quantity) as base_quantity,"
        " coalesce(p.base_unit, c.base_unit) as base_unit"
        " from app.store_products sp"
        " join app.products p on p.id = sp.product_id and p.active"
        " join app.product_groups g on g.id = p.group_id and g.active"
        " join app.categories c on c.id = g.category_id and c.active"
        # 매핑별로 찾는다(5.16 regular_records와 같은 방식)
        " join lateral (select * from app.price_records"
        " where store_product_id = sp.id and price_type = 'REGULAR'"
        " and superseded_at is null and revoked_at is null"
        " and observed_at >= %(since)s and observed_at <= %(until)s offset 0"
        " ) pr on pr.store_id = sp.store_id"
        " join app.price_sources ps on ps.id = pr.source_id"
        " where sp.store_id = %(store)s and sp.active",
        {"store": store_id, "since": since, "until": until},
    ).fetchall()
