# ruff: noqa: F811 — T11 픽스처(collector·env)를 가져와 같은 이름의 인자로 쓴다
"""저장소 정리(T14b, docs/api/contract.md 5.9절)를 실제 DB·로컬 Storage로 확인.

정리 실행은 원래 전체를 다룬다. 테스트는 라우터 의존성 `cleanup.scope`(그리고 `run(only=...)`)로
**자기 수집만** 다뤄, 같은 DB·Storage를 쓰는 다른 데이터를 만료·삭제하지 않는다. 시각 경계는
`cleanup.clock`을 바꿔 본다(DB 행 시각은 실제 과거 값으로 넣는다).

합성 객체(경로 직접 업로드)로 고아·취소 잔여물을 만든다. 끝에 T11 픽스처가 수집 행·객체를 지운다.
"""

import threading
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, cast

import psycopg
import pytest
from psycopg.rows import DictRow, dict_row

from app.db.connection import Conn
from app.modules.collection import cleanup
from app.modules.collection import storage as storage_module
from app.modules.collection.storage import (
    CleanupStorage,
    StorageUnavailable,
    StoredObject,
    get_cleanup_storage,
)
from tests.db.test_collection_api import (  # noqa: F401 — 픽스처(collector·env)를 쓴다
    C,
    Env,
    Faulty,
    collection_objects,
    collector,  # pyright: ignore[reportUnusedImport]
    env,  # pyright: ignore[reportUnusedImport]
    err,
    real_storage,
)
from tests.db.test_collection_api import pytestmark as collection_pytestmark
from tests.db.test_redaction_api import noisy, ready, redacted

pytestmark = collection_pytestmark

CLEANUP = f"{C}/cleanup"
JPEG = b"\xff\xd8\xff\xe0synthetic"
TICK = timedelta(microseconds=1)


# ───────────────────────────── 도우미 ─────────────────────────────


def api_conn(env: Env) -> Conn:
    return psycopg.Connection[DictRow].connect(
        env.api_login.url, autocommit=True, row_factory=dict_row
    )


def db_now(env: Env) -> datetime:
    with env.migration_connect() as conn:
        row = conn.execute("select now()").fetchone()
    assert row is not None and isinstance(row[0], datetime)
    return row[0]


def sql(env: Env, query: str, *args: object) -> None:
    """migration 역할로 직접 쓴다(시각·보관 기한 fixture — API에는 그 열의 쓰기 경로가 없다)."""
    with env.migration_connect() as conn:
        conn.execute(query, args)  # pyright: ignore[reportArgumentType]


def run(env: Env, cids: Sequence[str] | None = None, storage: CleanupStorage | None = None):
    """관리자 API로 정리 실행. 범위는 이 테스트의 수집(기본: env가 만든 수집 전부)."""
    app = cast(Any, env.client.app)
    only = [uuid.UUID(c) for c in (env.collections if cids is None else cids)]
    app.dependency_overrides[cleanup.scope] = lambda: only
    if storage is not None:
        app.dependency_overrides[get_cleanup_storage] = lambda: storage
    try:
        return env.client.post(CLEANUP)
    finally:
        del app.dependency_overrides[cleanup.scope]
        app.dependency_overrides.pop(get_cleanup_storage, None)


def ran(env: Env, cids: Sequence[str] | None = None, **kw: Any) -> dict[str, Any]:
    r = run(env, cids, **kw)
    assert r.status_code == 200, r.text
    body = cast(dict[str, Any], r.json())
    assert set(body) == {"expired_collections", "deleted_objects", "failed_objects", "has_more"}
    return body


def at(monkeypatch: pytest.MonkeyPatch, when: datetime) -> None:
    monkeypatch.setattr(cleanup, "clock", lambda: when)


def put_object(path: str) -> None:
    real_storage().upload(path, JPEG, "image/jpeg", upsert=False)


def changed_at(path: str) -> datetime:
    prefix = path.rsplit("/", 1)[0] + "/"
    for page in real_storage().list_objects(prefix):
        for obj in page:
            if obj.path == path:
                assert obj.changed_at is not None
                return obj.changed_at
    raise AssertionError("object not listed")


def content_status(env: Env, cid: str, iid: str, variant: str) -> int:
    r = env.client.get(f"{C}/{cid}/images/{iid}/content", params={"variant": variant})
    return r.status_code


def collection_row(env: Env, cid: str) -> dict[str, Any]:
    with env.migration_connect() as conn:
        row = conn.execute(
            "select status, cancelled_at, cancelled_by, cancel_reason from app.collections"
            " where id = %s",
            (cid,),
        ).fetchone()
    assert row is not None
    return dict(zip(["status", "cancelled_at", "cancelled_by", "cancel_reason"], row, strict=True))


def deleted_at(env: Env, iid: str) -> tuple[object, object, object]:
    with env.migration_connect() as conn:
        row = conn.execute(
            "select original_deleted_at, display_deleted_at, redaction_deleted_at"
            " from app.collection_images where id = %s",
            (iid,),
        ).fetchone()
    assert row is not None
    return row[0], row[1], row[2]


def set_retention(env: Env, cid: str, deadline: datetime) -> None:
    sql(
        env,
        "update app.collections set review_completed_at = %s, originals_delete_after = %s"
        " where id = %s",
        deadline - timedelta(days=30),
        deadline,
        cid,
    )


def uploading(env: Env, count: int = 1) -> tuple[str, list[str]]:
    """올리고 검증까지(확정 전 UPLOADING). (수집 id, 이미지 id)."""
    body = env.created(count, "FLYER")
    cid = body["collection"]["id"]
    ids: list[str] = []
    for slot in body["uploads"]:
        env.upload(slot, noisy())
        assert env.verify(cid, slot["image_id"]).status_code == 200
        ids.append(slot["image_id"])
    return cid, ids


@dataclass
class Spy:
    """정리 Storage 대역: 실제 Storage를 감싸 호출·실패·끼어들기를 넣는다."""

    inner: CleanupStorage = field(default_factory=lambda: cast(CleanupStorage, real_storage()))
    fail_list: bool = False
    fail_remove: bool = False
    after_list: Callable[[], None] | None = None
    before_remove: Callable[[], None] | None = None
    removed: list[str] = field(default_factory=list[str])
    listed: list[str] = field(default_factory=list[str])

    def list_objects(self, prefix: str) -> Iterator[list[StoredObject]]:
        self.listed.append(prefix)
        if self.fail_list:
            raise StorageUnavailable
        yield from self.inner.list_objects(prefix)
        if self.after_list:
            hook, self.after_list = self.after_list, None
            hook()

    def remove(self, paths: Sequence[str]) -> list[str]:
        if self.before_remove:
            hook, self.before_remove = self.before_remove, None
            hook()
        if self.fail_remove:
            raise StorageUnavailable
        done = self.inner.remove(paths)
        self.removed += done
        return done


# ═════════════════════════════ 업로드 만료 ═════════════════════════════


def test_upload_expiry_is_strictly_after_24_hours(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid, [iid] = uploading(env)
    created = db_now(env) - timedelta(hours=30)
    sql(env, "update app.collections set created_at = %s where id = %s", created, cid)
    day = timedelta(hours=24)
    for clock in (created + day - timedelta(seconds=1), created + day):
        at(monkeypatch, clock)
        assert ran(env)["expired_collections"] == 0
        assert collection_row(env, cid)["status"] == "UPLOADING"
    at(monkeypatch, created + day + TICK)
    body = ran(env)
    assert body["expired_collections"] == 1
    row = collection_row(env, cid)
    assert row["status"] == "CANCELLED" and row["cancel_reason"] == "expired"
    assert row["cancelled_by"] is None and row["cancelled_at"] == created + day + TICK
    # 취소와 같은 해제·객체 삭제: 같은 실행에서 세 prefix가 비고, 같은 바이트를 다시 받을 수 있다
    assert env.image_row(iid)["released_at"] is not None
    assert collection_objects(cid) == [] and body["deleted_objects"] == 2
    detail = env.client.get(f"{C}/{cid}").json()
    assert detail["status"] == "CANCELLED"
    # 다시 실행해도 같은 상태(이미 없는 객체는 세지 않는다)
    assert ran(env) == {
        "expired_collections": 0,
        "deleted_objects": 0,
        "failed_objects": 0,
        "has_more": False,
    }


def test_expired_upload_releases_hash_for_reupload(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = noisy()
    body = env.created(1, "FLYER")
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, data)
    assert env.verify(cid, slot["image_id"]).status_code == 200
    at(monkeypatch, db_now(env) + timedelta(hours=25))
    assert ran(env)["expired_collections"] == 1
    other = env.created(1, "FLYER")
    env.upload(other["uploads"][0], data)
    r = env.verify(other["collection"]["id"], other["uploads"][0]["image_id"])
    assert r.status_code == 200, r.text  # duplicate_image가 아니다


def test_finalized_before_expiry_is_kept(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """verify·finalize가 먼저 커밋되면 만료하지 않고 객체도 지우지 않는다."""
    cid, [iid] = ready(env, kind="FLYER")
    at(monkeypatch, db_now(env) + timedelta(days=3))
    body = ran(env)
    assert body["expired_collections"] == 0 and body["deleted_objects"] == 0
    assert collection_row(env, cid)["status"] == "UPLOADED"
    assert content_status(env, cid, iid, "display") == 200


def test_expiry_during_verify_rejects_late_verify(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """verify가 파생본을 올린 직후 만료가 먼저 커밋되면 verify는 409, 파생본도 남지 않는다."""
    body = env.created(1, "FLYER")
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, noisy())
    at(monkeypatch, db_now(env) + timedelta(hours=25))

    def expire_now() -> None:
        with api_conn(env) as conn:
            result = cleanup.run(conn, cast(CleanupStorage, real_storage()), [uuid.UUID(cid)])
        assert result.expired_collections == 1

    with env.storage_override(Faulty(real_storage(), before_upload=expire_now)):
        r = env.verify(cid, slot["image_id"])
    assert err(r) == (409, "CONFLICT", "not_uploading")
    assert collection_row(env, cid)["cancel_reason"] == "expired"
    assert collection_objects(cid) == []


def test_processing_over_ten_minutes_is_expired_too(env: Env) -> None:
    """정리 실행이 T14a `expire_stale`도 부른다(PROCESSING 10분 초과 → FAILED expired)."""
    cid, _ = ready(env, kind="FLYER")
    sql(
        env,
        "update app.collections set status = 'PROCESSING',"
        " processing_started_at = now() - interval '11 minutes' where id = %s",
        cid,
    )
    assert ran(env)["expired_collections"] == 1
    with env.migration_connect() as conn:
        row = conn.execute(
            "select status, failure_reason from app.collections where id = %s", (cid,)
        ).fetchone()
    assert row == ("FAILED", "expired")


# ═════════════════════════════ 고아(미참조) ═════════════════════════════


def test_orphans_older_than_24_hours_go_current_paths_stay(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid, [iid] = ready(env, kind="FLYER")
    redacted(env, cid, iid)
    current = env.image_row(iid)
    keep = [current["original_path"], current["display_path"], current["redaction_path"]]
    orphans = [
        f"originals/{cid}/{iid}/{uuid.uuid4()}",  # 거부·교체된 옛 시도, 옛 서명 URL 업로드
        f"display/{cid}/{iid}/{uuid.uuid4()}.jpg",
        f"redacted/{cid}/{iid}/{uuid.uuid4()}.jpg",  # 커밋 불명·진 PUT의 가린 본
        f"originals/{cid}/{uuid.uuid4()}/{uuid.uuid4()}",  # 모르는 이미지
        f"display/{cid}/not-a-uuid/x.jpg",  # 모르는 모양
    ]
    for path in orphans:
        put_object(path)
    stamps = [changed_at(p) for p in orphans]
    oldest, newest = min(stamps), max(stamps)
    at(monkeypatch, oldest + timedelta(hours=24))  # 가장 오래된 것도 정확히 24시간: 남긴다
    assert ran(env)["deleted_objects"] == 0
    at(monkeypatch, newest + timedelta(hours=24) + TICK)
    body = ran(env)
    assert body["deleted_objects"] == len(orphans) and body["failed_objects"] == 0
    assert sorted(collection_objects(cid)) == sorted(keep)
    for variant in ("original", "display", "redacted"):
        assert content_status(env, cid, iid, variant) == 200
    assert ran(env)["deleted_objects"] == 0  # 다시 실행해도 새로 세지 않는다


def test_young_orphans_and_pending_display_are_kept(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """24시간 안 된 고아는 남기고, 검증 대기 이미지의 현재 원본·현재 시도 파생본(verify가 쓰는
    중)은 나이와 무관하게 남긴다."""
    body = env.created(1, "FLYER")
    cid, iid = body["collection"]["id"], body["uploads"][0]["image_id"]
    row = env.image_row(iid)
    pending_display = f"display/{cid}/{iid}/{row['upload_id']}.jpg"
    put_object(row["original_path"])
    put_object(pending_display)
    orphan = f"originals/{cid}/{iid}/{uuid.uuid4()}"
    put_object(orphan)
    base = max(changed_at(p) for p in (row["original_path"], pending_display, orphan))
    at(monkeypatch, base + timedelta(hours=23))
    assert ran(env)["deleted_objects"] == 0
    later = base + timedelta(hours=24) + TICK
    # 수집은 아직 만료 전(생성 1시간 뒤로 맞춤)이고 객체만 24시간을 넘겼다
    sql(
        env,
        "update app.collections set created_at = %s where id = %s",
        later - timedelta(hours=1),
        cid,
    )
    at(monkeypatch, later)
    result = ran(env)
    assert result["expired_collections"] == 0 and result["deleted_objects"] == 1
    assert sorted(collection_objects(cid)) == sorted([row["original_path"], pending_display])


def test_unknown_age_is_not_deleted() -> None:
    snap = cleanup._Snapshot({}, {})  # pyright: ignore[reportPrivateUsage]
    now = datetime.fromisoformat("2026-12-23T00:00:00+00:00")
    old = StoredObject(f"originals/{uuid.uuid4()}/{uuid.uuid4()}/x", now - timedelta(days=9))
    unknown = StoredObject(f"originals/{uuid.uuid4()}/{uuid.uuid4()}/x", None)
    assert cleanup._deletable(old, snap, now)  # pyright: ignore[reportPrivateUsage]
    assert not cleanup._deletable(unknown, snap, now)  # pyright: ignore[reportPrivateUsage]


def test_replace_committed_after_listing_is_not_deleted(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """목록 직후 그 경로가 현재 시도가 되면(목록 → 커밋 → 삭제 사이) 지우기 직전 재판정이 뺀다."""
    body = env.created(1, "FLYER")
    cid, iid = body["collection"]["id"], body["uploads"][0]["image_id"]
    later = uuid.uuid4()
    path = f"originals/{cid}/{iid}/{later}"
    put_object(path)
    later_clock = changed_at(path) + timedelta(hours=25)
    at(monkeypatch, later_clock)
    # 수집은 만료 전(생성 1시간 뒤), 객체만 24시간을 넘겼다
    sql(
        env,
        "update app.collections set created_at = %s where id = %s",
        later_clock - timedelta(hours=1),
        cid,
    )

    def replace_to_listed_path() -> None:
        sql(
            env,
            "update app.collection_images set upload_id = %s, original_path = %s where id = %s",
            later,
            path,
            iid,
        )

    spy = Spy(after_list=replace_to_listed_path)
    result = ran(env, storage=spy)
    assert result["deleted_objects"] == 0 and path not in spy.removed
    assert path in collection_objects(cid)


# ═════════════════════════════ 취소된 수집 ═════════════════════════════


def test_cancelled_collection_loses_all_three_prefixes_regardless_of_age(env: Env) -> None:
    cid, [iid] = uploading(env)
    other_cid, [other_iid] = ready(env, kind="FLYER")
    with env.storage_override(Faulty(real_storage(), fail={"delete", "list"})):
        r = env.client.post(f"{C}/{cid}/cancel")
    assert r.status_code == 200 and r.json()["objects_deleted"] is False
    released = env.image_row(iid)["released_at"]
    late = [  # 옛 서명 URL로 취소 뒤 올린 원본, 남은 가린 본 등(막 생긴 객체)
        f"originals/{cid}/{iid}/{uuid.uuid4()}",
        f"redacted/{cid}/{iid}/{uuid.uuid4()}.jpg",
    ]
    for path in late:
        put_object(path)
    before_other = collection_objects(other_cid)
    body = ran(env)
    assert body["deleted_objects"] == 2 + len(late)
    assert collection_objects(cid) == []
    assert collection_objects(other_cid) == before_other  # 다른 수집은 그대로
    assert env.image_row(iid)["released_at"] == released  # 해제는 한 번만
    assert content_status(env, other_cid, other_iid, "display") == 200


# ═════════════════════════════ 보관 기한 ═════════════════════════════


def test_retention_deadline_boundary_and_variants(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    receipt, [r_iid] = ready(env, kind="RECEIPT")
    redacted(env, receipt, r_iid)
    bare, [b_iid] = ready(env, kind="RECEIPT")  # 가린 본 없음 → 30일 뒤 아무것도 남지 않음
    flyer, [f_iid] = ready(env, kind="FLYER")
    redacted(env, flyer, f_iid)
    undecided, [u_iid] = ready(env, kind="FLYER")  # 기한 없음(검수 전): 보호
    deadline = db_now(env) - timedelta(hours=1)
    for cid in (receipt, bare, flyer):
        set_retention(env, cid, deadline)
    at(monkeypatch, deadline - TICK)
    assert ran(env)["deleted_objects"] == 0
    at(monkeypatch, deadline)  # 기한 도달(정각 포함)
    body = ran(env)
    assert body["deleted_objects"] == 2 + 2 + 3 and body["failed_objects"] == 0
    # 영수증: 현재 가린 본만 남는다
    kept = env.image_row(r_iid)["redaction_path"]
    assert collection_objects(receipt) == [kept]
    assert content_status(env, receipt, r_iid, "redacted") == 200
    assert deleted_at(env, r_iid)[2] is None
    assert collection_objects(bare) == [] and collection_objects(flyer) == []
    for cid, iid, variants in (
        (receipt, r_iid, ("original", "display")),
        (bare, b_iid, ("original", "display")),
        (flyer, f_iid, ("original", "display", "redacted")),
    ):
        for variant in variants:
            assert content_status(env, cid, iid, variant) == 410, (cid, variant)
    r = env.client.get(f"{C}/{flyer}/images/{f_iid}/content", params={"variant": "display"})
    assert err(r) == (410, "GONE", "retention_deleted")
    assert content_status(env, undecided, u_iid, "display") == 200
    # 행·sha256·미해제 유지 → 같은 바이트는 여전히 중복
    row = env.image_row(f_iid)
    assert row["sha256"] and row["released_at"] is None and row["display_path"]
    data = env.client.get(f"{C}/{undecided}/images/{u_iid}/content").content
    assert data  # 보호된 수집은 그대로 읽힌다
    assert ran(env)["deleted_objects"] == 0


def test_retention_storage_failure_records_nothing(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """삭제를 확인하지 못하면 기록하지 않는다 → 410이 아니라 그대로 보인다.
    다음 실행이 마저 한다."""
    cid, [iid] = ready(env, kind="FLYER")
    set_retention(env, cid, db_now(env) - timedelta(hours=1))
    body = ran(env, storage=Spy(fail_remove=True))
    assert body["failed_objects"] == 2 and body["deleted_objects"] == 0
    assert deleted_at(env, iid) == (None, None, None)
    assert content_status(env, cid, iid, "display") == 200  # Storage 장애를 삭제로 보지 않는다
    assert ran(env)["deleted_objects"] == 2
    assert content_status(env, cid, iid, "display") == 410


def test_retention_record_failure_after_delete_recovers_without_double_count(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """객체 삭제 뒤 기록 실패: 그사이 content는 404(예기치 않은 누락), 다음 실행이 기록만 하고
    이미 없던 객체는 세지 않는다."""
    cid, [iid] = ready(env, kind="FLYER")
    set_retention(env, cid, db_now(env) - timedelta(hours=1))

    def fail_after_delete(*_: object, **__: object) -> None:
        raise psycopg.OperationalError("lost after delete")

    spy = Spy()
    with monkeypatch.context() as m:
        original_remove = spy.remove

        def remove_then_break(paths: Sequence[str]) -> list[str]:
            done = original_remove(paths)
            m.setattr(psycopg.Connection, "execute", fail_after_delete)
            return done

        m.setattr(spy, "remove", remove_then_break)
        r = run(env, storage=spy)
    assert r.status_code == 503
    assert len(spy.removed) == 2 and deleted_at(env, iid) == (None, None, None)
    assert content_status(env, cid, iid, "display") == 404
    body = ran(env)
    assert body["deleted_objects"] == 0 and body["failed_objects"] == 0
    assert all(v is not None for v in deleted_at(env, iid)[:2])
    assert content_status(env, cid, iid, "original") == 410


def test_missing_object_before_deadline_is_404_not_410(env: Env) -> None:
    cid, [iid] = ready(env, kind="FLYER")
    real_storage().delete([env.image_row(iid)["display_path"]])
    assert content_status(env, cid, iid, "display") == 404


# ═════════════════════════════ 동시 실행·한도·장애 ═════════════════════════════


def test_concurrent_runs_converge_without_double_count(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid, [iid] = ready(env, kind="FLYER")
    orphans = [f"originals/{cid}/{iid}/{uuid.uuid4()}" for _ in range(4)]
    for path in orphans:
        put_object(path)
    at(monkeypatch, max(changed_at(p) for p in orphans) + timedelta(hours=25))
    gate = threading.Barrier(2, timeout=10)
    results: list[cleanup.Result] = []

    def worker() -> None:
        def both_listed() -> None:
            gate.wait()  # 둘 다 목록을 본 뒤 함께 지운다

        spy = Spy(before_remove=both_listed)
        with api_conn(env) as conn:
            results.append(cleanup.run(conn, spy, [uuid.UUID(cid)]))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert len(results) == 2
    assert sum(r.deleted_objects for r in results) == len(orphans)
    assert all(r.failed_objects == 0 for r in results)
    assert len(collection_objects(cid)) == 2


def test_object_limit_then_resume(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    cid, [iid] = ready(env, kind="FLYER")
    orphans = [f"display/{cid}/{iid}/{uuid.uuid4()}.jpg" for _ in range(5)]
    for path in orphans:
        put_object(path)
    at(monkeypatch, max(changed_at(p) for p in orphans) + timedelta(hours=25))
    monkeypatch.setattr(cleanup, "OBJECT_LIMIT", 3)
    first = ran(env)
    assert first["deleted_objects"] == 3 and first["has_more"] is True
    second = ran(env)
    assert second["deleted_objects"] == 2 and second["has_more"] is False
    assert len(collection_objects(cid)) == 2


def test_retention_counts_toward_limit(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    cids = [ready(env, kind="FLYER")[0] for _ in range(2)]
    for cid in cids:
        set_retention(env, cid, db_now(env) - timedelta(hours=1))
    monkeypatch.setattr(cleanup, "OBJECT_LIMIT", 3)
    first = ran(env)
    assert first["deleted_objects"] == 2 and first["has_more"] is True  # 이미지 단위(2개씩)
    second = ran(env)
    assert second["deleted_objects"] == 2 and second["has_more"] is False


@pytest.mark.parametrize("count", [1, 2, 3])
def test_listing_pages_around_page_size(
    env: Env, monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    """페이지 크기 2로 1·2·3개(페이지-1·정확히·+1). 다른 수집의 비슷한 접두사는 섞이지 않는다."""
    monkeypatch.setattr(storage_module, "LIST_PAGE", 2)
    cid, [iid] = ready(env, kind="FLYER")
    sql(env, "update app.collections set created_at = now() where id = %s", cid)
    orphans = [f"redacted/{cid}/{iid}/{uuid.uuid4()}.jpg" for _ in range(count)]
    for path in orphans:
        put_object(path)
    similar = f"redacted/{cid}0/{iid}/{uuid.uuid4()}.jpg"  # 문자열로는 접두사가 겹친다
    listed = [o.path for page in real_storage().list_objects(f"redacted/{cid}/") for o in page]
    assert sorted(listed) == sorted(orphans)
    at(monkeypatch, max(changed_at(p) for p in orphans) + timedelta(hours=25))
    put_object(similar)
    try:
        assert ran(env)["deleted_objects"] == count
        assert similar in [
            o.path for page in real_storage().list_objects("redacted/") for o in page
        ]
    finally:
        real_storage().delete([similar])


def test_list_failure_is_partial_not_guessing(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    cid, [iid] = ready(env, kind="FLYER")
    orphan = f"originals/{cid}/{iid}/{uuid.uuid4()}"
    put_object(orphan)
    at(monkeypatch, changed_at(orphan) + timedelta(hours=25))
    body = ran(env, storage=Spy(fail_list=True))
    assert body == {
        "expired_collections": 0,
        "deleted_objects": 0,
        "failed_objects": 0,
        "has_more": True,
    }
    assert orphan in collection_objects(cid)


def test_remove_failure_counts_failed(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    cid, [iid] = ready(env, kind="FLYER")
    orphan = f"originals/{cid}/{iid}/{uuid.uuid4()}"
    put_object(orphan)
    at(monkeypatch, changed_at(orphan) + timedelta(hours=25))
    body = ran(env, storage=Spy(fail_remove=True))
    assert body["failed_objects"] == 1 and body["deleted_objects"] == 0
    assert ran(env)["deleted_objects"] == 1


def test_global_listing_uses_bucket_prefixes(env: Env) -> None:
    """운영(범위 없음)은 세 최상위 접두사를 `/`까지 붙여 본다(문자열 접두사라 `originals`만이면
    `originals-x/`도 섞인다). 대역 목록이라 실제 객체를 지우지 않는다."""

    @dataclass
    class Listing:
        prefixes: list[str] = field(default_factory=list[str])

        def list_objects(self, prefix: str) -> Iterator[list[StoredObject]]:
            self.prefixes.append(prefix)
            yield []

        def remove(self, paths: Sequence[str]) -> list[str]:
            raise AssertionError("nothing to remove")

    listing = Listing()
    result = cleanup.Result()
    with api_conn(env) as conn:
        cleanup._sweep(  # pyright: ignore[reportPrivateUsage]
            conn, listing, db_now(env), 10, result
        )
    assert listing.prefixes == ["originals/", "display/", "redacted/"]
    assert result.deleted_objects == 0 and not result.has_more


def test_transient_db_conflict_is_409_retry(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """만료 UPDATE가 직렬화 실패하면 409 retry(정리 단계의 DB 경계)."""
    ready(env, kind="FLYER")
    real_execute: Any = psycopg.Connection.execute

    def execute(self: Any, query: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(query, str) and query.startswith(
            "update app.collections set status = 'CANCELLED'"
        ):
            raise psycopg.errors.SerializationFailure("forced")
        return real_execute(self, query, *args, **kwargs)

    monkeypatch.setattr(psycopg.Connection, "execute", execute)
    assert err(run(env)) == (409, "CONFLICT", "retry")


def test_missing_storage_config_is_503(env: Env) -> None:
    from tests.db.test_collection_api import client_for, settings_for

    with client_for(settings_for(env.api_login, supabase_url=None), env.user_id) as client:
        r = client.post(CLEANUP)
    assert err(r)[:2] == (503, "STORAGE_UNAVAILABLE")


def test_logs_and_response_have_no_paths(
    env: Env, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    cid, [iid] = uploading(env)
    at(monkeypatch, db_now(env) + timedelta(hours=25))
    with caplog.at_level("INFO"):
        r = run(env)
    assert r.status_code == 200
    text = r.text + "\n".join(rec.getMessage() for rec in caplog.records)
    assert cid not in text and iid not in text and "originals/" not in text


# ═════════════════════════════ DB 규칙 ═════════════════════════════


def test_db_cancel_reason_only_by_transition(env: Env) -> None:
    cid, _ = ready(env, kind="FLYER")
    with (
        env.migration_connect() as conn,
        pytest.raises(psycopg.errors.IntegrityConstraintViolation),
    ):
        conn.execute("update app.collections set cancel_reason = 'expired' where id = %s", (cid,))
    with env.migration_connect() as conn, pytest.raises(psycopg.errors.CheckViolation):
        # 취소자와 만료 사유가 둘 다 있으면 안 된다
        conn.execute(
            "update app.collections set status = 'CANCELLED', cancelled_at = now(),"
            " cancelled_by = created_by, cancel_reason = 'expired' where id = %s",
            (uuid.UUID(uploading(env)[0]),),
        )


def test_db_deletion_records_rules(env: Env) -> None:
    receipt, [r_iid] = ready(env, kind="RECEIPT")
    redacted(env, receipt, r_iid)
    flyer, [f_iid] = ready(env, kind="FLYER")
    with api_conn(env) as conn, pytest.raises(psycopg.errors.IntegrityConstraintViolation):
        conn.execute(  # 기한 없음
            "update app.collection_images set display_deleted_at = now() where id = %s", (f_iid,)
        )
    set_retention(env, flyer, db_now(env) + timedelta(days=1))
    with api_conn(env) as conn, pytest.raises(psycopg.errors.IntegrityConstraintViolation):
        conn.execute(  # 기한 전
            "update app.collection_images set display_deleted_at = now() where id = %s", (f_iid,)
        )
    set_retention(env, receipt, db_now(env) - timedelta(hours=1))
    with api_conn(env) as conn, pytest.raises(psycopg.errors.IntegrityConstraintViolation):
        conn.execute(  # 영수증 가린 본은 남긴다
            "update app.collection_images set redaction_deleted_at = now() where id = %s",
            (r_iid,),
        )
    with api_conn(env) as conn:
        conn.execute(
            "update app.collection_images set original_deleted_at = now() where id = %s", (r_iid,)
        )
    with api_conn(env) as conn, pytest.raises(psycopg.errors.IntegrityConstraintViolation):
        conn.execute(  # 한 번만(되돌리기·바꾸기 금지)
            "update app.collection_images set original_deleted_at = null where id = %s", (r_iid,)
        )


# ═════════════════════════════ 리뷰 수정 회귀 (T14b 듀얼) ═════════════════════════════


@pytest.mark.parametrize("change", ["future", "null"])
def test_retention_rechecks_deadline_under_lock(
    env: Env, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """대상 선정(잠금 없음) 뒤 잠그기 전에 기한이 늦춰지거나 지워지면 지우지 않는다
    (claude 리뷰 S3-2 — 잠금 안 `_DUE` 재판정)."""
    cid, [iid] = ready(env, kind="FLYER")
    set_retention(env, cid, db_now(env) - timedelta(hours=1))
    original = cleanup._retain_chunk  # pyright: ignore[reportPrivateUsage]

    def move_deadline_first(*args: Any, **kwargs: Any) -> None:
        if change == "future":
            set_retention(env, cid, db_now(env) + timedelta(days=1))
        else:
            sql(
                env,
                "update app.collections set review_completed_at = null,"
                " originals_delete_after = null where id = %s",
                cid,
            )
        original(*args, **kwargs)

    monkeypatch.setattr(cleanup, "_retain_chunk", move_deadline_first)
    body = ran(env)
    assert body["deleted_objects"] == 0 and body["failed_objects"] == 0
    assert deleted_at(env, iid) == (None, None, None)
    for variant in ("original", "display"):
        assert content_status(env, cid, iid, variant) == 200


def test_abnormal_delete_response_records_nothing_then_converges(env: Env) -> None:
    """삭제 응답에 오류 항목이 섞이면 그 배치를 실패로 보고 기록하지 않는다 → 410 아님.
    정상 Storage로 다시 실행하면 수렴한다(codex 리뷰 S2-2)."""
    import httpx2

    from tests.db.test_collection_api import SECRET_KEY, SUPABASE_URL

    cid, [iid] = ready(env, kind="FLYER")
    set_retention(env, cid, db_now(env) - timedelta(hours=1))
    assert SUPABASE_URL and SECRET_KEY
    broken = storage_module.SupabaseStorage(SUPABASE_URL, SECRET_KEY)
    original_path = env.image_row(iid)["original_path"]

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "DELETE":
            return httpx2.Response(200, json=[{"name": original_path}, {"error": "failure"}])
        return httpx2.Response(200, json={"hasNext": False, "folders": [], "objects": []})

    broken._client = lambda: httpx2.Client(  # pyright: ignore[reportPrivateUsage]
        transport=httpx2.MockTransport(handler)
    )
    body = ran(env, storage=broken)
    assert body["deleted_objects"] == 0 and body["failed_objects"] == 2
    assert deleted_at(env, iid) == (None, None, None)
    assert content_status(env, cid, iid, "display") == 200
    again = ran(env)
    assert again["deleted_objects"] == 2 and again["failed_objects"] == 0
    assert content_status(env, cid, iid, "display") == 410


def test_real_listing_ends_normally_and_empty_is_compatible(env: Env) -> None:
    """실제 로컬 list-v2: 빈 접두사는 빈 페이지 하나로 정상 종료, 여러 페이지도 실패 없이 끝난다
    (codex 리뷰 S3-1 수정이 정상 응답을 실패로 보지 않는지)."""
    storage = real_storage()
    assert list(storage.list_objects(f"originals/{uuid.uuid4()}/")) == [[]]
    cid, [iid] = ready(env, kind="FLYER")
    extra = [f"originals/{cid}/{iid}/{uuid.uuid4()}" for _ in range(3)]
    for path in extra:
        put_object(path)
    for size in (1, 2, 4, 5):  # 원본 1 + 추가 3 = 4개: 페이지-1·정확히·+1·넘침
        with pytest.MonkeyPatch.context() as m:
            m.setattr(storage_module, "LIST_PAGE", size)
            pages = list(storage.list_objects(f"originals/{cid}/"))
        names = [o.path for page in pages for o in page]
        assert sorted(names) == sorted([env.image_row(iid)["original_path"], *extra]), size
        assert all(o.changed_at is not None for page in pages for o in page)
