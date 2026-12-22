"""수집 이미지 업로드·가리기 스키마 (T11·T12, docs/api/contract.md 5.5·5.6절)."""

import uuid
from datetime import datetime
from fractions import Fraction
from typing import Annotated, Any, Literal, cast

from pydantic import BaseModel, Field, StrictBool, ValidationInfo, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.core.fields import CreateModel, UtcTimestamp
from app.modules.collection.redaction import MAX_BOXES
from app.modules.price.schemas import IdempotencyKey

CollectionType = Literal["FLYER", "RECEIPT", "PRICE_TAG"]
# T13: UPLOADED → PROCESSING → PENDING_REVIEW | FAILED (contract 5.7.1)
# T16: PENDING_REVIEW → REJECTED(수집 반려, contract 5.12)
# T17: PENDING_REVIEW → COMPLETED(검수 완료, contract 5.13)
CollectionStatus = Literal[
    "UPLOADING",
    "UPLOADED",
    "CANCELLED",
    "PROCESSING",
    "PENDING_REVIEW",
    "FAILED",
    "REJECTED",
    "COMPLETED",
]
ImageStatus = Literal["PENDING", "VERIFIED"]
ImageFormat = Literal["JPEG", "PNG", "WEBP", "HEIC"]
Rejection = Literal[
    "file_too_large",
    "too_many_pixels",
    "unsupported_format",
    "animated",
    "undecodable",
    "duplicate_image",
]
Variant = Literal["display", "original", "redacted"]

MAX_IMAGES = 10


class CollectionCreate(CreateModel):
    collection_type: CollectionType = Field(description="전단지·영수증·가격표")
    store_id: uuid.UUID = Field(description="실효 활성 마트(마트·지역 모두 활성)")
    image_count: Annotated[int, Field(ge=1, le=MAX_IMAGES, strict=True)] = Field(
        description="이미지 수 1~10(전단지 여러 페이지를 한 수집으로)"
    )
    idempotency_key: IdempotencyKey


BOUND_LIMIT = Fraction("1.000000001")  # 1 + 1e-9, DB CHECK와 같은 값
Coordinate = Annotated[float, Field(strict=True, allow_inf_nan=False)]


class RedactionBox(CreateModel):
    """display(회전 적용) 기준 0~1 정규화 상자. 왼쪽 위가 원점."""

    x: Coordinate = Field(description="0 이상 1 미만, 폭 대비")
    y: Coordinate = Field(description="0 이상 1 미만, 높이 대비")
    width: Coordinate = Field(description="0 초과, x + width ≤ 1(1e-9 여유, 경계로 자름)")
    height: Coordinate = Field(description="0 초과, y + height ≤ 1(1e-9 여유, 경계로 자름)")

    @model_validator(mode="after")
    def _in_bounds(self) -> "RedactionBox":
        # DB CHECK와 같은 값으로 비교한다: 저장되는 JSON의 십진 표현(repr, json.dumps와 같음)을
        # 정확한 유리수(Fraction)로 더한다. double 합은 0.5 + 0.5000000010000001(리뷰 1차 S2-3),
        # Decimal 합은 기본 28자리 반올림으로 1e-30 + 1.000000001(재리뷰 1 S2-3)에서 API는 받고
        # DB(numeric, 정확한 합)는 거부하는 경계가 생겼다
        x, y, w, h = (Fraction(repr(v)) for v in (self.x, self.y, self.width, self.height))
        if not (
            0 <= x < 1
            and 0 <= y < 1
            and w > 0
            and h > 0
            and x + w <= BOUND_LIMIT
            and y + h <= BOUND_LIMIT
        ):
            raise PydanticCustomError("box_out_of_bounds", "상자가 이미지 범위(0~1)를 벗어났습니다")
        return self


class RedactionRequest(CreateModel):
    boxes: list[RedactionBox] = Field(
        max_length=MAX_BOXES, description="가릴 상자 0~50개(display 기준 0~1 좌표)"
    )
    no_pii_confirmed: StrictBool = Field(
        default=False,
        validate_default=True,  # 빠뜨려도(기본 false) 상자 0개면 422가 되게
        description=(
            "상자 0개일 때만 true: 개인정보가 없음을 관리자가 확인했다. 상자가 있으면 false"
        ),
    )
    base_redaction_id: uuid.UUID | None = Field(
        description=(
            "화면이 알고 있는 현재 가린 본 id(없으면 null). "
            "현재 값과 다르면 409 redaction_mismatch — 다른 화면의 결과를 덮어쓰지 않는다. "
            "자동 재시도 금지"
        )
    )

    @field_validator("no_pii_confirmed")
    @classmethod
    def _no_pii_matches_boxes(cls, value: bool, info: ValidationInfo) -> bool:
        boxes = info.data.get("boxes")
        if boxes is None:  # boxes 자체가 잘못됐다(그 오류만 보인다)
            return value
        if not boxes and not value:
            raise PydanticCustomError(
                "no_pii_not_confirmed", "상자가 없으면 개인정보 없음 확인이 필요합니다"
            )
        if boxes and value:
            raise PydanticCustomError(
                "no_pii_with_boxes", "상자가 있으면 개인정보 없음 확인을 할 수 없습니다"
            )
        return value


class Redaction(BaseModel):
    id: uuid.UUID = Field(description="가린 본 id. 다음 PUT·DELETE의 base_redaction_id")
    boxes: list[RedactionBox] = Field(description="요청한 상자 그대로(반올림 전)")
    no_pii_confirmed: bool
    redacted_at: UtcTimestamp
    redacted_by_name: str | None


class CollectionImage(BaseModel):
    id: uuid.UUID
    position: int = Field(description="1~10, 수집 안 순서")
    status: ImageStatus
    format: ImageFormat | None = Field(
        description="매직 바이트·디코드로 판별한 형식. 검증 전에는 null"
    )
    byte_size: int | None
    width: int | None = Field(description="회전(EXIF orientation) 적용 뒤 픽셀")
    height: int | None
    sha256: str | None = Field(description="원본 바이트의 sha256(소문자 16진수 64자)")
    verified_at: UtcTimestamp | None
    last_rejection: Rejection | None = Field(
        description="마지막 검증 거부의 type. 슬롯이 다시 PENDING이 된 이유"
    )
    redaction: Redaction | None = Field(description="가린 본(T12). 없으면 null")
    ai_ready: bool = Field(
        description=(
            "표시용: 영수증은 가린 본이 있음, 그 밖은 VERIFIED. "
            "실제 외부 전송 판정은 서버가 매번 한다"
        )
    )

    @model_validator(mode="before")
    @classmethod
    def _nest_redaction(cls, data: Any) -> Any:
        """DB 행(평평한 redaction_* 열)을 `redaction` 객체로 묶는다."""
        if not isinstance(data, dict) or "redaction" in data or "redaction_id" not in data:
            return cast(Any, data)
        row = cast(dict[str, Any], data)
        redaction = None
        if row["redaction_id"] is not None:
            redaction = {
                "id": row["redaction_id"],
                "boxes": row["redaction_boxes"],
                "no_pii_confirmed": row["redaction_no_pii"],
                "redacted_at": row["redacted_at"],
                "redacted_by_name": row.get("redacted_by_name"),
            }
        return {**row, "redaction": redaction}


class CollectionSummary(BaseModel):
    id: uuid.UUID
    collection_type: CollectionType
    store_id: uuid.UUID
    store_name: str
    status: CollectionStatus
    image_count: int
    verified_count: int
    created_by_name: str | None
    created_at: UtcTimestamp
    updated_at: UtcTimestamp
    uploaded_at: UtcTimestamp | None
    cancelled_at: UtcTimestamp | None
    review_completed_at: UtcTimestamp | None = Field(
        description="검수가 끝난 시각: COMPLETED 완료 또는 REJECTED 반려(T17). 그 전에는 null"
    )
    originals_delete_after: UtcTimestamp | None = Field(
        description="원본·보기용 파생본 삭제 기한 = review_completed_at + 30일(T14·T17)"
    )
    redaction_required: bool = Field(description="영수증이면 true: 가림 완료 전 AI 전송 차단(T12)")
    ai_ready: bool = Field(
        description="표시용: UPLOADED이고 모든 이미지가 ai_ready. 실제 판정은 서버가 매번 한다"
    )


class Collection(CollectionSummary):
    images: list[CollectionImage]


class CancelledCollection(Collection):
    objects_deleted: bool = Field(
        description=(
            "이번 요청에서 Storage 객체 삭제까지 끝났는지. "
            "false면 취소는 됐고 객체는 나중에 정리된다(T14). 다시 취소하면 다시 지운다"
        )
    )


class CleanupResult(BaseModel):
    """저장소 정리 한 번의 결과(T14b, contract 5.9). 개수만 — 경로·id는 싣지 않는다."""

    expired_collections: int = Field(
        description=(
            "이번 실행에서 만료한 수집 수"
            "(UPLOADING 24시간 초과 → 취소 + PROCESSING 10분 초과 → 실패)"
        )
    )
    deleted_objects: int = Field(
        description="이번 실행이 실제로 지운 객체 수(이미 없던 객체는 세지 않는다)"
    )
    failed_objects: int = Field(
        description="삭제를 확인하지 못한 객체 수(Storage 장애). 다시 실행하면 다시 시도한다"
    )
    has_more: bool = Field(
        description=(
            "실행당 한도(객체 500개)에 걸렸거나 목록을 끝까지 보지 못해 "
            "남은 일이 있을 수 있음. 다시 실행하면 이어서 한다"
        )
    )


class UploadTarget(BaseModel):
    image_id: uuid.UUID
    position: int
    attempt_id: uuid.UUID = Field(
        description=(
            "이 안내가 가리키는 업로드 시도. 이 URL로 올린 파일을 검증할 때 verify에, 다른 파일로 "
            "바꿀 때 upload-url replace에 그대로 보낸다. uploaded=true여도 그 시도의 값"
        )
    )
    uploaded: bool = Field(
        description=(
            "true면 이 슬롯에 원본이 이미 올라가 있다(PUT 뒤 verify 전에 끊긴 경우). "
            "URL 없이 verify를 부르거나, 다른 파일로 바꾸려면 upload-url에 replace=true"
        )
    )
    upload_url: str | None = Field(
        description=(
            "Supabase Storage 서명 업로드 URL. 파일 바이트를 그대로 PUT. 로그에 남기지 않는다. "
            "uploaded=true면 null"
        )
    )
    expires_at: datetime | None = Field(
        description="참고값: 발급 시각 + 2시간(Storage 설정). uploaded=true면 null"
    )


class UploadUrlRequest(CreateModel):
    replace: StrictBool = Field(
        default=False,
        description=(
            "true면 이 슬롯의 업로드 시도를 새로 만들고(옛 원본 삭제) 새 경로의 URL을 준다. "
            "이미 올라간 파일을 다른 파일로 바꿀 때 쓴다. attempt_id 필수"
        ),
    )
    attempt_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "replace=true일 때 필수: 바꾸려는(지금 알고 있는) 시도. 현재 시도가 아니면 409 "
            "attempt_mismatch이고 URL을 주지 않는다"
        ),
    )

    @model_validator(mode="after")
    def _replace_needs_attempt(self) -> "UploadUrlRequest":
        if self.replace and self.attempt_id is None:
            raise ValueError("replace=true에는 attempt_id가 필요합니다")
        return self


class VerifyRequest(CreateModel):
    attempt_id: uuid.UUID = Field(
        description=(
            "검증할 업로드 시도(UploadTarget.attempt_id). 현재 시도가 아니면 409(attempt_mismatch "
            "또는 그 시도의 거부) — 다른 파일을 확정하지 않는다"
        )
    )


class CollectionCreated(BaseModel):
    collection: Collection
    uploads: list[UploadTarget] = Field(
        description=(
            "PENDING 슬롯의 업로드 URL(같은 키 재요청이면 새로 발급). 업로드 중이 아니면 빈 목록"
        )
    )
