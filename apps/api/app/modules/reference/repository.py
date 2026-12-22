import uuid
from datetime import date, datetime

from psycopg import sql

from app.db.connection import Conn, Row
from app.modules.reference.provider import Observation

# 비정상 종료(프로세스 중단 등)로 RUNNING이 남아도 다음 수집이 막히지 않게 한다
STALE_RUNNING = "10 minutes"

LOG_SELECT = sql.SQL(
    "select l.id, l.source_type as source, l.origin, l.status, l.observed_on, l.item_count,"
    " l.inserted_count, l.updated_count, l.unchanged_count, l.error_code,"
    " a.display_name as requested_by_name, l.started_at, l.finished_at"
    " from app.source_sync_logs l join app.admin_users a on a.id = l.requested_by"
)


def expire_stale(conn: Conn, source: str, origin: str) -> None:
    conn.execute(
        "update app.source_sync_logs set status = 'FAILED', error_code = 'expired',"
        " finished_at = now()"
        " where source_type = %s and origin = %s and status = 'RUNNING'"
        f" and started_at < now() - interval '{STALE_RUNNING}'",
        (source, origin),
    )


def insert_log(conn: Conn, source: str, origin: str, requested_by: uuid.UUID) -> uuid.UUID:
    row = conn.execute(
        "insert into app.source_sync_logs (source_type, origin, requested_by)"
        " values (%s, %s, %s) returning id",
        (source, origin, requested_by),
    ).fetchone()
    assert row is not None
    new_id = row["id"]
    assert isinstance(new_id, uuid.UUID)
    return new_id


def finish_ok(
    conn: Conn, log_id: uuid.UUID, observed_on: date, total: int, inserted: int, updated: int
) -> bool:
    """이 기록이 아직 RUNNING일 때만 SUCCEEDED로. 바꾸지 못하면(만료로 이미 FAILED 등) False."""
    cur = conn.execute(
        "update app.source_sync_logs set status = 'SUCCEEDED', observed_on = %s, item_count = %s,"
        " inserted_count = %s, updated_count = %s, unchanged_count = %s, finished_at = now()"
        " where id = %s and status = 'RUNNING'",
        (observed_on, total, inserted, updated, total - inserted - updated, log_id),
    )
    return cur.rowcount == 1


def finish_failed(conn: Conn, log_id: uuid.UUID, error_code: str) -> None:
    conn.execute(
        "update app.source_sync_logs set status = 'FAILED', error_code = %s, finished_at = now()"
        " where id = %s and status = 'RUNNING'",
        (error_code, log_id),
    )


def get_log(conn: Conn, log_id: uuid.UUID) -> Row | None:
    return conn.execute(
        sql.SQL("{select} where l.id = %s").format(select=LOG_SELECT), (log_id,)
    ).fetchone()


def latest_logs(conn: Conn, origin: str) -> list[Row]:
    """출처별 마지막 시도·마지막 성공(이 origin만). 읽기만 한다(RUNNING 만료 처리 없음)."""
    query = sql.SQL(
        "with s(source) as (values ('KAMIS'), ('KCA')),"
        " picked as (select s.source,"
        "   (select l.id from app.source_sync_logs l where l.source_type = s.source"
        "     and l.origin = %(origin)s order by l.started_at desc, l.id desc limit 1)"
        "   as attempt_id,"
        "   (select l.id from app.source_sync_logs l where l.source_type = s.source"
        "     and l.origin = %(origin)s and l.status = 'SUCCEEDED'"
        "     order by l.started_at desc, l.id desc limit 1) as success_id"
        "   from s)"
        " select p.source as picked_source, p.attempt_id, p.success_id, x.*"
        " from picked p left join ({select}) x on x.id in (p.attempt_id, p.success_id)"
        " order by p.source"
    ).format(select=LOG_SELECT)
    return conn.execute(query, {"origin": origin}).fetchall()


def list_logs(
    conn: Conn, source: str | None, after: tuple[datetime, uuid.UUID] | None, limit: int
) -> list[Row]:
    query = sql.SQL(
        "{select} where (%(source)s::text is null or l.source_type = %(source)s)"
        " and (%(after_at)s::timestamptz is null"
        "      or (l.started_at, l.id) < (%(after_at)s, %(after_id)s))"
        " order by l.started_at desc, l.id desc limit %(limit)s"
    ).format(select=LOG_SELECT)
    return conn.execute(
        query,
        {
            "source": source,
            "after_at": after[0] if after else None,
            "after_id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def upsert_item(conn: Conn, source: str, origin: str, obs: Observation) -> uuid.UUID:
    row = conn.execute(
        "insert into app.reference_items (source, origin, source_item_key, name)"
        " values (%s, %s, %s, %s)"
        " on conflict (source, origin, source_item_key) do update set name = excluded.name"
        " returning id",
        (source, origin, obs.item_key, obs.name),
    ).fetchone()
    assert row is not None
    item_id = row["id"]
    assert isinstance(item_id, uuid.UUID)
    return item_id


def upsert_price(
    conn: Conn, item_id: uuid.UUID, source: str, origin: str, obs: Observation, log_id: uuid.UUID
) -> str:
    """ "inserted" | "updated" | "unchanged". 같은 (품목, 범위, 기준일)은 한 행만 남고, 값이 같으면
    행을 건드리지 않는다(수집 시각도 그대로)."""
    row = conn.execute(
        "insert into app.reference_prices (item_id, source, origin, scope_code, scope_label,"
        " observed_on, price, unit, on_discount, discount_start, discount_end, plus_one,"
        " sync_log_id) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " on conflict (item_id, scope_code, observed_on) do update set"
        " price = excluded.price, unit = excluded.unit, on_discount = excluded.on_discount,"
        " discount_start = excluded.discount_start, discount_end = excluded.discount_end,"
        " plus_one = excluded.plus_one, sync_log_id = excluded.sync_log_id, collected_at = now()"
        " where (app.reference_prices.price, app.reference_prices.unit,"
        "        app.reference_prices.on_discount, app.reference_prices.discount_start,"
        "        app.reference_prices.discount_end, app.reference_prices.plus_one)"
        "   is distinct from (excluded.price, excluded.unit, excluded.on_discount,"
        "        excluded.discount_start, excluded.discount_end, excluded.plus_one)"
        " returning (xmax = 0) as inserted",
        (
            item_id,
            source,
            origin,
            obs.scope_code,
            obs.scope_label,
            obs.observed_on,
            obs.price,
            obs.unit,
            obs.on_discount,
            obs.discount_start,
            obs.discount_end,
            obs.plus_one,
            log_id,
        ),
    ).fetchone()
    if row is None:
        return "unchanged"
    return "inserted" if row["inserted"] else "updated"


def list_items(
    conn: Conn,
    origin: str,
    source: str | None,
    query_text: str | None,
    after: tuple[datetime, uuid.UUID] | None,
    limit: int,
) -> list[Row]:
    query = sql.SQL(
        "select i.id, i.source, i.origin, i.source_item_key, i.name, i.created_at,"
        " (select max(p.observed_on) from app.reference_prices p where p.item_id = i.id)"
        "   as latest_observed_on"
        " from app.reference_items i where i.origin = %(origin)s"
        " and (%(source)s::text is null or i.source = %(source)s)"
        " and (%(q)s::text is null or i.name ilike '%%' || %(q)s || '%%' escape '\\')"
        " and (%(after_at)s::timestamptz is null"
        "      or (i.created_at, i.id) < (%(after_at)s, %(after_id)s))"
        " order by i.created_at desc, i.id desc limit %(limit)s"
    )
    return conn.execute(
        query,
        {
            "origin": origin,
            "source": source,
            "q": query_text,
            "after_at": after[0] if after else None,
            "after_id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def item_exists(conn: Conn, item_id: uuid.UUID, origin: str) -> bool:
    return (
        conn.execute(
            "select 1 from app.reference_items where id = %s and origin = %s", (item_id, origin)
        ).fetchone()
        is not None
    )


def list_prices(
    conn: Conn,
    item_id: uuid.UUID,
    after: tuple[date, str, uuid.UUID] | None,
    limit: int,
) -> list[Row]:
    query = sql.SQL(
        "select p.id, p.item_id, p.source, p.origin, p.scope_code, p.scope_label, p.observed_on,"
        " p.price::numeric as price, p.unit, p.on_discount, p.discount_start, p.discount_end,"
        " p.plus_one, p.collected_at"
        " from app.reference_prices p where p.item_id = %(item_id)s"
        " and (%(after_on)s::date is null"
        "      or (p.observed_on, p.scope_code, p.id)"
        "         < (%(after_on)s, %(after_scope)s, %(after_id)s))"
        " order by p.observed_on desc, p.scope_code desc, p.id desc limit %(limit)s"
    )
    return conn.execute(
        query,
        {
            "item_id": item_id,
            "after_on": after[0] if after else None,
            "after_scope": after[1] if after else None,
            "after_id": after[2] if after else None,
            "limit": limit,
        },
    ).fetchall()
