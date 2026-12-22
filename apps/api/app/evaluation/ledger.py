"""평가 장부: 기준 기록과 결과 대조 (T20).

`ledger.jsonl`이 평가의 기준 기록이다(추가만). 줄 종류:

    init     첫 줄. 최초 export 때 만든다
    export   사례·유형·권리·이미지 sha256. 관문(`load_ai_inputs`)이 준 바이트의 해시다
    reserve  호출 예약(call_id·사례·모델·이미지 sha256·유형·최대 예상액).
             이 줄이 디스크에 있어야 보낸다
    settle   정산(실제 비용 `usage`, 또는 최대액 `max` — `max`면 예약액과 같아야 한다)
    release  확실히 보내지 않은 호출의 예약 해제

규칙
- 사례·결과가 있는데 장부가 없거나 비었거나 `init`이 없으면 **이력 유실**로 보고
  전송·채점을 거부한다
- 이미 내보낸 이미지(sha256)는 다른 사례 이름으로도 다시 내보내지 못한다. 평가 사례는 이미지 1장
- 중복 판정은 사례 이름이 아니라 **이미지 sha256 + 모델**이다
  (해제되지 않은 호출이 있으면 다시 안 보냄)
- 해제되지 않은 호출과 결과 파일(`runs/<모델>/<사례>.json`)은 call_id·사례·모델·이미지·유형·금액까지
  1:1이어야 한다. 어긋나면(유실·복사·변조) 전송과 채점을 모두 거부하고 사례를 알려 준다
- 해제된 호출에 남은 `unknown` 결과 파일은 정리한다(중간에 끊겨도 다시 보낼 수 있게)

막는 것은 실수·중단·파일 유실이다. 사용자가 장부와 사례를 **함께** 고의로 위조하는 경우는
막지 않는다
(본인 PC에서 한 사람이 쓰는 도구, claude-main 결정).
"""

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, ValidationError

from app.evaluation.workspace import (
    CASE_ID,
    MODEL_NAME,
    EvalError,
    Workspace,
    append_line,
    read_json,
    safe_name,
)
from app.modules.extraction.provider import FailureReason

CollectionType = Literal["RECEIPT", "FLYER", "PRICE_TAG"]
Rights = Literal["own_receipt", "store_permission"]
# SPEC 6절: 영수증은 본인 것만, 전단지·가격표는 마트 허락을 받은 것만
RIGHTS_BY_TYPE: dict[str, str] = {
    "RECEIPT": "own_receipt",
    "FLYER": "store_permission",
    "PRICE_TAG": "store_permission",
}
CAP_MICRO = 1_500_000  # $1.5, 모든 실행·모델 누적(2026-12-22 사용자 결정)
# 단계 한도: 유형별·모델별 최대 장수(해제되지 않은 호출 누적). 3장 단계 = 유형마다 1장.
# 5장으로 올리는 것은 사용자가 3장 결과를 본 뒤 별도 커밋으로 한다
STAGE_LIMIT_PER_TYPE = 1
FAILURE_REASONS: frozenset[str] = frozenset(get_args(FailureReason))


@dataclass(frozen=True)
class Export:
    case_id: str
    collection_type: str
    rights: str
    image_sha256: str


@dataclass
class Call:
    call_id: str
    case_id: str
    model: str
    image_sha256: str
    collection_type: str
    max_micro: int
    state: Literal["open", "settled", "released"] = "open"
    cost_micro: int = 0
    basis: str | None = None

    @property
    def counted_micro(self) -> int:
        """누적에 넣는 금액: 정산액, 정산 전(결과 불명 포함)은 최대액, 해제는 0."""
        if self.state == "settled":
            return self.cost_micro
        return self.max_micro if self.state == "open" else 0


@dataclass
class Ledger:
    initialized: bool = False
    exports: dict[str, Export] = field(default_factory=lambda: {})  # 사례 ID별
    calls: dict[str, Call] = field(default_factory=lambda: {})

    @property
    def spent_micro(self) -> int:
        return sum(call.counted_micro for call in self.calls.values())

    def active(self) -> list[Call]:
        return [c for c in self.calls.values() if c.state != "released"]

    def active_call(self, image_sha256: str, model: str) -> Call | None:
        for call in self.active():
            if call.image_sha256 == image_sha256 and call.model == model:
                return call
        return None

    def stage_count(self, model: str, collection_type: str) -> int:
        return sum(
            1 for c in self.active() if c.model == model and c.collection_type == collection_type
        )

    def overruns(self) -> list[Call]:
        """실제 비용이 예약(추정 최대액)을 넘은 호출. 있으면 새 전송을 막는다."""
        return [
            c for c in self.calls.values() if c.state == "settled" and c.cost_micro > c.max_micro
        ]


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _int(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError
    return value


def _str(value: object, pattern: re.Pattern[str] | None = None) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError
    if pattern is not None and not pattern.fullmatch(value):
        raise ValueError
    return value


def _sha(value: object) -> str:
    text = _str(value)
    if len(text) != 64 or any(c not in "0123456789abcdef" for c in text):
        raise ValueError
    return text


KEYS = {
    "init": {"type", "version", "at"},
    "export": {"type", "case_id", "collection_type", "rights", "image_sha256", "at"},
    "reserve": {
        "type",
        "call_id",
        "case_id",
        "model",
        "image_sha256",
        "collection_type",
        "max_micro",
        "at",
    },
    "settle": {"type", "call_id", "cost_micro", "basis"},
    "release": {"type", "call_id"},
}


def _apply(ledger: Ledger, entry: dict[str, object], first: bool) -> None:
    kind = entry.get("type")
    if not isinstance(kind, str) or kind not in KEYS or set(entry) != KEYS[kind]:
        raise ValueError
    if first != (kind == "init"):
        raise ValueError  # init은 첫 줄에 한 번만
    if kind == "init":
        if entry["version"] != 1:
            raise ValueError
        ledger.initialized = True
    elif kind == "export":
        case_id = _str(entry["case_id"], CASE_ID)
        kind_name, rights = entry["collection_type"], entry["rights"]
        sha = _sha(entry["image_sha256"])
        if not isinstance(kind_name, str) or not isinstance(rights, str):
            raise ValueError
        if RIGHTS_BY_TYPE.get(kind_name) != rights:
            raise ValueError
        if case_id in ledger.exports or any(e.image_sha256 == sha for e in ledger.exports.values()):
            raise ValueError
        ledger.exports[case_id] = Export(case_id, kind_name, rights, sha)
    elif kind == "reserve":
        call_id = _str(entry["call_id"])
        case_id = _str(entry["case_id"], CASE_ID)
        model = _str(entry["model"], MODEL_NAME)
        sha = _sha(entry["image_sha256"])
        export = ledger.exports.get(case_id)
        if call_id in ledger.calls or export is None:
            raise ValueError
        if export.image_sha256 != sha or export.collection_type != entry["collection_type"]:
            raise ValueError
        if ledger.active_call(sha, model) is not None:
            raise ValueError  # 같은 이미지·모델의 해제되지 않은 호출이 이미 있다
        ledger.calls[call_id] = Call(
            call_id, case_id, model, sha, export.collection_type, _int(entry["max_micro"])
        )
    else:
        call = ledger.calls.get(_str(entry["call_id"]))
        if call is None or call.state != "open":
            raise ValueError  # 예약 없는 정산·두 번 정산
        if kind == "release":
            call.state = "released"
            return
        cost, basis = _int(entry["cost_micro"]), entry["basis"]
        if basis not in ("usage", "max") or (basis == "max" and cost != call.max_micro):
            raise ValueError  # 최대액 정산인데 금액이 예약과 다르다
        call.state, call.cost_micro, call.basis = "settled", cost, basis


def read_ledger(workspace: Workspace) -> Ledger:
    """장부를 읽고 검증한다. 손상·이력 유실이면 EvalError(보내지도 채점하지도 않는다)."""
    path = workspace.ledger_path
    raw = path.read_bytes() if path.exists() else b""
    if not raw:
        if workspace.has_history():
            raise EvalError(
                "장부가 없거나 비었는데 사례·결과가 있다(이력 유실). 보내지도 채점하지도 않는다"
            )
        return Ledger()
    ledger = Ledger()
    try:
        if not raw.endswith(b"\n"):
            raise ValueError  # 쓰다 끊긴 줄
        for index, line in enumerate(raw.decode("utf-8").splitlines()):
            loaded: object = json.loads(line)
            if not isinstance(loaded, dict):
                raise ValueError
            _apply(ledger, loaded, index == 0)  # pyright: ignore[reportUnknownArgumentType]
    except (ValueError, UnicodeDecodeError):
        raise EvalError(
            "장부가 손상됐다. 보내지도 채점하지도 않는다(ledger.jsonl 확인 필요)"
        ) from None
    return ledger


def append(workspace: Workspace, ledger: Ledger, entry: dict[str, object]) -> None:
    """메모리의 장부에 먼저 적용해 보고(규칙 위반이면 쓰지 않는다) 디스크에 한 줄 추가한다."""
    try:
        _apply(ledger, entry, not ledger.initialized)  # 첫 기록은 init이어야 한다
    except ValueError:
        raise EvalError("장부 규칙에 맞지 않는 기록이다") from None
    line = (json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n").encode()
    try:
        append_line(workspace.ledger_path, line)
    except OSError:
        # 원문·경로 없이 지금 상태만 알린다(디스크에는 이 줄이 없거나 일부만 있을 수 있다)
        raise EvalError(_write_failure(ledger, entry)) from None


def _write_failure(ledger: Ledger, entry: dict[str, object]) -> str:
    kind = entry["type"]
    call = ledger.calls.get(str(entry.get("call_id")))
    case_id = call.case_id if call else entry.get("case_id")
    where = f"{case_id}: " if isinstance(case_id, str) else ""
    if kind == "reserve":
        return f"{where}장부에 예약을 쓰지 못해 보내지 않았다(파일 쓰기 오류)"
    if kind == "settle":
        return (
            f"{where}보낸 뒤 정산을 장부에 쓰지 못했다(파일 쓰기 오류)."
            " 결과 불명으로 두고 최대액으로 센다"
        )
    if kind == "release":
        return (
            f"{where}보내지 않은 호출의 예약 해제를 장부에 쓰지 못했다(파일 쓰기 오류)."
            " 최대액으로 센다"
        )
    return f"{where}장부에 기록하지 못했다(파일 쓰기 오류). 내보내기를 마치지 못했다"


def ensure_initialized(workspace: Workspace, ledger: Ledger) -> None:
    """처음이면 장부 첫 줄 `init`을 쓴다(최초 export 때)."""
    if not ledger.initialized:
        append(workspace, ledger, {"type": "init", "version": 1, "at": now()})


# ───────────────────────────── 결과 파일 ─────────────────────────────


class RunResult(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    call_id: str
    case_id: str
    model: str
    image_sha256: str
    collection_type: CollectionType
    max_micro: int
    outcome: Literal["unknown", "reply", "failure"]
    failure_reason: str | None
    response_text: str | None
    truth_sha256: str
    input_tokens: int | None
    output_tokens: int | None
    cost_micro: int | None
    cost_basis: Literal["usage", "max"] | None
    latency_ms: int | None
    sent_at: str


def _valid_result(result: RunResult) -> bool:
    if result.outcome == "unknown":
        return (
            result.failure_reason is None
            and result.response_text is None
            and result.cost_micro is None
        )
    if result.outcome == "reply":
        return result.failure_reason is None and result.response_text is not None
    # 저장한 실패 사유는 provider 열거값만(자유 문장이 요약에 들어가지 않게)
    return result.failure_reason in FAILURE_REASONS and result.response_text is None


@dataclass
class History:
    ledger: Ledger
    results: dict[str, RunResult]  # 해제되지 않은 호출의 call_id별


def load_history(workspace: Workspace) -> History:
    """장부 + 결과 파일 대조. 어긋나면 EvalError(어느 사례·모델인지). 잠금 안에서 부른다."""
    ledger = read_ledger(workspace)
    results: dict[str, RunResult] = {}
    for path in workspace.run_files():
        if path.name.startswith(".") and path.name.endswith(".tmp"):
            path.unlink()  # 쓰다 끊긴 임시 파일(바꿔 넣기 전): 기준 기록이 아니다
            continue
        label = f"{safe_name(path.parent.name)}/{safe_name(path.name)}"
        try:
            result = RunResult.model_validate(read_json(path))
        except (OSError, ValueError, ValidationError):
            raise EvalError(f"결과 파일을 읽을 수 없거나 형식이 틀렸다: {label}") from None
        if path != workspace.run_path(result.model, result.case_id) or not _valid_result(result):
            raise EvalError(f"결과 파일 내용이 위치·형식과 맞지 않는다: {label}")
        call = ledger.calls.get(result.call_id)
        if call is None:
            raise EvalError(f"장부에 없는 결과 파일이다(복사·변조 의심): {label}")
        if call.state == "released":
            if result.outcome != "unknown":
                raise EvalError(f"해제된 호출에 결과가 있다: {label}")
            path.unlink()  # 보내지 않은 호출의 흔적: 정리하고 다시 보낼 수 있게 한다
            continue
        same = (
            call.case_id == result.case_id
            and call.model == result.model
            and call.image_sha256 == result.image_sha256
            and call.collection_type == result.collection_type
            and call.max_micro == result.max_micro
        )
        if not same:
            raise EvalError(f"결과 파일이 장부의 호출과 다르다(복사·변조 의심): {label}")
        if call.state == "open" and result.outcome != "unknown":
            raise EvalError(f"정산되지 않은 호출에 확정 결과가 있다: {label}")
        if result.outcome != "unknown" and (
            result.cost_micro != call.cost_micro or result.cost_basis != call.basis
        ):
            raise EvalError(f"결과 파일의 비용이 장부와 다르다: {label}")
        results[call.call_id] = result
    for call in ledger.active():
        if call.call_id not in results:
            raise EvalError(f"장부의 호출에 결과 파일이 없다(유실): {call.model}/{call.case_id}")
    return History(ledger, results)


def result_path(workspace: Workspace, call: Call) -> Path:
    return workspace.run_path(call.model, call.case_id)
