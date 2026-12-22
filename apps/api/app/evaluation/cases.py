"""평가 사례: 내보내기(export)·정답 형식(truth)·검사(check) (T20).

정답 `truth.json`의 필드는 추출 출력(`extraction/output.py`)의 문서·품목 필드와 같다. 모델 전용인
`evidence_images`·`uncertain_fields`는 없다. null = "사진에 없음 또는 읽을 수 없음". 값의 모양
(타입·길이)은 출력과 같은 규칙으로 엄격하게 본다(문자열 숫자 "4500" 등은 형식 오류). 손으로 쓰는
정답이라 품목의 `product_name`·`price_type`·`sale_price`만 키 필수이고 나머지는 생략하면 null이다.

내보낸 틀은 `"status": "draft"`다. 사용자가 다 채운 뒤 `"complete"`로 바꿔야 `check`·`run`이
받는다(미작성 틀을 정답으로 쓰지 않는다). 틀에는 mock 추출값·모델 출력을 넣지 않는다.

사례는 장부의 `export` 줄과 맞아야 쓸 수 있다(유형·권리·이미지 sha256, 이미지 1장). 손으로 만든
사례나 사진을 바꾼 사례는 거부한다.
권리: 영수증은 `own_receipt`, 전단지·가격표는 `store_permission`.
"""

import hashlib
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.db.connection import Conn
from app.evaluation import ledger as ledger_module
from app.evaluation.ledger import RIGHTS_BY_TYPE, CollectionType, Ledger, Rights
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
from app.modules.extraction.output import MAX_ITEMS, Count, Quantity, Text, Won
from app.modules.price.schemas import PriceType

RIGHTS: tuple[str, ...] = ("own_receipt", "store_permission")
# T12 조건: 가리기·추출을 마친 수집만(UPLOADED는 가린 본 변경이 막히지 않은 상태라 넘기지 않는다)
EXPORT_STATUSES: Collection[str] = frozenset({"PENDING_REVIEW"})
IMAGE_FILE = "image-1.jpg"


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
    images: list[CaseImage] = Field(min_length=1, max_length=1)  # 평가 사례는 1장


class TruthDocument(_Strict):
    """문서 필드는 키를 생략하면 null이다(모르는 키는 거부 — 오타를 잡는다)."""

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


# 오류 위치에 그대로 보여 줄 수 있는 이름(이 밖의 키는 "알 수 없는 키" — 키 이름도 원문일 수 있다)
KNOWN_NAMES = frozenset(
    {
        *Truth.model_fields,
        *CaseInfo.model_fields,
        *CaseImage.model_fields,
        *TruthDocument.model_fields,
        *TruthItem.model_fields,
    }
)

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
    image: AiImage

    @property
    def image_sha256(self) -> str:
        return self.info.images[0].sha256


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
    """관문(`load_ai_inputs`)이 돌려준 바이트를 그대로 사례로 저장하고 장부에 `export`를 남긴다.

    잠금 안에서 부른다. 기존 사례·이미 내보낸 이미지는 거부한다(덮어쓰지 않는다)."""
    if rights not in RIGHTS:
        raise EvalError("권리 표시는 own_receipt 또는 store_permission")
    final = workspace.case_dir(case_id)
    if final.exists():
        raise EvalError(f"이미 있는 사례다(덮어쓰지 않는다): {case_id}")
    temp = final.with_name(f".{case_id}.tmp")
    if temp.exists():
        raise EvalError(f"이전 내보내기의 임시 폴더가 남아 있다. 확인 후 지운다: {temp}")
    ledger = ledger_module.read_ledger(workspace)
    summary = collection_repository.get_summary(conn, collection_id)
    if summary is None:
        raise EvalError("수집이 없다")
    kind = summary["collection_type"]
    expected = RIGHTS_BY_TYPE.get(kind)
    if expected != rights:
        raise EvalError(f"{kind}는 권리 표시 {expected}만 받는다(SPEC 6절)")
    images = load_ai_inputs(conn, storage, collection_id, EXPORT_STATUSES)
    if len(images) != 1:
        raise EvalError(f"평가 사례는 이미지 1장만(이 수집은 {len(images)}장)")
    data = images[0].jpeg_bytes
    digest = sha256(data)
    for existing in ledger.exports.values():
        if existing.image_sha256 == digest:
            raise EvalError(f"이미 내보낸 이미지다(사례 {existing.case_id}). 다시 내보내지 않는다")
    info = CaseInfo.model_validate(
        {
            "case_id": case_id,
            "collection_type": kind,
            "rights": rights,
            "exported_at": ledger_module.now(),
            "images": [{"position": 1, "file": IMAGE_FILE, "sha256": digest}],
        }
    )
    # 장부 초기화 → 임시 폴더에 다 쓴 뒤 이름 바꾸기 → export 기록. 이름을 바꾼 뒤 기록 전에
    # 끊기면 장부에 없는 사례가 남는다(쓸 수 없다 — check가 알려 주고, 폴더를 지운 뒤 다시 내보낸다)
    ledger_module.ensure_initialized(workspace, ledger)
    make_dir(temp)
    write_new(temp / IMAGE_FILE, data)
    write_new(temp / "case.json", dump_json(info.model_dump()))
    write_new(temp / "truth.json", dump_json(truth_template()))
    temp.rename(final)
    fsync_dir(final.parent)
    ledger_module.append(
        workspace,
        ledger,
        {
            "type": "export",
            "case_id": case_id,
            "collection_type": kind,
            "rights": rights,
            "image_sha256": digest,
            "at": info.exported_at,
        },
    )
    return info


# ───────────────────────────── check ─────────────────────────────


def _location(loc: tuple[int | str, ...]) -> str:
    return ".".join(
        str(p) if isinstance(p, int) or p in KNOWN_NAMES else "<알 수 없는 키>" for p in loc
    )


def _problems(error: ValidationError) -> str:
    """오류 위치(알려진 필드명·숫자만)와 종류만. 입력 값·모르는 키 이름은 출력하지 않는다."""
    parts = sorted({f"{_location(e['loc'])}:{e['type']}" for e in error.errors()})
    return ", ".join(parts[:10]) + (" …" if len(parts) > 10 else "")


def load_case(workspace: Workspace, ledger: Ledger, case_id: str) -> Case:
    """사례를 읽고 장부의 export 기록·이미지 해시·권리·정답 형식·완성을 모두 확인한다."""
    folder = workspace.case_dir(case_id)
    if not folder.is_dir():
        raise EvalError(f"{case_id}: 사례가 없다")
    exported = ledger.exports.get(case_id)
    if exported is None:
        raise EvalError(f"{case_id}: 장부에 내보내기 기록이 없다(손으로 만들었거나 끊긴 내보내기)")
    try:
        info = CaseInfo.model_validate(read_json(folder / "case.json"))
    except (OSError, ValueError) as exc:
        detail = _problems(exc) if isinstance(exc, ValidationError) else "읽을 수 없음"
        raise EvalError(f"{case_id}: case.json 오류 ({detail})") from None
    meta = info.images[0]
    if (
        info.case_id != case_id
        or info.collection_type != exported.collection_type
        or info.rights != exported.rights
        or meta.sha256 != exported.image_sha256
        or (meta.position, meta.file) != (1, IMAGE_FILE)
    ):
        raise EvalError(f"{case_id}: case.json이 장부의 내보내기 기록과 다르다")
    if RIGHTS_BY_TYPE[info.collection_type] != info.rights:
        raise EvalError(f"{case_id}: 유형에 맞는 권리 표시가 아니다")
    try:
        data = (folder / IMAGE_FILE).read_bytes()
    except OSError:
        raise EvalError(f"{case_id}: 이미지 없음") from None
    if sha256(data) != exported.image_sha256:
        raise EvalError(f"{case_id}: 이미지 sha256이 장부와 다르다")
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
    return Case(info, truth, truth_bytes, AiImage(uuid.UUID(int=1), 1, data))


def check(workspace: Workspace, case_ids: list[str]) -> tuple[list[str], list[str]]:
    """(통과한 사례, 오류 문장). 오류 문장은 사례 ID·위치·종류만. 잠금 안에서 부른다."""
    ledger = ledger_module.read_ledger(workspace)
    passed: list[str] = []
    errors: list[str] = []
    for case_id in case_ids:
        try:
            load_case(workspace, ledger, case_id)
        except EvalError as exc:
            errors.append(str(exc))
        else:
            passed.append(case_id)
    return passed, errors
