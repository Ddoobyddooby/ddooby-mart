"""매칭 추천 SQL (T15). 읽기만 한다. 트랜잭션은 서비스가 연다.

쿼리 수는 품목 수와 무관하다(품목은 배열로 한 번에 넘긴다). 비교 키는 DB `app.product_text_key`.
"""

import uuid

from app.db.connection import Conn, Row


def get_collection(conn: Conn, collection_id: uuid.UUID) -> Row | None:
    return conn.execute(
        "select id, status, store_id from app.collections where id = %s", (collection_id,)
    ).fetchone()


def items(conn: Conn, collection_id: uuid.UUID) -> list[Row]:
    return conn.execute(
        "select id, item_no, version, product_name, quantity, quantity_unit, pack_count, barcode,"
        " uncertain_fields"
        " from app.collection_items where collection_id = %s order by item_no",
        (collection_id,),
    ).fetchall()


# (품목 id, 상품 id, 신호). 빈 키('')는 이름 신호에서 뺀다(부분 일치가 모든 상품에 걸린다)
_SIGNALS = """
with i as (
  select t.item_id, t.gtin, nullif(app.product_text_key(t.name), '') as key
  from unnest(%(item_ids)s::uuid[], %(names)s::text[], %(gtins)s::text[]) as t(item_id, name, gtin)
), p as (
  select id, app.product_text_key(name) as key from app.products
)
select i.item_id, b.product_id, 'barcode' as signal
  from i join app.product_barcodes b on b.gtin = i.gtin
union all
select i.item_id, sp.product_id, 'store_label'
  from i join app.store_products sp
    on sp.store_id = %(store_id)s and app.product_text_key(sp.store_label) = i.key
  -- 이미 다른 상품으로 공개한 이름은 먼저 저장한 라벨만으로 미리 선택하지 않는다.
  where not exists (
    select 1 from app.price_records pr
    join app.collection_items ci on ci.id = pr.collection_item_id
    where pr.store_id = sp.store_id and ci.matched_product_id <> sp.product_id
      and app.product_text_key(ci.product_name) = i.key
  )
union all
select i.item_id, p.id, 'name' from i join p on p.key = i.key
union all
select i.item_id, a.product_id, 'alias'
  from i join app.product_aliases a on app.product_text_key(a.alias) = i.key
union all
select i.item_id, p.id, 'partial'
  from i join p on p.key <> i.key and (strpos(p.key, i.key) > 0 or strpos(i.key, p.key) > 0)
"""


def signals(
    conn: Conn,
    store_id: uuid.UUID,
    item_ids: list[uuid.UUID],
    names: list[str | None],
    gtins: list[str | None],
) -> list[Row]:
    return conn.execute(
        _SIGNALS, {"store_id": store_id, "item_ids": item_ids, "names": names, "gtins": gtins}
    ).fetchall()


def products(conn: Conn, store_id: uuid.UUID, product_ids: list[uuid.UUID]) -> list[Row]:
    """실효 활성: 상품 = 상품∧상품군∧카테고리(T07), 마트별 상품 = 매핑∧상품 실효∧마트∧지역."""
    return conn.execute(
        "select p.id, p.name, p.brand, p.quantity, p.quantity_unit, p.pack_count,"
        " (p.active and g.active and c.active) as active, sp.id as store_product_id,"
        " (sp.active and s.active and r.active and p.active and g.active and c.active)"
        "   as store_product_active"
        " from app.products p join app.product_groups g on g.id = p.group_id"
        " join app.categories c on c.id = g.category_id"
        " left join app.store_products sp on sp.product_id = p.id and sp.store_id = %s"
        " left join app.stores s on s.id = sp.store_id"
        " left join app.regions r on r.id = s.region_id"
        " where p.id = any(%s::uuid[])",
        (store_id, product_ids),
    ).fetchall()
