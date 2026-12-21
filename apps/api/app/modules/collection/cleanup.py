"""저장소 정리 실행 (T14b, docs/api/contract.md 5.9절).

관리자가 수동으로 부른다(자동 실행 없음). 여러 번 불러도 같은 최종 상태로 수렴한다.
한 번에 객체 `OBJECT_LIMIT`개까지만 다루고 남으면 `has_more`(다시 부르면 이어서 한다).

순서(한 실행):
1. 만료: `PROCESSING` 10분 초과(T14a `expire_stale`), `UPLOADING` 24시간 **초과** →
   `CANCELLED`(취소자 없음·사유 `expired`, 해시 해제는 기존 취소 트리거). 조건부 UPDATE라
   verify·finalize·취소와 행 잠금으로 줄을 서고, 잠금 뒤 상태를 다시 본다
2. 보관 기한(DB 기준): `originals_delete_after`가 지난 수집의 원본·보기용(영수증이 아니면
   가린 본도)을 수집 `FOR SHARE`·이미지 `FOR UPDATE` 잠금 안에서 다시 확인 → 삭제 →
   삭제 확인된 변형만 기록(`*_deleted_at`) → 커밋. 삭제 뒤 기록이 실패하면 다음 실행이
   다시 지우고(이미 없음 = 0개) 기록한다
3. 목록 청소(Storage 기준): `originals/`·`display/`·`redacted/`를 끝까지(또는 한도까지)
   목록으로 본 뒤 **목록과 삭제를 나눈다**. 지울 것 = 취소된 수집의 모든 객체(나이 무관) +
   현재 경로가 아닌 객체 중 바뀐 지 24시간 **초과**(나이를 모르면 보류). 지우기 직전 DB를
   다시 읽어 그사이 보호 대상이 된 것을 뺀다

보호(지우지 않음): 이미지의 현재 원본, 검증된 이미지의 현재 보기용, 검증 대기 이미지의
현재 시도 보기용(verify가 막 쓰는 경로), 현재 가린 본 — 단 보관 기한 삭제가 기록된 변형은
보호하지 않는다. 보관 기한이 지났지만 아직 기록되지 않은 변형은 2단계만 지운다(삭제와 기록을
함께 하려고).

로그에는 개수만 남긴다(경로·id 없음).
"""

import logging
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.db.connection import Conn, Row
from app.db.integrity import transient_errors
from app.modules.collection import repository
from app.modules.collection.storage import CleanupStorage, StorageUnavailable, StoredObject
from app.modules.extraction import service as extraction_service

logger = logging.getLogger(__name__)

OBJECT_LIMIT = 500  # 실행당 다루는 객체 수(삭제 시도 기준)
UPLOAD_EXPIRY = timedelta(hours=24)  # UPLOADING 만료(초과만)
ORPHAN_AGE = timedelta(hours=24)  # 미참조 객체 보존(서명 수명 2시간 + 여유, 초과만)
PREFIXES = ("originals/", "display/", "redacted/")
DELETE_BATCH = 100
RETENTION_CHUNK = 30  # 보관 기한 삭제를 한 트랜잭션에서 다루는 이미지 수(최대 객체 90개)
KINDS = {"originals": "original", "display": "display", "redacted": "redaction"}


def clock() -> datetime | None:
    """기준 시각. None = DB now()(운영). 테스트만 바꾼다(24시간·보관 기한 경계)."""
    return None


@dataclass
class Result:
    expired_collections: int = 0
    deleted_objects: int = 0
    failed_objects: int = 0
    has_more: bool = False


def scope() -> list[uuid.UUID] | None:
    """정리 범위. 운영은 항상 None(전체). 테스트만 자기 수집 id로 바꾼다 — 공유 로컬 DB·Storage의
    다른 데이터를 만료·삭제하지 않게(라우터 의존성으로 주입)."""
    return None


def run(conn: Conn, storage: CleanupStorage, only: Sequence[uuid.UUID] | None = None) -> Result:
    """`only`가 None이면 전체(운영). 값이 있으면 그 수집들만(테스트 격리용)."""
    result = Result()
    if only is None:
        result.expired_collections = extraction_service.expire_stale(conn, None)
    else:
        result.expired_collections = sum(extraction_service.expire_stale(conn, cid) for cid in only)
    ids = None if only is None else list(only)
    now = _now(conn)
    result.expired_collections += _expire_uploads(conn, now, ids)
    used = _retention(conn, storage, now, OBJECT_LIMIT, result, ids)
    prefixes = list(PREFIXES) if ids is None else [f"{p}{cid}/" for p in PREFIXES for cid in ids]
    _sweep(conn, storage, now, OBJECT_LIMIT - used, result, prefixes)
    logger.info(
        "collection_cleanup expired=%d deleted=%d failed=%d has_more=%s",
        result.expired_collections,
        result.deleted_objects,
        result.failed_objects,
        result.has_more,
    )
    return result


def _now(conn: Conn) -> datetime:
    fixed = clock()
    if fixed is not None:
        return fixed
    row = conn.execute("select now() as now").fetchone()
    assert row is not None and isinstance(row["now"], datetime)
    return row["now"]


# ───────────────────────────── 1. 업로드 만료 ─────────────────────────────


_IN_SCOPE = "(%(ids)s::uuid[] is null or {column} = any(%(ids)s::uuid[]))"


def _expire_uploads(conn: Conn, now: datetime, ids: list[uuid.UUID] | None) -> int:
    with transient_errors(), conn.transaction():
        rows = conn.execute(
            "update app.collections set status = 'CANCELLED', cancelled_at = %(now)s,"
            " cancel_reason = 'expired'"
            " where status = 'UPLOADING' and %(now)s - created_at > %(age)s"
            f" and {_IN_SCOPE.format(column='id')} returning id",
            {"now": now, "age": UPLOAD_EXPIRY, "ids": ids},
        ).fetchall()
    if rows:
        logger.warning("collection_upload_expired count=%d", len(rows))
    return len(rows)


# ───────────────────────────── 2. 보관 기한 ─────────────────────────────

_DUE = (
    " c.originals_delete_after is not null and c.originals_delete_after <= %(now)s"
    " and ci.status = 'VERIFIED' and (ci.original_deleted_at is null"
    "  or ci.display_deleted_at is null"
    "  or (c.collection_type <> 'RECEIPT' and ci.redaction_path is not null"
    "      and ci.redaction_deleted_at is null))"
)
_DUE_COLUMNS = (
    "ci.id, ci.original_path, ci.display_path, ci.redaction_path, c.collection_type,"
    " ci.original_deleted_at, ci.display_deleted_at, ci.redaction_deleted_at"
)


def _due_paths(row: Row) -> dict[str, str]:
    """이 이미지에서 지울 변형 → 경로(아직 기록되지 않은 것만). 영수증 가린 본은 남긴다."""
    due: dict[str, str] = {}
    if row["original_deleted_at"] is None:
        due["original"] = row["original_path"]
    if row["display_deleted_at"] is None:
        due["display"] = row["display_path"]
    if (
        row["collection_type"] != "RECEIPT"
        and row["redaction_path"] is not None
        and row["redaction_deleted_at"] is None
    ):
        due["redaction"] = row["redaction_path"]
    return due


def _retention(
    conn: Conn,
    storage: CleanupStorage,
    now: datetime,
    budget: int,
    result: Result,
    ids: list[uuid.UUID] | None,
) -> int:
    """보관 기한 삭제. 다룬 객체 수(예산 사용량)를 돌려준다."""
    rows = conn.execute(
        f"select {_DUE_COLUMNS} from app.collection_images ci"
        " join app.collections c on c.id = ci.collection_id"
        f" where {_DUE} and {_IN_SCOPE.format(column='c.id')}"
        " order by c.originals_delete_after, ci.id limit %(limit)s",
        {"now": now, "limit": budget + 1, "ids": ids},
    ).fetchall()
    chosen: list[uuid.UUID] = []
    used = 0
    for row in rows:
        size = len(_due_paths(row))
        if used + size > budget:
            result.has_more = True
            break
        chosen.append(row["id"])
        used += size
    for start in range(0, len(chosen), RETENTION_CHUNK):
        _retain_chunk(conn, storage, now, chosen[start : start + RETENTION_CHUNK], result)
    return used


def _retain_chunk(
    conn: Conn, storage: CleanupStorage, now: datetime, ids: list[uuid.UUID], result: Result
) -> None:
    with transient_errors(), conn.transaction():
        # 수집 FOR SHARE(기한 연장과 줄을 섬) → 이미지 FOR UPDATE, 잠금 안에서 다시 판정
        rows = conn.execute(
            f"select {_DUE_COLUMNS} from app.collection_images ci"
            " join app.collections c on c.id = ci.collection_id"
            f" where ci.id = any(%(ids)s) and {_DUE}"
            " order by ci.id for share of c for update of ci",
            {"now": now, "ids": ids},
        ).fetchall()
        plans = [(row["id"], _due_paths(row)) for row in rows]
        paths = [p for _, due in plans for p in due.values()]
        if not paths:
            return
        try:
            removed = storage.remove(paths)
        except StorageUnavailable:
            # 삭제를 확인하지 못했다: 아무것도 기록하지 않는다(다음 실행이 다시 지운다)
            result.failed_objects += len(paths)
            return
        result.deleted_objects += len(removed)
        for image_id, due in plans:
            conn.execute(
                "update app.collection_images set"
                " original_deleted_at = case when %(o)s then %(now)s else original_deleted_at end,"
                " display_deleted_at = case when %(d)s then %(now)s else display_deleted_at end,"
                " redaction_deleted_at ="
                "  case when %(r)s then %(now)s else redaction_deleted_at end"
                " where id = %(id)s",
                {
                    "id": image_id,
                    "now": now,
                    "o": "original" in due,
                    "d": "display" in due,
                    "r": "redaction" in due,
                },
            )


# ───────────────────────────── 3. 목록 청소 ─────────────────────────────


@dataclass(frozen=True)
class _Parsed:
    kind: str
    collection_id: uuid.UUID
    image_id: uuid.UUID


def _parse(path: str) -> _Parsed | None:
    parts = path.split("/")
    if len(parts) != 4 or parts[0] not in KINDS or not parts[3]:
        return None
    try:
        return _Parsed(KINDS[parts[0]], uuid.UUID(parts[1]), uuid.UUID(parts[2]))
    except ValueError:
        return None


@dataclass(frozen=True)
class _Snapshot:
    collections: dict[uuid.UUID, Row]
    images: dict[uuid.UUID, Row]


def _snapshot(conn: Conn, objects: Iterable[StoredObject]) -> _Snapshot:
    ids = sorted({p.collection_id for o in objects if (p := _parse(o.path)) is not None})
    if not ids:
        return _Snapshot({}, {})
    collections = conn.execute(
        "select id, status from app.collections where id = any(%s)", (ids,)
    ).fetchall()
    images = conn.execute(
        "select id, collection_id, status, upload_id, original_path, display_path,"
        " redaction_path, original_deleted_at, display_deleted_at, redaction_deleted_at"
        " from app.collection_images where collection_id = any(%s)",
        (ids,),
    ).fetchall()
    return _Snapshot({r["id"]: r for r in collections}, {r["id"]: r for r in images})


def _protected(image: Row) -> set[str]:
    """지우면 안 되는 경로. 보관 기한 삭제가 기록된 변형은 빠진다."""
    keep: set[str] = set()
    if image["original_deleted_at"] is None:
        keep.add(image["original_path"])
    if image["status"] == "VERIFIED" and image["display_deleted_at"] is None:
        keep.add(image["display_path"])
    if image["status"] == "PENDING":
        # verify가 파생본을 쓰고 DB를 바꾸기 전 — 이 경로는 곧 현재 보기용이 된다
        keep.add(repository.display_path(image["collection_id"], image["id"], image["upload_id"]))
    if image["redaction_path"] is not None and image["redaction_deleted_at"] is None:
        keep.add(image["redaction_path"])
    return keep


def _deletable(obj: StoredObject, snap: _Snapshot, now: datetime) -> bool:
    parsed = _parse(obj.path)
    if parsed is not None:
        collection = snap.collections.get(parsed.collection_id)
        if collection is not None and collection["status"] == "CANCELLED":
            return True  # 취소된 수집: 세 prefix 전부, 나이 무관
        image = snap.images.get(parsed.image_id)
        if (
            collection is not None
            and image is not None
            and image["collection_id"] == parsed.collection_id
            and obj.path in _protected(image)
        ):
            return False
    # 현재 경로가 아님(또는 모르는 경로·수집·이미지): 바뀐 지 24시간 초과만, 나이를 모르면 보류
    return obj.changed_at is not None and now - obj.changed_at > ORPHAN_AGE


def _sweep(
    conn: Conn,
    storage: CleanupStorage,
    now: datetime,
    budget: int,
    result: Result,
    prefixes: Sequence[str] = PREFIXES,
) -> None:
    candidates: list[StoredObject] = []
    for prefix in prefixes:
        if len(candidates) > budget:
            break
        try:
            for page in storage.list_objects(prefix):
                snap = _snapshot(conn, page)
                candidates.extend(o for o in page if _deletable(o, snap, now))
                if len(candidates) > budget:
                    break
        except StorageUnavailable:
            result.has_more = True  # 목록이 불완전: 남은 것이 있을 수 있다
    if len(candidates) > budget:
        result.has_more = True
        candidates = candidates[:budget]
    if not candidates:
        return
    # 지우기 직전 다시 판정(목록 뒤 verify·가리기·취소 등이 커밋됐을 수 있다)
    snap = _snapshot(conn, candidates)
    paths = sorted({o.path for o in candidates if _deletable(o, snap, now)})
    _remove(storage, paths, result)


def _remove(storage: CleanupStorage, paths: Sequence[str], result: Result) -> None:
    for start in range(0, len(paths), DELETE_BATCH):
        batch = paths[start : start + DELETE_BATCH]
        try:
            result.deleted_objects += len(storage.remove(batch))
        except StorageUnavailable:
            result.failed_objects += len(batch)
