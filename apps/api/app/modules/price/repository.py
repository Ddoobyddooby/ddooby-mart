import uuid
from datetime import datetime
from typing import Any

from psycopg import sql
from psycopg.types.json import Jsonb

from app.db.connection import Conn, Row

ADMIN_SELECT = sql.SQL(
    "select pr.id, pr.store_id, s.name as store_name, pr.store_product_id,"
    " sp.product_id, p.name as product_name, pr.price_type, pr.sale_price::numeric,"
    " pr.regular_price::numeric,"
    " pr.promotion_id, pm.title as promotion_title, pr.source_id, ps.source_type,"
    " ps.label as source_label, pr.buy_count, pr.free_count, pr.conditions,"
    " pr.quantity, pr.quantity_unit, pr.pack_count, pr.observed_at, pr.valid_from,"
    " pr.valid_until, pr.published_at, pr.supersedes_id, pr.superseded_at, pr.revoked_at,"
    " pr.revoke_reason, a.display_name as created_by_name,"
    " case when pr.revoked_at is not null then 'REVOKED'"
    "      when pr.superseded_at is not null then 'SUPERSEDED' else 'CURRENT' end as state"
    " from app.price_records pr"
    " join app.stores s on s.id = pr.store_id"
    " join app.store_products sp on sp.id = pr.store_product_id"
    " join app.products p on p.id = sp.product_id"
    " left join app.promotions pm on pm.id = pr.promotion_id"
    " join app.price_sources ps on ps.id = pr.source_id"
    " join app.admin_users a on a.id = pr.created_by"
)

# 기록 내용(멱등 비교·정정 무변경 판정·기간 확정 복사에 쓰는 열)
RAW_COLUMNS = (
    "id, store_id, store_product_id, promotion_id, source_id, price_type, sale_price,"
    " regular_price, quantity, quantity_unit, pack_count, buy_count, free_count, conditions,"
    " observed_at, valid_from, valid_until, idempotency_key, supersedes_id, superseded_at,"
    " revoked_at"
)


def list_admin(
    conn: Conn,
    filters: dict[str, Any],
    current_only: bool,
    after: tuple[datetime, uuid.UUID] | None,
    limit: int,
) -> list[Row]:
    query = sql.SQL(
        "{select} where (%(store_product_id)s::uuid is null"
        "        or pr.store_product_id = %(store_product_id)s)"
        " and (%(store_id)s::uuid is null or pr.store_id = %(store_id)s)"
        " and (%(product_id)s::uuid is null or sp.product_id = %(product_id)s)"
        " and (%(promotion_id)s::uuid is null or pr.promotion_id = %(promotion_id)s)"
        " and (%(price_type)s::text is null or pr.price_type = %(price_type)s)"
        " and (not %(current_only)s or (pr.revoked_at is null and pr.superseded_at is null))"
        " and (%(after_at)s::timestamptz is null"
        "      or (pr.published_at, pr.id) < (%(after_at)s, %(after_id)s))"
        " order by pr.published_at desc, pr.id desc limit %(limit)s"
    ).format(select=ADMIN_SELECT)
    return conn.execute(
        query,
        {
            **filters,
            "current_only": current_only,
            "after_at": after[0] if after else None,
            "after_id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def get_admin(conn: Conn, price_id: uuid.UUID) -> Row | None:
    return conn.execute(
        sql.SQL("{select} where pr.id = %s").format(select=ADMIN_SELECT), (price_id,)
    ).fetchone()


def get_raw(conn: Conn, price_id: uuid.UUID) -> Row | None:
    query = "select " + RAW_COLUMNS + " from app.price_records where id = %s"
    return conn.execute(query, (price_id,)).fetchone()  # pyright: ignore[reportArgumentType]


def get_raw_by_key(conn: Conn, idempotency_key: str) -> Row | None:
    query = "select " + RAW_COLUMNS + " from app.price_records where idempotency_key = %s"
    return conn.execute(query, (idempotency_key,)).fetchone()  # pyright: ignore[reportArgumentType]


def chain(conn: Conn, price_id: uuid.UUID) -> list[Row]:
    """같은 정정 체인 전체(처음 기록부터, 오래된 순)."""
    query = sql.SQL(
        "with recursive back as ("
        "  select id, supersedes_id from app.price_records where id = %(id)s"
        "  union all"
        "  select p.id, p.supersedes_id"
        "  from app.price_records p join back b on p.id = b.supersedes_id"
        "), root as (select id from back where supersedes_id is null),"
        " fwd as ("
        "  select id, 0 as depth from root"
        "  union all"
        "  select p.id, f.depth + 1 from app.price_records p join fwd f on p.supersedes_id = f.id"
        ")"
        " {select} join fwd on fwd.id = pr.id order by fwd.depth"
    ).format(select=ADMIN_SELECT)
    return conn.execute(query, {"id": price_id}).fetchall()


def latest_in_chain(conn: Conn, price_id: uuid.UUID) -> uuid.UUID:
    """이 기록 뒤로 이어지는 정정의 마지막 기록 id(정정이 없으면 자신)."""
    row = conn.execute(
        "with recursive fwd as ("
        "  select id, 0 as depth from app.price_records where id = %s"
        "  union all"
        "  select p.id, f.depth + 1 from app.price_records p join fwd f on p.supersedes_id = f.id"
        ") select id from fwd order by depth desc limit 1",
        (price_id,),
    ).fetchone()
    assert row is not None
    found = row["id"]
    assert isinstance(found, uuid.UUID)
    return found


def insert(conn: Conn, values: dict[str, Any]) -> uuid.UUID:
    data = {k: Jsonb(v) if k == "conditions" else v for k, v in values.items()}
    query = sql.SQL("insert into app.price_records ({cols}) values ({vals}) returning id").format(
        cols=sql.SQL(", ").join(sql.Identifier(k) for k in data),
        vals=sql.SQL(", ").join(sql.Placeholder(k) for k in data),
    )
    row = conn.execute(query, data).fetchone()
    assert row is not None
    new_id = row["id"]
    assert isinstance(new_id, uuid.UUID)
    return new_id


def revoke(conn: Conn, price_id: uuid.UUID, revoked_by: uuid.UUID, reason: str) -> bool:
    # revoked_at은 T04 트리거가 행 잠금 뒤 clock_timestamp()로 덮어쓴다
    cur = conn.execute(
        "update app.price_records set revoked_at = now(), revoked_by = %s, revoke_reason = %s"
        " where id = %s",
        (revoked_by, reason, price_id),
    )
    return cur.rowcount == 1


def current_for_promotion(conn: Conn, promotion_id: uuid.UUID) -> list[Row]:
    """행사에 연결된 현재 가격(철회·정정 안 된 것). 마트별 상품·id 순(잠금 순서 고정)."""
    query = (
        "select " + RAW_COLUMNS + " from app.price_records"
        " where promotion_id = %s and revoked_at is null and superseded_at is null"
        " order by store_product_id, id"
    )
    return conn.execute(query, (promotion_id,)).fetchall()  # pyright: ignore[reportArgumentType]
