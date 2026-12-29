import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from psycopg import sql
from psycopg.types.json import Jsonb

from app.db.connection import Conn, Row

_FROM = sql.SQL(
    " from app.products p join app.product_groups g on g.id = p.group_id"
    " join app.categories c on c.id = g.category_id"
)
ADMIN_SELECT = sql.SQL(
    "select p.id, p.group_id, g.name as group_name, g.category_id, c.code as category_code,"
    " p.product_type, p.name, p.brand, p.manufacturer, p.origin, p.quantity, p.quantity_unit,"
    " p.pack_count, p.base_quantity, p.base_unit,"
    " coalesce(p.base_quantity, c.base_quantity) as effective_base_quantity,"
    " coalesce(p.base_unit, c.base_unit) as effective_base_unit,"
    " p.attributes, p.active, p.created_at, p.updated_at{from_}"
).format(from_=_FROM)
# 공개 노출(실효 활성) = 상품·상품군·카테고리 모두 활성(2026-12-12 claude-main 공통 계약 A)
PUBLIC_SELECT = sql.SQL(
    "select p.id, p.group_id, g.name as group_name, c.code as category_code, p.product_type,"
    " p.name, p.brand, p.manufacturer, p.origin, p.quantity, p.quantity_unit, p.pack_count,"
    " coalesce(p.base_quantity, c.base_quantity) as base_quantity,"
    " coalesce(p.base_unit, c.base_unit) as base_unit, p.attributes,"
    " coalesce((select array_agg(b.gtin order by b.gtin) from app.product_barcodes b"
    "           where b.product_id = p.id), '{{}}') as barcodes{from_}"
    " where p.active and g.active and c.active"
).format(from_=_FROM)


def list_admin(
    conn: Conn,
    filters: dict[str, Any],
    after: tuple[str, uuid.UUID] | None,
    limit: int,
) -> list[Row]:
    # q: 이름·브랜드의 비교 키(app.product_text_key, 공백 유무·대소문자·전각 무시) 부분 일치.
    # 관리자 찾기용
    query = sql.SQL(
        "{select} where (%(active)s::boolean is null or p.active = %(active)s)"
        " and (%(category_id)s::uuid is null or g.category_id = %(category_id)s)"
        " and (%(group_id)s::uuid is null or p.group_id = %(group_id)s)"
        " and (%(q)s::text is null"
        "      or strpos(app.product_text_key(p.name), app.product_text_key(%(q)s)) > 0"
        "      or strpos(app.product_text_key(p.brand), app.product_text_key(%(q)s)) > 0)"
        " and (%(after_name)s::text is null or (p.name, p.id) > (%(after_name)s, %(after_id)s))"
        " order by p.name, p.id limit %(limit)s"
    ).format(select=ADMIN_SELECT)
    return conn.execute(
        query,
        {
            **filters,
            "after_name": after[0] if after else None,
            "after_id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def get_admin(conn: Conn, product_id: uuid.UUID) -> Row | None:
    return conn.execute(
        sql.SQL("{select} where p.id = %s").format(select=ADMIN_SELECT), (product_id,)
    ).fetchone()


def barcodes_of(conn: Conn, product_id: uuid.UUID) -> list[Row]:
    return conn.execute(
        "select id, raw_code, gtin, created_at from app.product_barcodes"
        " where product_id = %s order by created_at, id",
        (product_id,),
    ).fetchall()


def aliases_of(conn: Conn, product_id: uuid.UUID) -> list[Row]:
    return conn.execute(
        "select id, alias, created_at from app.product_aliases"
        " where product_id = %s order by created_at, id",
        (product_id,),
    ).fetchall()


def get_public(conn: Conn, product_id: uuid.UUID) -> Row | None:
    return conn.execute(
        sql.SQL("{select} and p.id = %s").format(select=PUBLIC_SELECT), (product_id,)
    ).fetchone()


def get_public_by_gtin(conn: Conn, gtin: str) -> Row | None:
    query = sql.SQL(
        "{select} and p.id = (select b.product_id from app.product_barcodes b where b.gtin = %s)"
    ).format(select=PUBLIC_SELECT)
    return conn.execute(query, (gtin,)).fetchone()


def lock_group(conn: Conn, group_id: uuid.UUID) -> Row | None:
    """상품군과 카테고리를 FOR SHARE로 잠그고 실효 활성·카테고리·기준 단위를 돌려준다.

    잠금은 이 트랜잭션이 끝날 때까지 상품군·카테고리 비활성화(UPDATE)를 기다리게 한다(T06 방식).
    """
    return conn.execute(
        "select g.active and c.active as active, g.category_id, c.base_unit"
        " from app.product_groups g join app.categories c on c.id = g.category_id"
        " where g.id = %s for share",
        (group_id,),
    ).fetchone()


def category_of(conn: Conn, product_id: uuid.UUID) -> uuid.UUID | None:
    row = conn.execute(
        "select g.category_id from app.products p join app.product_groups g on g.id = p.group_id"
        " where p.id = %s",
        (product_id,),
    ).fetchone()
    if row is None:
        return None
    category_id = row["category_id"]
    assert isinstance(category_id, uuid.UUID)
    return category_id


def insert(conn: Conn, values: dict[str, object]) -> uuid.UUID:
    params = {k: Jsonb(v) if k == "attributes" else v for k, v in values.items()}
    query = sql.SQL("insert into app.products ({cols}) values ({vals}) returning id").format(
        cols=sql.SQL(", ").join(sql.Identifier(k) for k in params),
        vals=sql.SQL(", ").join(sql.Placeholder(k) for k in params),
    )
    row = conn.execute(query, params).fetchone()
    assert row is not None
    product_id = row["id"]
    assert isinstance(product_id, uuid.UUID)
    return product_id


def update(conn: Conn, product_id: uuid.UUID, changes: dict[str, object]) -> bool:
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder(k)) for k in changes
    )
    cur = conn.execute(
        sql.SQL("update app.products set {sets} where id = %(id)s").format(sets=assignments),
        {**changes, "id": product_id},
    )
    return cur.rowcount == 1


def name_key_matches(conn: Conn, product_id: uuid.UUID, text: str) -> bool | None:
    """상품이 없으면 None. 있으면 이름 키가 text의 키와 같은지. 상품 행을 FOR SHARE로 잠근다."""
    row = conn.execute(
        "select app.product_text_key(name) = app.product_text_key(%s) as same"
        " from app.products where id = %s for share",
        (text, product_id),
    ).fetchone()
    return None if row is None else row["same"] is True


def product_exists(conn: Conn, product_id: uuid.UUID) -> bool:
    row = conn.execute(
        "select 1 from app.products where id = %s for share", (product_id,)
    ).fetchone()
    return row is not None


def insert_barcode(conn: Conn, product_id: uuid.UUID, raw_code: str) -> Row:
    row = conn.execute(
        "insert into app.product_barcodes (product_id, raw_code) values (%s, %s)"
        " returning id, raw_code, gtin, created_at",
        (product_id, raw_code),
    ).fetchone()
    assert row is not None
    return row


def barcode_owner(conn: Conn, gtin: str) -> uuid.UUID | None:
    row = conn.execute(
        "select product_id from app.product_barcodes where gtin = %s", (gtin,)
    ).fetchone()
    if row is None:
        return None
    owner = row["product_id"]
    assert isinstance(owner, uuid.UUID)
    return owner


def delete_barcode(conn: Conn, product_id: uuid.UUID, barcode_id: uuid.UUID) -> bool:
    cur = conn.execute(
        "delete from app.product_barcodes where id = %s and product_id = %s",
        (barcode_id, product_id),
    )
    return cur.rowcount == 1


def insert_alias(conn: Conn, product_id: uuid.UUID, alias: str) -> Row:
    row = conn.execute(
        "insert into app.product_aliases (product_id, alias) values (%s, %s)"
        " returning id, alias, created_at",
        (product_id, alias),
    ).fetchone()
    assert row is not None
    return row


def delete_alias(conn: Conn, product_id: uuid.UUID, alias_id: uuid.UUID) -> bool:
    cur = conn.execute(
        "delete from app.product_aliases where id = %s and product_id = %s",
        (alias_id, product_id),
    )
    return cur.rowcount == 1


# ───────────────────────────── 공개 검색(T22, contract 5.16절) ─────────────────────────────

# 상품 수량 단위의 환산 차원과 배수(comparison.units.CONVERTIBLE과 같다. 단·망·팩은 그 단위 그대로)
_DIMENSION = sql.SQL(
    "(case p.quantity_unit when 'kg' then 'g' when 'L' then 'mL' else p.quantity_unit end)"
)
_CONVERTED = sql.SQL(
    "(p.quantity * case p.quantity_unit when 'kg' then 1000 when 'L' then 1000 else 1 end)"
)


def region_id(conn: Conn, region_code: str) -> uuid.UUID | None:
    row = conn.execute(
        "select id from app.regions where code = %s and active", (region_code,)
    ).fetchone()
    found = row["id"] if row else None
    return found if isinstance(found, uuid.UUID) else None


def _text_condition(name: str) -> sql.Composable:
    """이름·브랜드·상품군 이름·별칭의 비교 키 부분 일치(strpos라 %·_·\\에 특별한 뜻 없음).
    별칭은 EXISTS라 상품이 겹치지 않는다."""
    key = sql.SQL("app.product_text_key({}::text)").format(sql.Placeholder(name))
    return sql.SQL(
        "(strpos(app.product_text_key(p.name), {k}) > 0"
        " or strpos(coalesce(app.product_text_key(p.brand), ''), {k}) > 0"
        " or strpos(app.product_text_key(g.name), {k}) > 0"
        " or exists (select 1 from app.product_aliases a where a.product_id = p.id"
        "            and strpos(app.product_text_key(a.alias), {k}) > 0))"
    ).format(k=key)


def _word_condition(i: int, word: Any, params: dict[str, Any]) -> sql.Composable:
    """낱말 i(`search.Word`): 글자 일치, 또는 규격(환산 낱개 내용량 = 낱말 수량, 개는 입수도 본다),
    또는 합친 낱말이면 원래 낱말 모두 글자 일치. params에 값을 넣는다."""
    params[f"w{i}"] = word.text
    alternatives: list[sql.Composable] = [_text_condition(f"w{i}")]
    if word.spec is not None:
        params[f"d{i}"] = word.spec.dimension
        params[f"a{i}"] = word.spec.amount
        dim = sql.SQL("{}::text").format(sql.Placeholder(f"d{i}"))
        amount = sql.SQL("{}::numeric").format(sql.Placeholder(f"a{i}"))
        alternatives.append(
            sql.SQL(
                "(p.quantity is not null and {dimension} = {dim} and {converted} = {amount})"
                " or ({dim} = 'ea' and p.pack_count > 1 and p.pack_count = {amount})"
            ).format(dimension=_DIMENSION, converted=_CONVERTED, dim=dim, amount=amount)
        )
    if word.parts:
        for j, part in enumerate(word.parts):
            params[f"w{i}_{j}"] = part
        alternatives.append(
            sql.SQL("({})").format(
                sql.SQL(" and ").join(_text_condition(f"w{i}_{j}") for j in range(len(word.parts)))
            )
        )
    return sql.SQL("({})").format(sql.SQL(" or ").join(alternatives))


# 공개 검색 항목과 가격 계산에 쓰는 상품 열. 검색(5.16)과 관심 상품 조회(5.24)가 함께 쓴다
_SUMMARY_COLUMNS = sql.SQL(
    "p.id, p.name, p.brand, p.origin, p.group_id, g.name as group_name,"
    " c.code as category_code, p.product_type, p.quantity, p.quantity_unit, p.pack_count,"
    " coalesce(p.base_quantity, c.base_quantity) as base_quantity,"
    " coalesce(p.base_unit, c.base_unit) as base_unit"
)
_EFFECTIVE_ACTIVE = sql.SQL("p.active and g.active and c.active")


def active_products(conn: Conn, product_ids: Sequence[uuid.UUID]) -> list[Row]:
    """실효 활성(상품·상품군·카테고리 모두 활성)인 상품만. 순서는 정하지 않는다."""
    query = sql.SQL("select {columns}{from_} where {active} and p.id = any(%s)").format(
        columns=_SUMMARY_COLUMNS, from_=_FROM, active=_EFFECTIVE_ACTIVE
    )
    return conn.execute(query, (list(product_ids),)).fetchall()


def search_candidates(conn: Conn, filters: dict[str, Any], words: list[Any]) -> list[Row]:
    """검색 조건을 모두 만족하는 실효 활성 상품(상품·상품군·카테고리 활성) 전부.

    filters: category(code)·group(id)·gtin·q(일치 정도용 정리한 검색어, 없으면 None).
    words: `search.Word` 목록. 일치 정도 = 이름 키가 검색어 키와 같음 0 → 앞부분 1 → 그 밖 2.
    """
    params: dict[str, Any] = dict(filters)
    conditions = [_word_condition(i, word, params) for i, word in enumerate(words)]
    word_filter = sql.SQL("").join(sql.SQL(" and {}").format(c) for c in conditions)
    query = sql.SQL(
        "select {columns},"
        " case when %(q)s::text is null then 2"
        "      when app.product_text_key(p.name) = app.product_text_key(%(q)s) then 0"
        "      when strpos(app.product_text_key(p.name), app.product_text_key(%(q)s)) = 1 then 1"
        "      else 2 end as match_rank"
        "{from_}"
        " where {active}"
        " and (%(category)s::text is null or c.code = %(category)s)"
        " and (%(group)s::uuid is null or p.group_id = %(group)s)"
        " and (%(gtin)s::text is null or p.id ="
        "      (select b.product_id from app.product_barcodes b where b.gtin = %(gtin)s))"
        "{words}"
    ).format(columns=_SUMMARY_COLUMNS, from_=_FROM, active=_EFFECTIVE_ACTIVE, words=word_filter)
    return conn.execute(query, params).fetchall()


def regular_records(
    conn: Conn, region: uuid.UUID, product_ids: list[uuid.UUID], since: datetime, until: datetime
) -> list[Row]:
    """일반가 통계 후보(5.4)가 될 수 있는 기록만 읽는다.

    현재(정정·철회 아님) `REGULAR`, 실효 활성 마트·매핑, 관측이 [now - 168시간, now + 5분].
    그 밖의 기록은 엔진도 제외하므로(stale·future_observed 등) 걸러도 결과가 같다.
    기간·금액·규격 판정은 엔진이 한다. 지역 활성은 호출 전에 확인한다.
    """
    return conn.execute(
        "select pr.id, pr.store_id, sp.product_id, pr.price_type, pr.sale_price,"
        " pr.regular_price, pr.quantity, pr.quantity_unit, pr.pack_count, pr.buy_count,"
        " pr.free_count, pr.conditions, pr.observed_at, pr.valid_from, pr.valid_until,"
        " ps.source_type"
        " from app.store_products sp"
        " join app.stores s on s.id = sp.store_id and s.active and s.region_id = %(region)s"
        # 통계 갱신 전에도 가격마다 후보 상품 전체를 다시 읽지 않도록 매핑별로 조회한다.
        " join lateral (select * from app.price_records"
        " where store_product_id = sp.id and price_type = 'REGULAR'"
        " and superseded_at is null and revoked_at is null"
        " and observed_at >= %(since)s and observed_at <= %(until)s offset 0"
        " ) pr on pr.store_id = sp.store_id"
        " join app.price_sources ps on ps.id = pr.source_id"
        " where sp.active and sp.product_id = any(%(ids)s)",
        {"region": region, "ids": product_ids, "since": since, "until": until},
    ).fetchall()
