"""외부(AI) 전송 전 이미지 확인·차단 (T12, docs/api/contract.md 5.6.5절).

**AI 추출(T13)과 모든 외부 호출은 `load_ai_inputs`가 돌려준 바이트만 쓴다.** 원본·display를 직접
읽어 보내는 경로를 다른 곳에 만들지 않는다.

fail-closed: 한 단계라도 실패·불확실하면 `AiInputBlocked`를 던지고 한 장도 돌려주지 않는다
(수집 전체 차단). 다른 변형으로 대체하지 않는다(가린 본이 없다고 display·원본을 주지 않는다).
원본(`originals/`)은
어떤 경우에도 읽지 않는다. 로그에는 수집·이미지 id와 사유만 남긴다.
"""

import hashlib
import logging
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from typing import Literal

from app.db.connection import Conn, Row
from app.modules.collection import images, redaction, repository
from app.modules.collection.storage import Storage, StorageUnavailable, TooLarge

logger = logging.getLogger(__name__)

BlockReason = Literal[
    "collection_not_found",
    "collection_not_ready",
    "image_not_ready",
    "redaction_required",
    "unexpected_path",
    "storage_unavailable",
    "object_missing",
    "hash_mismatch",
    "not_jpeg",
    "metadata_present",
]

# T12 시점에 외부 전송을 허용하는 수집 상태. T13이 처리 중 상태로 전이한 뒤 부르도록 넓힌다
DEFAULT_ALLOWED_STATUSES: frozenset[str] = frozenset({"UPLOADED"})


class AiInputBlocked(Exception):
    """외부 전송 차단. `reason`은 열거 값(사용자 문장이 아니다).

    `image_id`는 막힌 이미지(수집 단위 차단이면 None).
    """

    def __init__(
        self, reason: BlockReason, collection_id: uuid.UUID, image_id: uuid.UUID | None = None
    ) -> None:
        super().__init__(reason)
        self.reason: BlockReason = reason
        self.collection_id = collection_id
        self.image_id = image_id


@dataclass(frozen=True)
class AiImage:
    image_id: uuid.UUID
    position: int
    jpeg_bytes: bytes


@dataclass(frozen=True)
class _Planned:
    image_id: uuid.UUID
    position: int
    path: str
    sha256: str | None  # 가린 본만 DB 해시가 있다


def load_ai_inputs(
    conn: Conn,
    storage: Storage,
    collection_id: uuid.UUID,
    allowed_statuses: Collection[str] = DEFAULT_ALLOWED_STATUSES,
) -> list[AiImage]:
    """외부로 보낼 이미지(position 순). 차단이면 `AiInputBlocked`."""
    try:
        planned = _plan(conn, collection_id, allowed_statuses)
        return [_fetch(storage, collection_id, item) for item in planned]
    except AiInputBlocked as blocked:
        logger.warning(
            "ai_input_blocked collection_id=%s image_id=%s reason=%s",
            blocked.collection_id,
            blocked.image_id,
            blocked.reason,
        )
        raise


def _plan(
    conn: Conn, collection_id: uuid.UUID, allowed_statuses: Collection[str]
) -> list[_Planned]:
    summary = repository.get_summary(conn, collection_id)
    if summary is None:
        raise AiInputBlocked("collection_not_found", collection_id)
    if summary["status"] not in allowed_statuses:
        raise AiInputBlocked("collection_not_ready", collection_id)
    receipt = summary["collection_type"] == "RECEIPT"
    rows = repository.images(conn, collection_id)
    if not rows:
        raise AiInputBlocked("image_not_ready", collection_id)
    return [_choose(collection_id, row, receipt) for row in rows]


def _choose(collection_id: uuid.UUID, row: Row, receipt: bool) -> _Planned:
    image_id, position = row["id"], row["position"]
    assert isinstance(image_id, uuid.UUID) and isinstance(position, int)
    if row["status"] != "VERIFIED" or row["released_at"] is not None:
        raise AiInputBlocked("image_not_ready", collection_id, image_id)
    redacted, digest = row["redaction_path"], row["redaction_sha256"]
    if isinstance(redacted, str):
        if not isinstance(digest, str):
            raise AiInputBlocked("hash_mismatch", collection_id, image_id)
        expected = repository.redaction_path(collection_id, image_id, _uuid(row["redaction_id"]))
        path, prefix = redacted, f"redacted/{collection_id}/{image_id}/"
    elif receipt:
        raise AiInputBlocked("redaction_required", collection_id, image_id)
    else:
        display = row["display_path"]
        if not isinstance(display, str):
            raise AiInputBlocked("image_not_ready", collection_id, image_id)
        expected = repository.display_path(collection_id, image_id, _uuid(row["upload_id"]))
        path, prefix, digest = display, f"display/{collection_id}/{image_id}/", None
    # 원본은 절대 읽지 않는다: 허용 접두사이고 DB 규칙으로 만든 경로와 같아야 한다
    if path != expected or not path.startswith(prefix) or path.startswith("originals/"):
        raise AiInputBlocked("unexpected_path", collection_id, image_id)
    return _Planned(image_id, position, path, digest)


def _uuid(value: object) -> uuid.UUID:
    assert isinstance(value, uuid.UUID)
    return value


def _fetch(storage: Storage, collection_id: uuid.UUID, item: _Planned) -> AiImage:
    try:
        data = storage.download(item.path, images.MAX_BYTES)
    except (StorageUnavailable, TooLarge):
        raise AiInputBlocked("storage_unavailable", collection_id, item.image_id) from None
    if data is None:
        raise AiInputBlocked("object_missing", collection_id, item.image_id)
    if item.sha256 is not None and hashlib.sha256(data).hexdigest() != item.sha256:
        raise AiInputBlocked("hash_mismatch", collection_id, item.image_id)
    problem = redaction.check_jpeg(data)
    if problem is not None:
        raise AiInputBlocked(problem, collection_id, item.image_id)
    return AiImage(item.image_id, item.position, data)
