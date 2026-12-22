"""평가 사례: 내보내기(export)·정답 형식(truth)·검사(check) (T20).

정답 `truth.json`의 필드는 추출 출력(`extraction/output.py`)의 문서·품목 필드와 같다. 모델 전용인
`evidence_images`·`uncertain_fields`는 없다. null = "사진에 없음 또는 읽을 수 없음". 값의 모양
(타입·길이)은 출력과 같은 규칙으로 엄격하게 본다(문자열 숫자 "4500" 등은 형식 오류).

내보낸 틀은 `"status": "draft"`다. 사용자가 다 채운 뒤 `"complete"`로 바꿔야 `check`·`run`이
받는다(미작성 틀을 정답으로 쓰지 않는다). 틀에는 mock 추출값·모델 출력을 넣지 않는다.
"""

import hashlib
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.db.connection import Conn
from app.evaluation.workspace import (
    EvalError,
    Workspace,
    dump_json,
    fsync_dir,
    make_dir,
    read_json,
    write_new,
)
from app.modules.collection import repository as collection_repository
from app.modules.collection.ai_input import AiImage, load_ai_inputs
from app.modules.collection.storage import Storage
from app.modules.extraction.output import (
    MAX_IMAGES,
    MAX_ITEMS,
    Count,
    Quantity,
    Text,
    Won,
)
from app.modules.price.schemas import PriceType

Rights = Literal["own_receipt", "store_permission"]
RIGHTS: tuple[str, ...] = ("own_receipt", "store_permission")
CollectionType = Literal["RECEIPT", "FLYER", "PRICE_TAG"]
# T12 조건: 가리기·추출을 마친 수집만(UPLOADED는 가린 본 변경이 막히지 않은 상태라 넘기지 않는다)
EXPORT_STATUSES: Collection[str] = frozenset({"PENDING_REVIEW"})


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class CaseImage(_Strict):
    position: int
    file: str
    sha256: str


class CaseInfo(_Strict):
    case_id: str
    collection_type: CollectionType
    rights: Rights
    exported_at: str
    images: list[CaseImage] = Field(min_length=1, max_length=MAX_IMAGES)


class TruthDocument(_Strict):
    """손으로 쓰는 정답이라 문서 필드는 키를 생략하면 null이다(모르는 키는 거부 — 오타를 잡는다)."""

    store_name: Text | None = None
    observed_at: Text | None = None
    promotion_start: Text | None = None
    promotion_end: Text | None = None


class TruthItem(_Strict):
    """`product_name`·`price_type`·`sale_price`는 키 필수(값 null은 허용). 나머지는 생략 = null."""

    product_name: Text | None
    brand: Text | None = None
    quantity: Quantity | None = None
    quantity_unit: Text | None = None
    pack_count: Count | None = None
    barcode: Text | None = None
    price_type: PriceType | None
    sale_price: Won | None
    regular_price: Won | None = None
    buy_count: Count | None = None
    free_count: Count | None = None
    bundle_quantity: Count | None = None
    condition_description: Text | None = None


class Truth(_Strict):
    status: Literal["draft", "complete"]
    document: TruthDocument = Field(default_factory=TruthDocument)
    items: list[TruthItem] = Field(max_length=MAX_ITEMS)


EMPTY_DOCUMENT = {
    "store_name": None,
    "observed_at": None,
    "promotion_start": None,
    "promotion_end": None,
}


def truth_template() -> dict[str, object]:
    return {"status": "draft", "document": dict(EMPTY_DOCUMENT), "items": []}


@dataclass(frozen=True)
class Case:
    info: CaseInfo
    truth: Truth
    truth_bytes: bytes
    images: list[AiImage]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ───────────────────────────── export ─────────────────────────────


def export(
    workspace: Workspace,
    conn: Conn,
    storage: Storage,
    collection_id: uuid.UUID,
    case_id: str,
    rights: str,
) -> CaseInfo:
    """관문(`load_ai_inputs`)이 돌려준 바이트를 그대로 사례로 저장한다.

    기존 사례는 덮어쓰지 않는다."""
    if rights not in RIGHTS:
        raise EvalError("권리 표시는 own_receipt 또는 store_permission")
    final = workspace.case_dir(case_id)
    if final.exists():
        raise EvalError(f"이미 있는 사례다(덮어쓰지 않는다): {case_id}")
    summary = collection_repository.get_summary(conn, collection_id)
    if summary is None:
        raise EvalError("수집이 없다")
    images = load_ai_inputs(conn, storage, collection_id, EXPORT_STATUSES)
    info = CaseInfo(
        case_id=case_id,
        collection_type=summary["collection_type"],
        rights=rights,  # pyright: ignore[reportArgumentType] — 위에서 확인
        exported_at=datetime.now(UTC).isoformat(timespec="seconds"),
        images=[
            CaseImage(
                position=image.position,
                file=f"image-{image.position}.jpg",
                sha256=sha256(image.jpeg_bytes),
            )
            for image in images
        ],
    )
    # 임시 폴더에 다 쓴 뒤 이름을 바꾼다(반쯤 만든 사례가 남지 않게)
    make_dir(final.parent)
    temp = final.with_name(f".{case_id}.tmp")
    if temp.exists():
        raise EvalError(f"이전 내보내기의 임시 폴더가 남아 있다. 확인 후 지운다: {temp}")
    make_dir(temp)
    for image, meta in zip(images, info.images, strict=True):
        write_new(temp / meta.file, image.jpeg_bytes)
    write_new(temp / "case.json", dump_json(info.model_dump()))
    write_new(temp / "truth.json", dump_json(truth_template()))
    fsync_dir(temp)
    temp.rename(final)
    fsync_dir(final.parent)
    return info


# ───────────────────────────── check ─────────────────────────────


def _problems(error: ValidationError) -> str:
    """오류 위치와 종류만(입력 값을 출력하지 않는다)."""
    parts = sorted({f"{'.'.join(str(p) for p in e['loc'])}:{e['type']}" for e in error.errors()})
    return ", ".join(parts[:10]) + (" …" if len(parts) > 10 else "")


def load_case(workspace: Workspace, case_id: str) -> Case:
    """사례를 읽고 형식·완성·이미지 해시를 모두 확인한다. 하나라도 틀리면 EvalError."""
    folder = workspace.case_dir(case_id)
    if not folder.is_dir():
        raise EvalError(f"{case_id}: 사례가 없다")
    try:
        info = CaseInfo.model_validate(read_json(folder / "case.json"))
    except (OSError, ValueError) as exc:
        detail = _problems(exc) if isinstance(exc, ValidationError) else "읽을 수 없음"
        raise EvalError(f"{case_id}: case.json 오류 ({detail})") from None
    if info.case_id != case_id:
        raise EvalError(f"{case_id}: case.json의 사례 ID가 폴더와 다르다")
    if info.rights not in RIGHTS:
        raise EvalError(f"{case_id}: 권리 표시가 없다")
    positions = [image.position for image in info.images]
    if positions != list(range(1, len(positions) + 1)):
        raise EvalError(f"{case_id}: 이미지 번호가 1부터 연속이 아니다")
    images: list[AiImage] = []
    for meta in info.images:
        if meta.file != f"image-{meta.position}.jpg":
            raise EvalError(f"{case_id}: 이미지 파일 이름이 다르다")
        try:
            data = (folder / meta.file).read_bytes()
        except OSError:
            raise EvalError(f"{case_id}: 이미지 {meta.position} 없음") from None
        if sha256(data) != meta.sha256:
            raise EvalError(f"{case_id}: 이미지 {meta.position} sha256 불일치")
        images.append(AiImage(uuid.UUID(int=meta.position), meta.position, data))
    try:
        truth_bytes = (folder / "truth.json").read_bytes()
        truth = Truth.model_validate_json(truth_bytes)
    except OSError:
        raise EvalError(f"{case_id}: truth.json 없음") from None
    except ValidationError as exc:
        raise EvalError(f"{case_id}: truth.json 형식 오류 ({_problems(exc)})") from None
    if truth.status != "complete":
        raise EvalError(f'{case_id}: 정답 미완성(다 채운 뒤 "status": "complete")')
    if not truth.items:
        raise EvalError(f"{case_id}: 완성 표시인데 품목이 없다")
    return Case(info, truth, truth_bytes, images)


def check(workspace: Workspace, case_ids: list[str]) -> tuple[list[str], list[str]]:
    """(통과한 사례, 오류 문장). 오류 문장은 사례 ID·위치·종류만."""
    passed: list[str] = []
    errors: list[str] = []
    for case_id in case_ids:
        try:
            load_case(workspace, case_id)
        except EvalError as exc:
            errors.append(str(exc))
        else:
            passed.append(case_id)
    return passed, errors
