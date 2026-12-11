import uuid
from typing import Literal

from psycopg import sql

from app.db.connection import Conn, Row

ADMIN_SELECT = sql.SQL(
    "select sp.id, sp.store_id, s.name as store_name, r.code as region_code,"
    " (s.active and r.active) as store_effective_active,"
    " sp.product_id, p.name as product_name, sp.store_label, sp.active,"
    " (sp.active and s.active and r.active and p.active and g.active and c.active)"
    "   as effective_active,"
    " sp.created_at, sp.updated_at"
    " from app.store_products sp"
    " join app.stores s on s.id = sp.store_id join app.regions r on r.id = s.region_id"
    " join app.products p on p.id = sp.product_id"
    " join app.product_groups g on g.id = p.group_id join app.categories c on c.id = g.category_id"
)

Order = Literal["product", "store"]


def list_admin(
    conn: Conn,
    store_id: uuid.UUID | None,
    product_id: uuid.UUID | None,
    active: bool | None,
    order: Order,
    after: tuple[str, uuid.UUID] | None,
    limit: int,
) -> list[Row]:
    # store_id로 거르면 상품 이름순, product_id만이면 마트 이름순(같은 이름은 id순)
    sort_name = sql.SQL("p.name") if order == "product" else sql.SQL("s.name")
    query = sql.SQL(
        "{select} where (%(store_id)s::uuid is null or sp.store_id = %(store_id)s)"
        " and (%(product_id)s::uuid is null or sp.product_id = %(product_id)s)"
        " and (%(active)s::boolean is null or sp.active = %(active)s)"
        " and (%(after_name)s::text is null"
        "      or ({sort_name}, sp.id) > (%(after_name)s, %(after_id)s))"
        " order by {sort_name}, sp.id limit %(limit)s"
    ).format(select=ADMIN_SELECT, sort_name=sort_name)
    return conn.execute(
        query,
        {
            "store_id": store_id,
            "product_id": product_id,
            "active": active,
            "after_name": after[0] if after else None,
            "after_id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def get_admin(conn: Conn, store_product_id: uuid.UUID) -> Row | None:
    return conn.execute(
        sql.SQL("{select} where sp.id = %s").format(select=ADMIN_SELECT), (store_product_id,)
    ).fetchone()


def lock_store(conn: Conn, store_id: uuid.UUID) -> bool:
    """마트·지역을 FOR SHARE로 잠그고 실효 활성인지 본다."""
    row = conn.execute(
        "select s.active and r.active as active"
        " from app.stores s join app.regions r on r.id = s.region_id where s.id = %s for share",
        (store_id,),
    ).fetchone()
    return row is not None and row["active"] is True


def lock_product(conn: Conn, product_id: uuid.UUID) -> bool:
    """상품·상품군·카테고리를 FOR SHARE로 잠그고 실효 활성인지 본다."""
    row = conn.execute(
        "select p.active and g.active and c.active as active"
        " from app.products p join app.product_groups g on g.id = p.group_id"
        " join app.categories c on c.id = g.category_id where p.id = %s for share",
        (product_id,),
    ).fetchone()
    return row is not None and row["active"] is True


def insert(
    conn: Conn, store_id: uuid.UUID, product_id: uuid.UUID, store_label: str | None
) -> uuid.UUID:
    row = conn.execute(
        "insert into app.store_products (store_id, product_id, store_label)"
        " values (%s, %s, %s) returning id",
        (store_id, product_id, store_label),
    ).fetchone()
    assert row is not None
    new_id = row["id"]
    assert isinstance(new_id, uuid.UUID)
    return new_id


def update(conn: Conn, store_product_id: uuid.UUID, changes: dict[str, object]) -> bool:
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder(k)) for k in changes
    )
    cur = conn.execute(
        sql.SQL("update app.store_products set {sets} where id = %(id)s").format(sets=assignments),
        {**changes, "id": store_product_id},
    )
    return cur.rowcount == 1
