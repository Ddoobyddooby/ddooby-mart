"""참고 시세 API (T18, docs/api/contract.md 5.11절). 관리자 전용(공개 조회·상품 연결은 T27).

/api/v1/admin/sources/{kamis|kca}/sync, /sources/sync-logs, /sources/status(T19),
/reference-items(·/{id}/prices).
공공 값(참가격·KAMIS)은 지역 실판매가와 섞지 않는다(BR-010): 별도 표·별도 경로다.
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from app.core.config import Settings, get_settings
from app.core.errors import BAD_CURSOR, NOT_FOUND, error_responses, register_error_codes
from app.core.pagination import CursorPage, PageParams, page_params
from app.db.connection import DB, ConnectorDep
from app.modules.admin.actor import CurrentAdmin
from app.modules.reference import service
from app.modules.reference.kamis import KamisSource
from app.modules.reference.kca import KcaSource
from app.modules.reference.provider import MockSource, ReferenceSource, Source
from app.modules.reference.schemas import (
    Origin,
    ReferenceItem,
    ReferencePrice,
    SourcePath,
    SourceStatusList,
    SyncLog,
    SyncRequest,
)

logger = logging.getLogger(__name__)

register_error_codes("REFERENCE_UNAVAILABLE")

public_router = APIRouter()
admin_router = APIRouter()
sources_router = APIRouter(prefix="/sources", tags=["admin-reference"])
items_router = APIRouter(prefix="/reference-items", tags=["admin-reference"])


def get_origin(settings: Annotated[Settings, Depends(get_settings)]) -> Origin:
    """읽기는 설정이 mock일 때만 mock 자료를, 그 밖(꺼짐 포함)은 live 자료를 본다(자료 격리)."""
    return "mock" if settings.reference_provider == "mock" else "live"


def get_registry(settings: Annotated[Settings, Depends(get_settings)]) -> service.Registry:
    """기본(`disabled`)은 출처 없음 → 수집은 503 REFERENCE_UNAVAILABLE(외부 호출 0회).

    mock은 `REFERENCE_PROVIDER=mock`을 명시할 때만(설정을 빠뜨려도 운영에 가짜 값이 생기지 않는다).
    live는 출처별 키가 있을 때만 그 출처를 켠다. 없는 출처는 mock으로 대신하지 않는다.
    """
    sources: dict[Source, ReferenceSource] = {}
    if settings.reference_provider == "mock":
        sources = {"KAMIS": MockSource("KAMIS"), "KCA": MockSource("KCA")}
    elif settings.reference_provider == "live":
        if settings.kamis_api_key is not None and settings.kamis_api_id is not None:
            sources["KAMIS"] = KamisSource(
                settings.kamis_api_key.get_secret_value(), settings.kamis_api_id.get_secret_value()
            )
        if settings.kca_api_key is not None:
            sources["KCA"] = KcaSource(settings.kca_api_key.get_secret_value())
    return service.Registry(get_origin(settings), sources)


RegistryDep = Annotated[service.Registry, Depends(get_registry)]
OriginDep = Annotated[Origin, Depends(get_origin)]

SYNC_409 = "같은 출처의 수집이 진행 중 (sync_in_progress), 동시 요청 충돌 (retry)"
SYNC_503 = "수집이 꺼져 있거나 이 출처의 설정(키)이 없음 (REFERENCE_UNAVAILABLE), DB 장애"


@sources_router.post(
    "/{source}/sync",
    response_model=SyncLog,
    summary="참고 시세 수동 수집(관리자, T18)",
    responses=error_responses({409: SYNC_409, 503: SYNC_503}),
)
def admin_sync_source(
    connect: ConnectorDep,
    registry: RegistryDep,
    admin: CurrentAdmin,
    source: Annotated[SourcePath, Path(description="출처: kamis | kca")],
    body: SyncRequest | None = None,
) -> SyncLog:
    row = service.sync(connect, registry, admin, service.SOURCES[source], body or SyncRequest())
    return SyncLog.model_validate(row)


@sources_router.get(
    "/status",
    response_model=SourceStatusList,
    summary="공공 수집 상태(출처별 마지막 성공·시도, 관리자, T19)",
)
def admin_source_status(db: DB, registry: RegistryDep) -> SourceStatusList:
    return SourceStatusList.model_validate({"items": service.status(db, registry)})


@sources_router.get(
    "/sync-logs",
    response_model=CursorPage[SyncLog],
    summary="수집 기록 목록(관리자, 최신순)",
    responses=error_responses({400: BAD_CURSOR}),
)
def admin_list_sync_logs(
    db: DB,
    paging: Annotated[PageParams, Depends(page_params)],
    source: Annotated[SourcePath | None, Query(description="출처")] = None,
) -> CursorPage[SyncLog]:
    rows, next_cursor = service.list_logs(
        db, service.SOURCES[source] if source else None, paging.cursor, paging.limit
    )
    return CursorPage(items=[SyncLog.model_validate(r) for r in rows], next_cursor=next_cursor)


@items_router.get(
    "",
    response_model=CursorPage[ReferenceItem],
    summary="참고 품목 목록(관리자)",
    responses=error_responses({400: BAD_CURSOR}),
)
def admin_list_reference_items(
    db: DB,
    origin: OriginDep,
    paging: Annotated[PageParams, Depends(page_params)],
    source: Annotated[SourcePath | None, Query(description="출처")] = None,
    q: Annotated[str | None, Query(max_length=100, description="이름 부분 일치")] = None,
) -> CursorPage[ReferenceItem]:
    rows, next_cursor = service.list_items(
        db, origin, service.SOURCES[source] if source else None, q, paging.cursor, paging.limit
    )
    return CursorPage(
        items=[ReferenceItem.model_validate(r) for r in rows], next_cursor=next_cursor
    )


@items_router.get(
    "/{item_id}/prices",
    response_model=CursorPage[ReferencePrice],
    summary="참고 품목의 기준일별 가격(관리자, 기준일 최신순)",
    responses=error_responses({400: BAD_CURSOR, 404: NOT_FOUND}),
)
def admin_list_reference_prices(
    db: DB,
    origin: OriginDep,
    paging: Annotated[PageParams, Depends(page_params)],
    item_id: uuid.UUID,
) -> CursorPage[ReferencePrice]:
    rows, next_cursor = service.list_prices(db, origin, item_id, paging.cursor, paging.limit)
    return CursorPage(
        items=[ReferencePrice.model_validate(r) for r in rows], next_cursor=next_cursor
    )


admin_router.include_router(sources_router)
admin_router.include_router(items_router)
