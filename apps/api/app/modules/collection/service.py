"""수집 이미지 업로드·가리기 (T11·T12, docs/api/contract.md 5.5·5.6절).

연결은 autocommit이고 DB 쓰기마다 짧은 트랜잭션을 연다. Storage 호출은 트랜잭션 밖에서 한다.
실패 순서별 잔여물과 청소 담당은 contract 5.5.5절이다. 이 모듈의 순서 규칙:

- 생성: DB 커밋 → 서명 발급(실패하면 503, 행은 남는다. 같은 키로 다시 생성하면 URL을 새로 준다)
- 검증 거부: DB(`upload_id` 교체) 커밋 → 옛 객체 삭제(실패해도 거부 응답, 고아는 T14).
  교체하지 못했으면 다시 읽고, DB가 가리키는 경로는 지우지 않는다
- 검증 성공: 파생본 저장 → 잠금 안에서 현재 상태 확인 → DB 커밋(실패하면 503, 다시 검증하면
  같은 경로에 덮어쓴다). 이미 같은 시도가 VERIFIED면 그 결과(200), 시도가 바뀌었거나 취소됐으면
  방금 만든 파생본만 지운다
- 다시 올리기(replace): DB(`upload_id` 교체) 커밋 → 옛 원본 삭제 → 새 경로 서명
- 취소: DB 커밋 → 객체 삭제(실패해도 200, 다시 취소하면 다시 지운다)
- 가리기(T12): 가린 본 저장(upsert 없음, 새 id 경로) → 잠금 안에서 base 대조·DB 커밋(지면 방금
  올린 객체 삭제, 409) → 옛 가린 본 삭제(실패하면 고아, T14). 해제: DB 커밋 → 객체 삭제
"""

import logging
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import psycopg

from app.core.cursor import decode_cursor
from app.core.errors import DEFAULT_MESSAGES, AppError, ErrorDetail
from app.core.listing import page
from app.db.connection import Conn, Row
from app.db.integrity import transient_errors
from app.db.locks import lock_store
from app.modules.collection import images, redaction, repository
from app.modules.collection.schemas import CollectionCreate, RedactionRequest
from app.modules.collection.storage import (
    AlreadyUploaded,
    Storage,
    StorageUnavailable,
    TooLarge,
    storage_unavailable,
)

logger = logging.getLogger(__name__)

ADMIN_CURSOR = "admin-collections"
UPLOAD_URL_LIFETIME = timedelta(hours=2)  # Storage UPLOAD_SIGNED_URL_EXPIRATION_TIME(참고값)

CONTENT_TYPES: dict[str, str] = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
    "HEIC": "image/heic",
}
EXTENSIONS: dict[str, str] = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp", "HEIC": "heic"}


# ───────────────────────────── 오류 ─────────────────────────────


def _error(status: int, code: str, loc: list[str | int], message: str, kind: str, **extra: object):
    detail = ErrorDetail.model_validate({"loc": loc, "message": message, "type": kind, **extra})
    return AppError(status, code, DEFAULT_MESSAGES[status], [detail])


def not_found() -> AppError:
    return AppError(404, "NOT_FOUND", DEFAULT_MESSAGES[404])


def not_uploading() -> AppError:
    return _error(409, "CONFLICT", ["path", "id"], "업로드 중인 수집이 아닙니다.", "not_uploading")


_REJECTIONS: dict[str, tuple[int, str, str]] = {
    "file_too_large": (413, "PAYLOAD_TOO_LARGE", "파일이 15MB를 넘습니다."),
    "too_many_pixels": (
        413,
        "PAYLOAD_TOO_LARGE",
        "이미지 픽셀 수가 상한(5천만)을 넘습니다. 해상도를 낮춰 다시 올리세요.",
    ),
    "unsupported_format": (
        415,
        "UNSUPPORTED_MEDIA_TYPE",
        "JPEG·PNG·WebP·HEIC 이미지만 올릴 수 있습니다.",
    ),
    "animated": (415, "UNSUPPORTED_MEDIA_TYPE", "움직이는 이미지는 올릴 수 없습니다."),
    "undecodable": (422, "VALIDATION_ERROR", "이미지를 읽을 수 없습니다(깨졌거나 잘린 파일)."),
    "duplicate_image": (409, "CONFLICT", "같은 이미지가 이미 다른 수집(또는 이 수집)에 있습니다."),
}


def rejection_error(kind: str, **extra: object) -> AppError:
    status, code, message = _REJECTIONS[kind]
    return _error(status, code, ["path", "image_id"], message, kind, **extra)


# ───────────────────────────── 조회 ─────────────────────────────


def list_admin(
    conn: Conn,
    collection_type: str | None,
    store_id: uuid.UUID | None,
    status: str | None,
    cursor: str | None,
    limit: int,
) -> tuple[list[Row], str | None]:
    after = None
    if cursor:
        at, collection_id = decode_cursor(cursor, ADMIN_CURSOR, ["timestamp", "uuid"])
        assert isinstance(at, datetime) and isinstance(collection_id, uuid.UUID)
        after = (at, collection_id)
    rows = repository.list_admin(conn, collection_type, store_id, status, after, limit + 1)
    return page(rows, limit, ADMIN_CURSOR, lambda r: [r["created_at"], r["id"]])


def detail(conn: Conn, collection_id: uuid.UUID) -> dict[str, object]:
    row = repository.get_summary(conn, collection_id)
    if row is None:
        raise not_found()
    return {**row, "images": repository.images(conn, collection_id)}


def _image_or_404(conn: Conn, collection_id: uuid.UUID, image_id: uuid.UUID) -> Row:
    row = repository.image(conn, collection_id, image_id)
    if row is None:
        raise not_found()
    return row


def _status(conn: Conn, collection_id: uuid.UUID) -> str:
    row = repository.get_summary(conn, collection_id)
    if row is None:
        raise not_found()
    status = row["status"]
    assert isinstance(status, str)
    return status


# ───────────────────────────── 생성·URL ─────────────────────────────


@dataclass(frozen=True)
class Upload:
    """슬롯 하나의 업로드 안내. `uploaded`면 원본이 이미 있다 → URL 없이 verify를 부른다."""

    image_id: uuid.UUID
    position: int
    attempt_id: (
        uuid.UUID
    )  # 이 안내가 가리키는 업로드 시도(upload_id). verify·replace에 그대로 보낸다
    upload_url: str | None
    expires_at: datetime | None
    uploaded: bool


def _sign(storage: Storage, rows: list[Row]) -> list[Upload]:
    uploads: list[Upload] = []
    for row in rows:
        if row["status"] != "PENDING":
            continue
        path = row["original_path"]
        position = row["position"]
        image_id = row["id"]
        attempt = row["upload_id"]
        assert isinstance(path, str) and isinstance(attempt, uuid.UUID)
        assert isinstance(position, int) and isinstance(image_id, uuid.UUID)
        issued = datetime.now(UTC)
        try:
            url = storage.sign_upload(path)
        except AlreadyUploaded:
            # PUT은 끝났고 verify 전에 끊긴 슬롯(T11 리뷰 S1-3). 같은 경로엔 다시 올릴 수 없다
            uploads.append(Upload(image_id, position, attempt, None, None, True))
            continue
        except StorageUnavailable:
            raise storage_unavailable() from None
        expires = issued + UPLOAD_URL_LIFETIME
        uploads.append(Upload(image_id, position, attempt, url, expires, False))
    return uploads


def _same_request(row: Row, body: CollectionCreate) -> bool:
    return (
        row["collection_type"] == body.collection_type
        and row["store_id"] == body.store_id
        and row["image_count"] == body.image_count
    )


def _idempotency_mismatch() -> AppError:
    return _error(
        409,
        "CONFLICT",
        ["body", "idempotency_key"],
        "같은 키로 다른 내용의 수집을 이미 만들었습니다.",
        "idempotency_mismatch",
    )


def create(
    conn: Conn, storage: Storage, body: CollectionCreate, admin_id: uuid.UUID
) -> tuple[dict[str, object], list[Upload], bool]:
    """(수집, 업로드 URL, 새로 만들었는지)."""
    collection_id = uuid.uuid4()
    created = True
    with transient_errors(), conn.transaction():
        existing = repository.get_by_key(conn, body.idempotency_key)
        if existing is not None:
            if not _same_request(existing, body):
                raise _idempotency_mismatch()
            collection_id, created = existing["id"], False
        else:
            active = lock_store(conn, body.store_id)
            if active is None:
                raise _error(
                    422,
                    "VALIDATION_ERROR",
                    ["body", "store_id"],
                    "존재하지 않는 마트입니다.",
                    "missing",
                )
            if not active:
                raise _error(
                    422,
                    "VALIDATION_ERROR",
                    ["body", "store_id"],
                    "비활성인 마트(또는 지역)입니다.",
                    "inactive",
                )
            try:
                with conn.transaction():  # 세이브포인트: 같은 키 동시 요청이 먼저 커밋했을 때
                    repository.insert_collection(
                        conn,
                        collection_id,
                        body.collection_type,
                        body.store_id,
                        body.image_count,
                        body.idempotency_key,
                        admin_id,
                    )
            except psycopg.errors.UniqueViolation as exc:
                if exc.diag.constraint_name != "collections_idempotency_key_key":
                    raise
                existing = repository.get_by_key(conn, body.idempotency_key)
                assert existing is not None
                if not _same_request(existing, body):
                    raise _idempotency_mismatch() from None
                collection_id, created = existing["id"], False
            else:
                repository.insert_images(conn, collection_id, body.image_count)
    assert isinstance(collection_id, uuid.UUID)
    result = detail(conn, collection_id)
    rows = result["images"]
    assert isinstance(rows, list)
    uploads = _sign(storage, rows) if result["status"] == "UPLOADING" else []  # pyright: ignore[reportUnknownArgumentType]
    return result, uploads, created


def _already_verified() -> AppError:
    return _error(
        409, "CONFLICT", ["path", "image_id"], "이미 검증된 이미지입니다.", "already_verified"
    )


def attempt_mismatch() -> AppError:
    return _error(
        409,
        "CONFLICT",
        ["body", "attempt_id"],
        "이 슬롯의 파일이 바뀌었습니다. 올릴 파일을 다시 고르세요.",
        "attempt_mismatch",
    )


def upload_url(
    conn: Conn,
    storage: Storage,
    collection_id: uuid.UUID,
    image_id: uuid.UUID,
    replace: bool,
    attempt_id: uuid.UUID | None,
) -> Upload:
    """슬롯의 업로드 안내(현재 시도).

    `replace`면 `attempt_id`가 현재 시도일 때만 새 시도로 바꾸고(옛 원본 삭제) 새 URL을 준다.
    수집 → 슬롯 순으로 잠그고 UPLOADING·PENDING·예상 시도를 한 트랜잭션에서 확인한다
    (T11 재리뷰 1 S1-3·S2-R1). 경합에서 진 요청에는 이긴 쪽의 URL·시도를 주지 않는다.
    """
    if not replace:
        row = _image_or_404(conn, collection_id, image_id)
        if _status(conn, collection_id) != "UPLOADING":
            raise not_uploading()
        if row["status"] != "PENDING":
            raise _already_verified()
        return _sign(storage, [row])[0]

    assert attempt_id is not None
    with transient_errors(), conn.transaction():
        locked = repository.lock_collection(conn, collection_id, "share")
        current = repository.lock_image(conn, collection_id, image_id)
        if locked is None or current is None:
            raise not_found()
        if locked["status"] != "UPLOADING":
            raise not_uploading()
        if current["status"] != "PENDING":
            raise _already_verified()
        if current["upload_id"] != attempt_id:
            raise attempt_mismatch()
        rotated = repository.rotate_upload(conn, collection_id, image_id, attempt_id, None)
        assert rotated  # 슬롯 잠금 안이라 바뀔 수 없다
        row = _image_or_404(conn, collection_id, image_id)
    old = current["original_path"]
    assert isinstance(old, str)
    _delete_quietly(storage, [old], "replace")
    return _sign(storage, [row])[0]


# ───────────────────────────── 검증 ─────────────────────────────

# 프로세스당 동시에 내려받기·디코드하는 verify 수와 그 차례를 기다리는 상한(T11 리뷰 S3-2).
# 내려받은 원본(최대 15MiB)을 든 채 줄 서는 요청이 쌓이지 않게 하고, 웹 프록시의 응답 헤더 대기
# (15초) 안에 503을 돌려준다
VERIFY_CONCURRENCY = 2
VERIFY_WAIT_SECONDS = 10.0
_VERIFY_SLOTS = threading.BoundedSemaphore(VERIFY_CONCURRENCY)


def verify_busy() -> AppError:
    return AppError(503, "VERIFY_BUSY", DEFAULT_MESSAGES[503], headers={"Retry-After": "5"})


def _delete_quietly(storage: Storage, paths: list[str], action: str) -> bool:
    """지웠으면 True. 실패해도 응답은 그대로 둔다. 남은 객체는 T14 청소 대상(contract 5.5.5절)."""
    try:
        storage.delete(paths)
    except StorageUnavailable:
        logger.warning("collection_objects_left action=%s count=%d", action, len(paths))
        return False
    return True


def _replaced(current: Row) -> AppError:
    """요청한 시도가 현재 시도가 아니다(다른 검증의 거부 또는 replace). 자동 재검증 금지 신호."""
    kind = current["last_rejection"]
    if current["status"] == "PENDING" and isinstance(kind, str):
        return rejection_error(kind)  # 이 시도가 거부됐다(같은 바이트면 같은 판정)
    return attempt_mismatch()


def _reject(
    conn: Conn,
    storage: Storage,
    row: Row,
    kind: str,
    extra_paths: list[str] | None = None,
    **extra: object,
) -> Row:
    """거부: 시도를 바꾸고(DB 커밋) 옛 시도의 객체를 지운다. 거부면 AppError를 던진다.

    시도를 바꾸지 못했으면 다시 읽는다. 같은 시도가 그사이 VERIFIED가 됐으면(중복을 막던 수집이
    취소된 경우 등) 그 결과를 돌려주고 **아무것도 지우지 않는다** — DB가 가리키는 경로다(리뷰 S3-1).
    """
    collection_id, image_id, upload_id = row["collection_id"], row["id"], row["upload_id"]
    assert isinstance(collection_id, uuid.UUID) and isinstance(image_id, uuid.UUID)
    assert isinstance(upload_id, uuid.UUID)
    with transient_errors(), conn.transaction():
        rotated = repository.rotate_upload(conn, collection_id, image_id, upload_id, kind)
    if not rotated:
        current = _image_or_404(conn, collection_id, image_id)
        if current["upload_id"] == upload_id and current["status"] == "VERIFIED":
            if _status(conn, collection_id) == "CANCELLED":
                raise not_uploading()
            return current
    path = row["original_path"]
    assert isinstance(path, str)
    # 여기 온 경로는 모두 옛 upload_id의 것이라 DB가 가리키지 않는다
    _delete_quietly(storage, [path, *(extra_paths or [])], "reject")
    logger.info("collection_image_rejected type=%s", kind)
    raise rejection_error(kind, **extra)


def _duplicate(conn: Conn, storage: Storage, row: Row, sha256: str, extra: list[str]) -> Row:
    image_id = row["id"]
    assert isinstance(image_id, uuid.UUID)
    holder = repository.holder_of(conn, sha256, image_id)
    return _reject(
        conn,
        storage,
        row,
        "duplicate_image",
        extra,
        existing_collection_id=holder["collection_id"] if holder else None,
        existing_image_id=holder["id"] if holder else None,
    )


def verify(
    conn: Conn,
    storage: Storage,
    collection_id: uuid.UUID,
    image_id: uuid.UUID,
    attempt_id: uuid.UUID,
) -> Row:
    """`attempt_id` 시도의 원본을 검증한다.

    처음 읽을 때와 마지막 잠금 때 현재 시도와 대조하고, 다르면 409(`attempt_mismatch` 또는 그
    시도의 거부) — 다른 파일을 확정하지 않는다(재리뷰 1 S1-3).
    """
    row = _image_or_404(conn, collection_id, image_id)
    status = _status(conn, collection_id)
    if row["upload_id"] != attempt_id:
        raise _replaced(row) if row["status"] == "PENDING" else attempt_mismatch()
    if row["status"] == "VERIFIED" and status != "CANCELLED":
        return row  # 같은 결과(확정 뒤 재시도 포함)
    if status != "UPLOADING":
        raise not_uploading()
    if not _VERIFY_SLOTS.acquire(timeout=VERIFY_WAIT_SECONDS):
        raise verify_busy()
    try:
        return _verify(conn, storage, row)
    finally:
        _VERIFY_SLOTS.release()


def _verify(conn: Conn, storage: Storage, row: Row) -> Row:
    collection_id, image_id = row["collection_id"], row["id"]
    path, upload_id = row["original_path"], row["upload_id"]
    assert isinstance(collection_id, uuid.UUID) and isinstance(image_id, uuid.UUID)
    assert isinstance(path, str) and isinstance(upload_id, uuid.UUID)

    try:
        data = storage.download(path, images.MAX_BYTES)
    except TooLarge:
        return _reject(conn, storage, row, "file_too_large")
    except StorageUnavailable:
        raise storage_unavailable() from None
    if data is None:
        current = _image_or_404(conn, collection_id, image_id)
        if current["upload_id"] != upload_id:
            raise _replaced(current)
        raise _error(
            409,
            "CONFLICT",
            ["path", "image_id"],
            "아직 올라온 파일이 없습니다. 업로드를 마친 뒤 검증하세요.",
            "not_uploaded",
        )
    try:
        checked = images.inspect(data)
    except images.Rejection as rejected:
        return _reject(conn, storage, row, rejected.kind)
    except images.Busy:
        raise verify_busy() from None

    if repository.holder_of(conn, checked.sha256, image_id) is not None:
        return _duplicate(conn, storage, row, checked.sha256, [])

    display = repository.display_path(collection_id, image_id, upload_id)
    try:
        storage.upload(display, checked.display_jpeg, "image/jpeg")
    except StorageUnavailable:
        raise storage_unavailable() from None

    values: dict[str, object] = {
        "format": checked.format,
        "byte_size": checked.byte_size,
        "sha256": checked.sha256,
        "width": checked.width,
        "height": checked.height,
    }
    # 잠금 안에서 읽은 현재 슬롯·수집 상태로 결과와 정리를 정한다(T11 리뷰 S1-2).
    # 수집은 FOR SHARE(취소·확정과 순서를 맞춘다), 슬롯은 FOR UPDATE(같은 슬롯 검증끼리)
    outcome: Row | AppError
    try:
        with transient_errors(), conn.transaction():
            locked = repository.lock_collection(conn, collection_id, "share")
            current = repository.lock_image(conn, collection_id, image_id)
            if locked is None or current is None:
                raise not_found()
            if current["upload_id"] != upload_id:
                outcome = _replaced(current)  # 이 파생본의 경로는 DB가 가리키지 않는다
            elif locked["status"] == "CANCELLED":
                outcome = not_uploading()  # 취소가 이미 지운 뒤 다시 생긴 파생본
            elif current["status"] == "VERIFIED":
                # 같은 시도를 다른 검증이 먼저 통과시켰다(확정까지 끝났을 수 있다).
                # 같은 바이트라 같은 경로에 같은 파생본이다 — DB가 가리키므로 지우지 않는다
                return current
            else:
                repository.mark_verified(conn, collection_id, image_id, upload_id, values)
                outcome = _image_or_404(conn, collection_id, image_id)
    except psycopg.errors.UniqueViolation as exc:
        if exc.diag.constraint_name != "collection_images_sha256_key":
            raise
        # 같은 바이트의 다른 검증이 먼저 커밋했다
        return _duplicate(conn, storage, row, checked.sha256, [display])
    if isinstance(outcome, AppError):
        _delete_quietly(storage, [display], "stale_verify")
        raise outcome
    logger.info("collection_image_verified format=%s", checked.format)
    return outcome


# ───────────────────────────── 확정·취소 ─────────────────────────────


def finalize(conn: Conn, collection_id: uuid.UUID) -> dict[str, object]:
    with transient_errors(), conn.transaction():
        locked = repository.lock_collection(conn, collection_id, "update")
        if locked is None:
            raise not_found()
        # 허용 목록: UPLOADING(확정)·UPLOADED(멱등)만. 추출 이후·취소·새 상태는 거부
        if locked["status"] not in ("UPLOADING", "UPLOADED"):
            raise not_uploading()
        if locked["status"] == "UPLOADING":
            pending = [
                r["id"] for r in repository.images(conn, collection_id) if r["status"] != "VERIFIED"
            ]
            if pending:
                raise _error(
                    409,
                    "CONFLICT",
                    ["path", "id"],
                    "검증되지 않은 이미지가 있습니다.",
                    "images_not_verified",
                    image_ids=pending,
                )
            repository.finalize(conn, collection_id)
        # 잠금 안에서 읽는다: 커밋 직후 시작된 추출(PROCESSING)과 응답이 섞이지 않게
        return detail(conn, collection_id)


def cancel(
    conn: Conn, storage: Storage, collection_id: uuid.UUID, admin_id: uuid.UUID
) -> dict[str, object]:
    with transient_errors(), conn.transaction():
        locked = repository.lock_collection(conn, collection_id, "update")
        if locked is None:
            raise not_found()
        # 허용 목록: 확정 이후(UPLOADED·PROCESSING·PENDING_REVIEW·FAILED·새 상태)는 지우지 않는다
        if locked["status"] not in ("UPLOADING", "CANCELLED"):
            raise not_uploading()
        if locked["status"] == "UPLOADING":
            repository.cancel(conn, collection_id, admin_id)
    rows = repository.images(conn, collection_id)
    deleted = _delete_collection_objects(storage, collection_id, rows)
    return {**detail(conn, collection_id), "objects_deleted": deleted}


def _collection_prefixes(collection_id: uuid.UUID) -> list[str]:
    # T11 cancel은 UPLOADING만이라 가린 본이 없지만, 수집의 모든 접두사를 한곳에 둔다(T12·T14)
    return [f"originals/{collection_id}", f"display/{collection_id}", f"redacted/{collection_id}"]


def _delete_collection_objects(storage: Storage, collection_id: uuid.UUID, rows: list[Row]) -> bool:
    """수집의 객체를 **모두** 지운다: DB의 현재 경로 + prefix 목록(과거 시도의 원본, 지우지 못한
    파생본, 옛 토큰으로 올린 고아까지). 지운 뒤 다시 목록을 봐서 비어 있을 때만 True
    (재리뷰 1 S2-5: 현재 경로만 지우고 '삭제 완료'라 하지 않는다)."""
    paths = set(repository.object_paths(rows))
    listed = True
    for prefix in _collection_prefixes(collection_id):
        try:
            paths.update(storage.list_paths(prefix))
        except StorageUnavailable:
            listed = False
    if not _delete_quietly(storage, sorted(paths), "cancel") or not listed:
        return False
    try:
        return not any(storage.list_paths(p) for p in _collection_prefixes(collection_id))
    except StorageUnavailable:
        return False


# ───────────────────────────── 바이트 ─────────────────────────────


@dataclass(frozen=True)
class Content:
    path: str
    content_type: str
    filename: str | None  # original만(첨부)


def retention_deleted() -> AppError:
    return _error(
        410,
        "GONE",
        ["query", "variant"],
        "보관 기한이 지나 삭제된 이미지입니다.",
        "retention_deleted",
    )


# 변형 → 보관 기한 삭제 기록 열(T14b). 기록이 있는 변형만 410(기한만으로 410 하지 않는다)
_DELETED_AT = {
    "original": "original_deleted_at",
    "display": "display_deleted_at",
    "redacted": "redaction_deleted_at",
}


def content(conn: Conn, collection_id: uuid.UUID, image_id: uuid.UUID, variant: str) -> Content:
    row = _image_or_404(conn, collection_id, image_id)
    if _status(conn, collection_id) == "CANCELLED":
        raise not_found()
    if row["status"] != "VERIFIED":
        raise _error(
            409,
            "CONFLICT",
            ["path", "image_id"],
            "검증을 마친 이미지만 볼 수 있습니다.",
            "not_verified",
        )
    if row[_DELETED_AT[variant]] is not None:
        raise retention_deleted()
    fmt = row["format"]
    assert isinstance(fmt, str)
    if variant == "redacted":
        path = row["redaction_path"]
        if not isinstance(path, str):
            raise _error(
                409, "CONFLICT", ["path", "image_id"], "가린 본이 없습니다.", "not_redacted"
            )
        return Content(path, "image/jpeg", None)
    if variant == "display":
        path = row["display_path"]
        assert isinstance(path, str)
        return Content(path, "image/jpeg", None)
    path = row["original_path"]
    assert isinstance(path, str)
    return Content(path, CONTENT_TYPES[fmt], f"{image_id}.{EXTENSIONS[fmt]}")


# ───────────────────────────── 가리기 (T12) ─────────────────────────────


def redaction_mismatch(loc: str) -> AppError:
    return _error(
        409,
        "CONFLICT",
        [loc, "base_redaction_id"],
        "다른 화면에서 이 이미지의 가림을 바꿨습니다. 다시 불러와 확인하세요.",
        "redaction_mismatch",
    )


def not_redactable() -> AppError:
    return _error(
        409,
        "CONFLICT",
        ["path", "id"],
        "업로드를 마친 수집의 검증된 이미지만 가릴 수 있습니다.",
        "not_redactable",
    )


def _redactable(collection_status: object, image: Row) -> bool:
    return (
        collection_status == "UPLOADED"
        and image["status"] == "VERIFIED"
        and image["released_at"] is None
    )


def redact(
    conn: Conn,
    storage: Storage,
    collection_id: uuid.UUID,
    image_id: uuid.UUID,
    body: RedactionRequest,
    admin_id: uuid.UUID,
) -> Row:
    """display에 상자를 검게 칠한 가린 본을 만들고 DB가 그것을 가리키게 한다(contract 5.6.2)."""
    row = _image_or_404(conn, collection_id, image_id)
    if not _redactable(_status(conn, collection_id), row):
        raise not_redactable()
    if row["redaction_id"] != body.base_redaction_id:
        raise redaction_mismatch("body")  # 내려받기 전에 낡은 화면을 돌려보낸다
    source = row["display_path"]
    assert isinstance(source, str)
    boxes = [redaction.Box(b.x, b.y, b.width, b.height) for b in body.boxes]
    if not _VERIFY_SLOTS.acquire(timeout=VERIFY_WAIT_SECONDS):
        raise verify_busy()
    try:
        try:
            display = storage.download(source, images.MAX_BYTES)
        except (StorageUnavailable, TooLarge):
            raise storage_unavailable() from None
        if display is None:
            logger.warning("collection_object_missing variant=display action=redact")
            raise storage_unavailable()
        try:
            with images.decode_turn():
                rendered = redaction.render(display, boxes)
        except images.Busy:
            raise verify_busy() from None
        except redaction.SourceInvalid:
            logger.warning("redaction_source_invalid")
            raise storage_unavailable() from None
    finally:
        _VERIFY_SLOTS.release()

    redaction_id = uuid.uuid4()
    path = repository.redaction_path(collection_id, image_id, redaction_id)
    try:
        storage.upload(path, rendered.jpeg, "image/jpeg", upsert=False)
    except (StorageUnavailable, AlreadyUploaded):  # 새 uuid 경로라 있을 수 없다 — 장애로 본다
        raise storage_unavailable() from None

    outcome: Row | AppError
    old: object = None
    # 본문이 끝났는지. 본문 안에서 난 예외 = COMMIT을 보내기 전 → 확정 롤백. 본문이 끝난 뒤 예외
    # (COMMIT 중 연결 끊김 등) = 커밋 여부 불명 → DB가 새 경로를 가리킬 수 있어 지우지 않는다
    # (T12 리뷰 S1-2. 커밋되지 않았으면 그 객체는 T14 고아 규칙이 지운다)
    body_done = False
    try:
        with transient_errors(), conn.transaction():
            locked = repository.lock_collection(conn, collection_id, "share")
            current = repository.lock_image(conn, collection_id, image_id)
            if locked is None or current is None:
                outcome = not_found()
            elif not _redactable(locked["status"], current):
                outcome = not_redactable()
            elif current["redaction_id"] != body.base_redaction_id:
                outcome = redaction_mismatch("body")
            else:
                old = current["redaction_path"]
                repository.set_redaction(
                    conn,
                    collection_id,
                    image_id,
                    redaction_id,
                    [b.model_dump() for b in body.boxes],
                    rendered.sha256,
                    admin_id,
                )
                outcome = _image_or_404(conn, collection_id, image_id)
            body_done = True
    except BaseException:
        if body_done:
            logger.warning("collection_redaction_commit_unknown")
        else:
            _delete_quietly(storage, [path], "redact_failed")  # 확정 롤백: DB가 가리키지 않는다
        raise
    if isinstance(outcome, AppError):
        _delete_quietly(storage, [path], "redact_lost")
        raise outcome
    if isinstance(old, str):
        _delete_quietly(storage, [old], "redact_replaced")
    logger.info("collection_image_redacted boxes=%d", len(boxes))
    return outcome


def unredact(
    conn: Conn,
    storage: Storage,
    collection_id: uuid.UUID,
    image_id: uuid.UUID,
    base_redaction_id: uuid.UUID,
) -> Row:
    """가린 본 해제(contract 5.6.2). 영수증은 다시 외부 전송 차단 상태가 된다."""
    with transient_errors(), conn.transaction():
        locked = repository.lock_collection(conn, collection_id, "share")
        current = repository.lock_image(conn, collection_id, image_id)
        if locked is None or current is None:
            raise not_found()
        if not _redactable(locked["status"], current):
            raise not_redactable()
        if current["redaction_id"] is None or current["redaction_id"] != base_redaction_id:
            raise redaction_mismatch("query")
        old = current["redaction_path"]
        repository.clear_redaction(conn, image_id)
        row = _image_or_404(conn, collection_id, image_id)
    # 커밋이 확인된 뒤에만 지운다. COMMIT 중 예외(결과 불명)는 위에서 올라가 아무것도 지우지 않는다
    # (커밋됐다면 옛 객체는 T14 고아, 아니면 DB가 계속 가리킨다 — T12 리뷰 S1-2)
    assert isinstance(old, str)
    _delete_quietly(storage, [old], "unredact")
    logger.info("collection_image_unredacted")
    return row
