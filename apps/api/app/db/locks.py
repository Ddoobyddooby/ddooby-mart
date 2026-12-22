"""가격 입력의 부모 행 잠금 (T08 공통 계약 D, docs/db/schema.md "가격 규칙 (T08)").

비활성화 UPDATE와 가격 입력이 겹쳐도 "비활성 부모 아래 새 가격"이 생기지 않게,
판정 전에 부모 행을 FOR SHARE로 잠근다(T06·T07과 같은 방식). 교착을 막으려고 잠금 순서를 고정한다:
지역 → 마트 → 카테고리 → 상품군 → 상품 → 마트별 상품 → 행사.

- 출처(price_sources)는 잠그지 않는다. 실행 역할에 UPDATE 권한이 없어 FOR SHARE를 할 수 없고
  (PostgreSQL은 행 잠금에 UPDATE 권한을 요구한다), store_id·source_type은 불변(T04 트리거)이며
  삭제는 FK RESTRICT라 판정이 바뀌지 않는다
- 잠그기 전에 id를 읽는 것은 불변 관계뿐이다
  (마트의 지역, 마트별 상품의 마트·상품, 상품군의 카테고리).
  상품의 상품군은 바뀔 수 있어(같은 카테고리 안 이동, T07) 상품을 잠근 뒤 다시 확인한다
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal

from psycopg import sql

from app.db.connection import Conn, Row

_GROUP_RETRIES = 3


def _share(
    conn: Conn, table: str, row_id: uuid.UUID, columns: tuple[str, ...] = ("active",)
) -> dict[str, object] | None:
    query = sql.SQL("select {cols} from app.{table} where id = %s for share").format(
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in columns), table=sql.Identifier(table)
    )
    row = conn.execute(query, (row_id,)).fetchone()
    return dict(row) if row is not None else None


def lock_store(conn: Conn, store_id: uuid.UUID) -> bool | None:
    """지역 → 마트를 잠그고 실효 활성인지 본다. 없으면 None."""
    found = conn.execute("select region_id from app.stores where id = %s", (store_id,)).fetchone()
    if found is None:
        return None
    region = _share(conn, "regions", found["region_id"])
    store = _share(conn, "stores", store_id)
    if region is None or store is None:
        return None
    return region["active"] is True and store["active"] is True


@dataclass(frozen=True)
class StoreProductLock:
    store_product_id: uuid.UUID
    store_id: uuid.UUID
    product_id: uuid.UUID
    effective_active: bool
    product_type: str
    quantity: Decimal | None
    quantity_unit: str | None
    pack_count: int
    base_unit: str  # 실효 기준 단위(상품 재정의, 없으면 카테고리)


def lock_store_product(conn: Conn, store_product_id: uuid.UUID) -> StoreProductLock | None:
    """마트별 상품의 부모를 고정 순서로 잠그고 실효 활성·상품 규격을 돌려준다. 없으면 None."""
    ids = conn.execute(
        "select sp.store_id, s.region_id, sp.product_id, p.group_id, g.category_id"
        " from app.store_products sp join app.stores s on s.id = sp.store_id"
        " join app.products p on p.id = sp.product_id"
        " join app.product_groups g on g.id = p.group_id"
        " where sp.id = %s",
        (store_product_id,),
    ).fetchone()
    if ids is None:
        return None
    region = _share(conn, "regions", ids["region_id"])
    store = _share(conn, "stores", ids["store_id"])
    category = _share(conn, "categories", ids["category_id"], ("active", "base_unit"))
    group_id = ids["group_id"]
    group: dict[str, object] | None = None
    product: dict[str, object] | None = None
    for _ in range(_GROUP_RETRIES):
        group = _share(conn, "product_groups", group_id)
        product = _share(
            conn,
            "products",
            ids["product_id"],
            (
                "active",
                "group_id",
                "product_type",
                "quantity",
                "quantity_unit",
                "pack_count",
                "base_unit",
            ),
        )
        if product is None or product["group_id"] == group_id:
            break
        # 잠그기 전에 다른 상품군으로 옮겨졌다. 상품을 잠갔으므로 이제 더 바뀌지 않는다
        moved = product["group_id"]
        assert isinstance(moved, uuid.UUID)
        group_id = moved
    sp = _share(conn, "store_products", store_product_id)
    if None in (region, store, category, group, product, sp):
        return None
    assert region and store and category and group and product and sp
    quantity = product["quantity"]
    unit = product["quantity_unit"]
    pack = product["pack_count"]
    base = product["base_unit"] or category["base_unit"]
    assert isinstance(pack, int) and isinstance(base, str)
    return StoreProductLock(
        store_product_id=store_product_id,
        store_id=ids["store_id"],
        product_id=ids["product_id"],
        effective_active=all(
            r["active"] is True for r in (region, store, category, group, product, sp)
        ),
        product_type=str(product["product_type"]),
        quantity=quantity if isinstance(quantity, Decimal) else None,
        quantity_unit=unit if isinstance(unit, str) else None,
        pack_count=pack,
        base_unit=base,
    )


def _share_all(conn: Conn, table: str, ids: set[uuid.UUID], columns: str) -> dict[uuid.UUID, Row]:
    query = sql.SQL(
        "select {cols} from app.{table} where id = any(%s) order by id for share"
    ).format(
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in columns.split()),
        table=sql.Identifier(table),
    )
    return {row["id"]: row for row in conn.execute(query, (list(ids),)).fetchall()}


def lock_products(conn: Conn, product_ids: set[uuid.UUID]) -> dict[uuid.UUID, Row]:
    """여러 상품을 카테고리 → 상품군 → 상품, 같은 표 안에서는 id 순으로 잠근다(T16 승인).

    잠근 뒤 읽은 값이라 커밋할 때까지 바뀌지 않는다. `active`는 실효 활성, 없는 상품은 빠진다.
    """
    parents = conn.execute(
        "select p.group_id, g.category_id from app.products p"
        " join app.product_groups g on g.id = p.group_id where p.id = any(%s)",
        (list(product_ids),),
    ).fetchall()
    categories = _share_all(conn, "categories", {r["category_id"] for r in parents}, "id active")
    group_columns = "id active category_id"
    groups = _share_all(conn, "product_groups", {r["group_id"] for r in parents}, group_columns)
    products = _share_all(conn, "products", product_ids, "id active group_id quantity")
    # 잠그기 전에 다른 상품군으로 옮겨진 상품(같은 카테고리 안에서만 옮긴다, T07)
    moved = {p["group_id"] for p in products.values()} - groups.keys()
    if moved:
        groups |= _share_all(conn, "product_groups", moved, group_columns)

    def active(product: Row) -> bool:
        group = groups[product["group_id"]]
        category = categories.get(group["category_id"])
        return bool(product["active"] and group["active"] and category and category["active"])

    return {pid: {**product, "active": active(product)} for pid, product in products.items()}


_PROMOTION_COLUMNS = (
    "select id, store_id, source_id, title, description, valid_from, valid_until, active,"
    " replaces_id from app.promotions where id = %s"
)


def lock_promotion(
    conn: Conn, promotion_id: uuid.UUID, *, for_update: bool = False
) -> dict[str, object] | None:
    """행사를 잠근다(가격 입력은 FOR SHARE, 기간 확정은 FOR UPDATE)."""
    query = _PROMOTION_COLUMNS + (" for update" if for_update else " for share")
    row = conn.execute(query, (promotion_id,)).fetchone()
    return dict(row) if row is not None else None
