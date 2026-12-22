# ruff: noqa: F811 — 체인 테스트의 픽스처(t04_db)를 가져와 같은 이름의 인자로 쓴다
"""T16까지 적용된 DB의 기존 반려 수집에 T17이 보관 기한을 소급하는지 확인 (contract.md 5.13.5)."""

import uuid
from datetime import UTC, datetime, timedelta

import psycopg

from tests.db.test_migration_chain import (  # noqa: F401 — 픽스처를 쓴다
    CHAIN,
    _rows,  # pyright: ignore[reportPrivateUsage]
    _run,  # pyright: ignore[reportPrivateUsage]
    t04_db,  # pyright: ignore[reportUnusedImport]
)

T17 = next(i for i, path in enumerate(CHAIN) if path.stem.endswith("t17_publish"))
REJECTED_AT = datetime(2026, 12, 22, 3, 0, tzinfo=UTC)


def test_existing_rejected_collections_get_retention(t04_db: str) -> None:
    for path in CHAIN[:T17]:
        _run(t04_db, path)
    logged, unlogged, pending = (uuid.uuid4() for _ in range(3))
    user = uuid.uuid4()
    with psycopg.connect(t04_db) as conn:
        conn.execute("insert into auth.users (id) values (%s)", (user,))
        conn.execute(
            "insert into app.admin_users (user_id, display_name) values (%s, '담당')", (user,)
        )
        conn.execute("insert into app.regions (code, name) values ('r1', '지역')")
        conn.execute("insert into app.stores (region_id, name) select id, '마트' from app.regions")
        # 업로드·추출 과정을 거치지 않고 끝 상태만 넣는다(CHECK는 그대로 지킨다)
        conn.execute("alter table app.collections disable trigger user")
        for cid, status in ((logged, "REJECTED"), (unlogged, "REJECTED"), (pending, "PENDING")):
            conn.execute(
                "insert into app.collections (id, collection_type, store_id, status, image_count,"
                " idempotency_key, created_by, uploaded_at, processing_started_at, processed_at,"
                " extraction_model) select %s, 'FLYER', s.id, %s, 1, %s, a.id, now(), now(), now(),"
                " 'mock' from app.stores s, app.admin_users a",
                (cid, "PENDING_REVIEW" if status == "PENDING" else status, f"upgrade:{cid}"),
            )
        conn.execute("set constraints all immediate")  # 지연 FK 검사가 남으면 ALTER TABLE이 막힌다
        conn.execute("alter table app.collections enable trigger user")
        conn.execute(
            "insert into app.review_logs (collection_id, admin_id, action, before_values,"
            " after_values, created_at) select %s, id, 'COLLECTION_REJECT', '{}', '{}', %s"
            " from app.admin_users",
            (logged, REJECTED_AT),
        )
    before = datetime.now(UTC)
    _run(t04_db, CHAIN[T17])
    got = {
        row[0]: row[1:]
        for row in _rows(
            t04_db,
            "select id, review_completed_at, originals_delete_after from app.collections",
        )
    }
    assert got[logged] == (REJECTED_AT, REJECTED_AT + timedelta(days=30))
    # 이력이 없으면 이관 시각부터 30일(일찍 지우지 않는다)
    at, after = got[unlogged]
    assert at >= before - timedelta(minutes=1) and after == at + timedelta(days=30)
    assert got[pending] == (None, None)
