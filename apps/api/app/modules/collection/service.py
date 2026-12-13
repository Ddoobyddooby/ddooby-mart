"""수집 이미지 업로드 (T11, docs/api/contract.md 5.5절).

연결은 autocommit이고 DB 쓰기마다 짧은 트랜잭션을 연다. Storage 호출은 트랜잭션 밖에서 한다.
실패 순서별 잔여물과 청소 담당은 contract 5.5.5절이다. 이 모듈의 순서 규칙:

- 생성: DB 커밋 → 서명 발급(실패하면 503, 행은 남는다. 같은 키로 다시 생성하면 URL을 새로 준다)
- 검증 거부: DB(`upload_id` 교체) 커밋 → 옛 객체 삭제(실패해도 거부 응답, 고아는 T14)
- 검증 성공: 파생본 저장 → DB 커밋(실패하면 503, 다시 검증하면 같은 경로에 덮어쓴다)
- 취소: DB 커밋 → 객체 삭제(실패해도 200, 다시 취소하면 다시 지운다)
"""

import logging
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
from app.modules.collection import images, repository
from app.modules.collection.schemas import CollectionCreate
from app.modules.collection.storage import (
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
    image_id: uuid.UUID
    position: int
    upload_url: str
    expires_at: datetime


def _sign(storage: Storage, rows: list[Row]) -> list[Upload]:
    uploads: list[Upload] = []
    for row in rows:
        if row["status"] != "PENDING":
            continue
        path = row["original_path"]
        assert isinstance(path, str)
        issued = datetime.now(UTC)
        try:
            url = storage.sign_upload(path)
        except StorageUnavailable:
            raise storage_unavailable() from None
        position = row["position"]
        image_id = row["id"]
        assert isinstance(position, int) and isinstance(image_id, uuid.UUID)
        uploads.append(Upload(image_id, position, url, issued + UPLOAD_URL_LIFETIME))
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


def upload_url(
    conn: Conn, storage: Storage, collection_id: uuid.UUID, image_id: uuid.UUID
) -> Upload:
    row = _image_or_404(conn, collection_id, image_id)
    if _status(conn, collection_id) != "UPLOADING":
        raise not_uploading()
    if row["status"] != "PENDING":
        raise _error(
            409,
            "CONFLICT",
            ["path", "image_id"],
            "이미 검증된 이미지입니다.",
            "already_verified",
        )
    return _sign(storage, [row])[0]


# ───────────────────────────── 검증 ─────────────────────────────


def _delete_quietly(storage: Storage, paths: list[str], action: str) -> None:
    try:
        storage.delete(paths)
    except StorageUnavailable:
        # 응답은 그대로 둔다. 남은 객체는 T14 청소 대상(contract 5.5.5절)
        logger.warning("collection_objects_left action=%s count=%d", action, len(paths))


def _reject(
    conn: Conn,
    storage: Storage,
    row: Row,
    kind: str,
    extra_paths: list[str] | None = None,
    **extra: object,
) -> AppError:
    collection_id, image_id, upload_id = row["collection_id"], row["id"], row["upload_id"]
    assert isinstance(collection_id, uuid.UUID) and isinstance(image_id, uuid.UUID)
    assert isinstance(upload_id, uuid.UUID)
    with transient_errors(), conn.transaction():
        repository.rotate_upload(conn, collection_id, image_id, upload_id, kind)
    path = row["original_path"]
    assert isinstance(path, str)
    _delete_quietly(storage, [path, *(extra_paths or [])], "reject")
    logger.info("collection_image_rejected type=%s", kind)
    return rejection_error(kind, **extra)


def _duplicate(conn: Conn, storage: Storage, row: Row, sha256: str, extra: list[str]) -> AppError:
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


def verify(conn: Conn, storage: Storage, collection_id: uuid.UUID, image_id: uuid.UUID) -> Row:
    row = _image_or_404(conn, collection_id, image_id)
    status = _status(conn, collection_id)
    if row["status"] == "VERIFIED" and status != "CANCELLED":
        return row  # 같은 결과(확정 뒤 재시도 포함)
    if status != "UPLOADING":
        raise not_uploading()
    path, upload_id = row["original_path"], row["upload_id"]
    assert isinstance(path, str) and isinstance(upload_id, uuid.UUID)

    try:
        data = storage.download(path, images.MAX_BYTES)
    except TooLarge:
        raise _reject(conn, storage, row, "file_too_large") from None
    except StorageUnavailable:
        raise storage_unavailable() from None
    if data is None:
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
        raise _reject(conn, storage, row, rejected.kind) from None

    if repository.holder_of(conn, checked.sha256, image_id) is not None:
        raise _duplicate(conn, storage, row, checked.sha256, [])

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
    try:
        with transient_errors(), conn.transaction():
            # 취소와 겹치면 취소가 먼저 끝나기를 기다린 뒤 상태를 본다(contract 5.5.5절)
            locked = repository.lock_collection(conn, collection_id, "share")
            if locked is None or locked["status"] != "UPLOADING":
                # 방금 저장한 파생본은 DB가 가리키지 않으므로 지운다(실패하면 T14)
                _delete_quietly(storage, [display], "cancelled_during_verify")
                raise not_uploading()
            changed = repository.mark_verified(conn, collection_id, image_id, upload_id, values)
    except psycopg.errors.UniqueViolation as exc:
        if exc.diag.constraint_name != "collection_images_sha256_key":
            raise
        # 같은 바이트의 다른 검증이 먼저 커밋했다
        raise _duplicate(conn, storage, row, checked.sha256, [display]) from None
    current = _image_or_404(conn, collection_id, image_id)
    if not changed and current["status"] != "VERIFIED":
        # 같은 이미지의 다른 검증이 시도를 바꿨다(거부). 같은 바이트면 같은 판정이다
        raise not_uploading()
    logger.info("collection_image_verified format=%s", checked.format)
    return current


# ───────────────────────────── 확정·취소 ─────────────────────────────


def finalize(conn: Conn, collection_id: uuid.UUID) -> dict[str, object]:
    with transient_errors(), conn.transaction():
        locked = repository.lock_collection(conn, collection_id, "update")
        if locked is None:
            raise not_found()
        if locked["status"] == "CANCELLED":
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
    return detail(conn, collection_id)


def cancel(
    conn: Conn, storage: Storage, collection_id: uuid.UUID, admin_id: uuid.UUID
) -> dict[str, object]:
    with transient_errors(), conn.transaction():
        locked = repository.lock_collection(conn, collection_id, "update")
        if locked is None:
            raise not_found()
        if locked["status"] == "UPLOADED":
            raise not_uploading()
        if locked["status"] == "UPLOADING":
            repository.cancel(conn, collection_id, admin_id)
    paths = repository.object_paths(repository.images(conn, collection_id))
    _delete_quietly(storage, paths, "cancel")
    return detail(conn, collection_id)


# ───────────────────────────── 바이트 ─────────────────────────────


@dataclass(frozen=True)
class Content:
    path: str
    content_type: str
    filename: str | None  # original만(첨부)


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
    fmt = row["format"]
    assert isinstance(fmt, str)
    if variant == "display":
        path = row["display_path"]
        assert isinstance(path, str)
        return Content(path, "image/jpeg", None)
    path = row["original_path"]
    assert isinstance(path, str)
    return Content(path, CONTENT_TYPES[fmt], f"{image_id}.{EXTENSIONS[fmt]}")
