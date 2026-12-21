"""수집 이미지 업로드·가리기 API (T11·T12, docs/api/contract.md 5.5·5.6절).

관리자 전용: /api/v1/admin/collections.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from app.core.errors import BAD_CURSOR, NOT_FOUND, error_responses
from app.core.pagination import CursorPage, PageParams, page_params
from app.db.connection import AutocommitDB
from app.modules.admin.actor import CurrentAdmin, admin_id
from app.modules.collection import cleanup, service
from app.modules.collection.schemas import (
    CancelledCollection,
    CleanupResult,
    Collection,
    CollectionCreate,
    CollectionCreated,
    CollectionImage,
    CollectionStatus,
    CollectionSummary,
    CollectionType,
    RedactionRequest,
    UploadTarget,
    UploadUrlRequest,
    Variant,
    VerifyRequest,
)
from app.modules.collection.storage import (
    CleanupStorageDep,
    ObjectStream,
    StorageDep,
    StorageUnavailable,
    storage_unavailable,
)
from app.modules.extraction import service as extraction_service

public_router = APIRouter()
admin_router = APIRouter(prefix="/collections", tags=["admin-collections"])

STORAGE_503 = "Storage를 사용할 수 없음 (STORAGE_UNAVAILABLE)"
RETRY = "동시 요청 충돌, 잠시 후 다시 (CONFLICT retry)"
NOT_UPLOADING = "업로드 중인 수집이 아님 (CONFLICT not_uploading)"

# 바이트 응답 공통 헤더(contract 5.5.2절 "바이트 응답")
CONTENT_HEADERS = {
    "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; sandbox",
    "Cross-Origin-Resource-Policy": "same-origin",
}


class ObjectResponse(StreamingResponse):
    """Storage 스트림을 응답이 어떻게 끝나든(정상·클라이언트 끊김·전송 오류) 닫는다.

    StreamingResponse의 background는 전송 오류 때 실행되지 않고, 청크 이터레이터의 finally는
    이터레이터가 끝나야 실행된다(T11 리뷰 S2-2). 그래서 응답 호출 전체를 finally로 감싼다.
    """

    def __init__(self, stream: ObjectStream, media_type: str, headers: dict[str, str]) -> None:
        super().__init__(stream.chunks(), media_type=media_type, headers=headers)
        self._stream = stream

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._stream.close()


def _created(result: dict[str, object], uploads: list[service.Upload]) -> CollectionCreated:
    return CollectionCreated(
        collection=Collection.model_validate(result),
        uploads=[UploadTarget.model_validate(u, from_attributes=True) for u in uploads],
    )


@admin_router.get(
    "",
    response_model=CursorPage[CollectionSummary],
    summary="수집 목록(관리자)",
    responses=error_responses({400: BAD_CURSOR}),
)
def admin_list_collections(
    db: AutocommitDB,
    paging: Annotated[PageParams, Depends(page_params)],
    collection_type: Annotated[CollectionType | None, Query(description="수집 유형")] = None,
    store_id: Annotated[uuid.UUID | None, Query(description="마트 id")] = None,
    status_: Annotated[CollectionStatus | None, Query(alias="status", description="상태")] = None,
) -> CursorPage[CollectionSummary]:
    rows, next_cursor = service.list_admin(
        db, collection_type, store_id, status_, paging.cursor, paging.limit
    )
    return CursorPage(
        items=[CollectionSummary.model_validate(r) for r in rows], next_cursor=next_cursor
    )


@admin_router.get(
    "/{collection_id}",
    response_model=Collection,
    summary="수집 상세(관리자)",
    responses=error_responses({404: NOT_FOUND}),
)
def admin_get_collection(db: AutocommitDB, collection_id: uuid.UUID) -> Collection:
    # 처리 중 10분 초과면 이 조회에서 만료를 반영한다(T14a, contract 5.8.3)
    extraction_service.expire_stale(db, collection_id)
    return Collection.model_validate(service.detail(db, collection_id))


@admin_router.post(
    "",
    response_model=CollectionCreated,
    status_code=status.HTTP_201_CREATED,
    summary="수집 생성 + 이미지 슬롯별 서명 업로드 URL",
    responses={
        200: {"model": CollectionCreated, "description": "같은 키·같은 본문 재요청(같은 수집)"},
        **error_responses(
            {409: "같은 키·다른 본문 (idempotency_mismatch), " + RETRY, 503: STORAGE_503}
        ),
    },
)
def admin_create_collection(
    db: AutocommitDB,
    storage: StorageDep,
    admin: CurrentAdmin,
    body: CollectionCreate,
    response: Response,
) -> CollectionCreated:
    result, uploads, created = service.create(db, storage, body, admin_id(db, admin))
    if not created:
        response.status_code = status.HTTP_200_OK
    return _created(result, uploads)


@admin_router.post(
    "/{collection_id}/images/{image_id}/upload-url",
    response_model=UploadTarget,
    summary="이미지 슬롯의 서명 업로드 URL 다시 받기(이미 올라갔으면 uploaded=true)",
    responses=error_responses(
        {
            404: NOT_FOUND,
            409: NOT_UPLOADING
            + ", 이미 검증됨 (already_verified), replace의 시도가 현재가 아님 (attempt_mismatch)",
            503: STORAGE_503,
        }
    ),
)
def admin_collection_upload_url(
    db: AutocommitDB,
    storage: StorageDep,
    collection_id: uuid.UUID,
    image_id: uuid.UUID,
    body: UploadUrlRequest | None = None,
) -> UploadTarget:
    request = body or UploadUrlRequest()
    upload = service.upload_url(
        db, storage, collection_id, image_id, request.replace, request.attempt_id
    )
    return UploadTarget.model_validate(upload, from_attributes=True)


@admin_router.post(
    "/{collection_id}/images/{image_id}/verify",
    response_model=CollectionImage,
    summary="올린 이미지 검증·보기용 파생본 생성",
    responses=error_responses(
        {
            404: NOT_FOUND,
            409: NOT_UPLOADING
            + ", 파일 없음 (not_uploaded), 같은 이미지 (duplicate_image), "
            + "요청한 시도가 현재가 아님 (attempt_mismatch), "
            + RETRY,
            413: "15MiB 초과·픽셀 수 초과 (file_too_large, too_many_pixels)",
            415: "허용 밖 형식·움직이는 이미지 (unsupported_format, animated)",
            422: "디코드 실패 (undecodable)",
            503: STORAGE_503 + ", 검증 차례 대기 시간 초과 (VERIFY_BUSY, Retry-After)",
        }
    ),
)
def admin_verify_collection_image(
    db: AutocommitDB,
    storage: StorageDep,
    collection_id: uuid.UUID,
    image_id: uuid.UUID,
    body: VerifyRequest,
) -> CollectionImage:
    return CollectionImage.model_validate(
        service.verify(db, storage, collection_id, image_id, body.attempt_id)
    )


@admin_router.post(
    "/{collection_id}/finalize",
    response_model=Collection,
    summary="업로드 확정(모든 이미지 검증 뒤)",
    responses=error_responses(
        {
            404: NOT_FOUND,
            409: NOT_UPLOADING + ", 검증 안 된 이미지 (images_not_verified), " + RETRY,
        }
    ),
)
def admin_finalize_collection(db: AutocommitDB, collection_id: uuid.UUID) -> Collection:
    return Collection.model_validate(service.finalize(db, collection_id))


@admin_router.post(
    "/cleanup",
    response_model=CleanupResult,
    summary="저장소 정리 실행(만료·취소·고아·보관 기한, 수동, T14b)",
    responses=error_responses(
        {
            409: RETRY,
            503: (
                "Storage 설정 없음 (STORAGE_UNAVAILABLE). "
                "객체 목록·삭제 실패는 200(failed_objects·has_more)"
            ),
        }
    ),
)
def admin_cleanup_collections(
    db: AutocommitDB,
    storage: CleanupStorageDep,
    only: Annotated[list[uuid.UUID] | None, Depends(cleanup.scope)],
) -> CleanupResult:
    """여러 번 불러도 같은 최종 상태로 수렴한다. `has_more`면 다시 부르면 이어서 한다."""
    return CleanupResult.model_validate(vars(cleanup.run(db, storage, only)))


@admin_router.post(
    "/{collection_id}/cancel",
    response_model=CancelledCollection,
    summary="업로드 중인 수집 취소(객체 삭제)",
    responses=error_responses(
        {
            404: NOT_FOUND,
            409: NOT_UPLOADING + ", " + RETRY,
            503: "Storage 설정 없음 (STORAGE_UNAVAILABLE). 객체 삭제 실패는 200(취소 유지)",
        }
    ),
)
def admin_cancel_collection(
    db: AutocommitDB, storage: StorageDep, admin: CurrentAdmin, collection_id: uuid.UUID
) -> CancelledCollection:
    return CancelledCollection.model_validate(
        service.cancel(db, storage, collection_id, admin_id(db, admin))
    )


_IMAGE_TYPES: dict[str, Any] = {
    t: {"schema": {"type": "string", "format": "binary"}}
    for t in ("image/jpeg", "image/png", "image/webp", "image/heic")
}


@admin_router.get(
    "/{collection_id}/images/{image_id}/content",
    summary="이미지 바이트(보기용 JPEG·가린 본 JPEG 또는 원본 첨부)",
    response_class=StreamingResponse,
    responses={
        200: {"content": _IMAGE_TYPES, "description": "이미지 바이트"},
        **error_responses(
            {
                404: NOT_FOUND + " · 취소된 수집 · 객체 없음",
                409: "검증 전 이미지 (not_verified), 가린 본 없음 (not_redacted)",
                410: "보관 기한이 지나 삭제가 확인된 변형 (GONE retention_deleted, T14b)",
                503: STORAGE_503,
            }
        ),
    },
)
def admin_collection_image_content(
    db: AutocommitDB,
    storage: StorageDep,
    collection_id: uuid.UUID,
    image_id: uuid.UUID,
    variant: Annotated[
        Variant,
        Query(
            description=(
                "display: 보기용 JPEG(메타데이터 없음) · original: 원본 첨부 · "
                "redacted: 가린 본 JPEG(T12)"
            )
        ),
    ] = "display",
) -> StreamingResponse:
    found = service.content(db, collection_id, image_id, variant)
    try:
        stream = storage.open(found.path)
    except StorageUnavailable:
        raise storage_unavailable() from None
    if stream is None:
        service.logger.warning("collection_object_missing variant=%s", variant)
        raise service.not_found()
    headers = dict(CONTENT_HEADERS)
    if found.filename is None:
        headers["Content-Disposition"] = "inline"
    else:
        # 원본은 받은 그대로라 EXIF·GPS(촬영 위치)가 들어 있을 수 있다(2026-12-14 사용자 결정)
        headers["Content-Disposition"] = f'attachment; filename="{found.filename}"'
    return ObjectResponse(stream, found.content_type, headers)


REDACT_409 = (
    "다른 화면이 가림을 바꿈 (redaction_mismatch), "
    "업로드를 마친 수집의 검증된 이미지가 아님 (not_redactable), " + RETRY
)


@admin_router.put(
    "/{collection_id}/images/{image_id}/redaction",
    response_model=CollectionImage,
    summary="이미지 가리기(검은 상자로 가린 본 만들기, T12)",
    responses=error_responses(
        {
            404: NOT_FOUND,
            409: REDACT_409,
            503: STORAGE_503 + ", 이미지 처리 차례 대기 시간 초과 (VERIFY_BUSY, Retry-After)",
        }
    ),
)
def admin_redact_collection_image(
    db: AutocommitDB,
    storage: StorageDep,
    admin: CurrentAdmin,
    collection_id: uuid.UUID,
    image_id: uuid.UUID,
    body: RedactionRequest,
) -> CollectionImage:
    return CollectionImage.model_validate(
        service.redact(db, storage, collection_id, image_id, body, admin_id(db, admin))
    )


@admin_router.delete(
    "/{collection_id}/images/{image_id}/redaction",
    response_model=CollectionImage,
    summary="가린 본 해제(영수증은 다시 AI 전송 차단, T12)",
    responses=error_responses({404: NOT_FOUND, 409: REDACT_409, 503: STORAGE_503}),
)
def admin_unredact_collection_image(
    db: AutocommitDB,
    storage: StorageDep,
    collection_id: uuid.UUID,
    image_id: uuid.UUID,
    base_redaction_id: Annotated[
        uuid.UUID, Query(description="화면이 알고 있는 현재 가린 본 id. 다르면 409")
    ],
) -> CollectionImage:
    return CollectionImage.model_validate(
        service.unredact(db, storage, collection_id, image_id, base_redaction_id)
    )
