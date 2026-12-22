"""평가 실행(run)과 비용 장부 (T20).

- `--real`이 없으면 외부 호출 0회: 보낼 사례와 예상 최대 비용만 계산한다(키도 읽지 않는다)
- 보내기 전에 고른 사례 **전부**가 검사(정답 완성·권리 표시·이미지 sha256)를 통과해야 한다.
  하나라도 틀리면 아무것도 보내지 않고 끝낸다
- 기존 `OpenAIExtractor`(요청 1회 = 전송 1회)만 쓴다. 재시도·대체 모델 호출 없음(모델별 독립 평가)
- 같은 사례·모델은 한 번만 보낸다: 결과 파일이 있거나, 해제되지 않은 전송 기록이 장부에 있으면
  건너뛴다(사용자 승인은 모델당 1회)

비용 상한은 **모든 실행을 합친 누적** `CAP_MICRO`($1.5). 호출마다
1. 장부에 최대 예상액 예약을 추가하고 디스크까지 내린 뒤(fsync) 보낸다.
   `사용 + 예약 + 최대 ≤ 상한`일 때만(정확히 상한까지 허용)
2. 응답에 사용량이 있으면 실제 비용으로 정산한다(최대액보다 커도 그대로)
3. 사용량이 없거나 결과를 모르면 최대액을 쓴 것으로 둔다(정산 줄이 없는 예약도 최대액으로 센다)
4. 확실히 보내지 않은 실패(연결을 맺지 못함, `ProviderFailure.sent=False`)만 예약을 해제한다

장부(`ledger.jsonl`)는 추가만 한다. 한 줄이라도 형식이 틀리면 손상으로 보고 보내지 않는다(사람이
확인한다). 동시 실행은 평가 폴더 잠금으로 막는다.
"""

import json
import os
import secrets
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, cast

from app.evaluation.cases import Case, load_case, sha256
from app.evaluation.workspace import EvalError, Workspace, dump_json, valid_model, write_replace
from app.modules.extraction.budget import PRICES, Price, max_cost, usage_cost
from app.modules.extraction.provider import DocumentExtractor, ProviderFailure

CAP_MICRO = 1_500_000  # $1.5, 모든 실행 누적(2026-12-22 사용자 결정)

ExtractorFactory = Callable[[], DocumentExtractor]


# ───────────────────────────── 장부 ─────────────────────────────


@dataclass
class _Call:
    case_id: str
    model: str
    max_micro: int
    state: Literal["open", "settled", "released"] = "open"
    cost_micro: int = 0


@dataclass
class Ledger:
    calls: dict[str, _Call] = field(default_factory=lambda: {})

    @property
    def spent_micro(self) -> int:
        """정산된 비용 + 정산 전(결과 불명 포함) 예약의 최대액. 해제는 0."""
        total = 0
        for call in self.calls.values():
            if call.state == "settled":
                total += call.cost_micro
            elif call.state == "open":
                total += call.max_micro
        return total

    def sent(self, case_id: str, model: str) -> bool:
        return any(
            c.case_id == case_id and c.model == model and c.state != "released"
            for c in self.calls.values()
        )


def _int(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError
    return value


def read_ledger(workspace: Workspace) -> Ledger:
    """장부를 읽고 검증한다. 손상(형식·순서 오류)이면 EvalError — 보내지 않는다."""
    ledger = Ledger()
    path = workspace.ledger_path
    if not path.exists():
        return ledger
    try:
        raw = path.read_bytes()
        if raw and not raw.endswith(b"\n"):
            raise ValueError  # 쓰다 끊긴 줄
        for line in raw.decode("utf-8").splitlines():
            loaded: Any = json.loads(line)
            if not isinstance(loaded, dict):
                raise ValueError
            entry = cast(dict[str, object], loaded)
            kind = entry.get("type")
            call_id = entry.get("call_id")
            if not isinstance(call_id, str) or not call_id:
                raise ValueError
            if kind == "reserve":
                if set(entry) != {"type", "call_id", "case_id", "model", "max_micro", "at"}:
                    raise ValueError
                if call_id in ledger.calls or not isinstance(entry["case_id"], str):
                    raise ValueError
                if not isinstance(entry["model"], str):
                    raise ValueError
                ledger.calls[call_id] = _Call(
                    entry["case_id"], entry["model"], _int(entry["max_micro"])
                )
                continue
            call = ledger.calls.get(call_id)
            if call is None or call.state != "open":
                raise ValueError  # 예약 없는 정산·두 번 정산
            if kind == "settle" and set(entry) == {"type", "call_id", "cost_micro", "basis"}:
                if entry["basis"] not in ("usage", "max"):
                    raise ValueError
                call.state, call.cost_micro = "settled", _int(entry["cost_micro"])
            elif kind == "release" and set(entry) == {"type", "call_id"}:
                call.state = "released"
            else:
                raise ValueError
    except (OSError, ValueError, UnicodeDecodeError):
        raise EvalError("비용 장부가 손상됐다. 보내지 않는다(ledger.jsonl 확인 필요)") from None
    return ledger


def _append(workspace: Workspace, entry: dict[str, object]) -> None:
    """한 줄 추가하고 디스크까지 내린다(fsync가 끝나야 다음 단계로 간다)."""
    line = (json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n").encode()
    fd = os.open(workspace.ledger_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)


# ───────────────────────────── 실행 ─────────────────────────────


@dataclass
class RunReport:
    model: str
    real: bool
    pending: list[str] = field(default_factory=lambda: [])
    skipped: list[str] = field(default_factory=lambda: [])  # 이미 보낸 사례
    sent: list[str] = field(default_factory=lambda: [])
    failed: list[str] = field(default_factory=lambda: [])  # 보냈지만 실패(결과 파일에 사유)
    released: list[str] = field(default_factory=lambda: [])  # 보내지 못함(예약 해제, 다시 가능)
    blocked: list[str] = field(default_factory=lambda: [])  # 상한 때문에 보내지 않음
    planned_max_micro: int = 0
    spent_before_micro: int = 0
    spent_after_micro: int = 0

    def lines(self) -> list[str]:
        out = [
            f"모델 {self.model} · {'실제 전송' if self.real else '전송 없음(--real 없음)'}",
            f"보낼 사례 {len(self.pending)}: {' '.join(self.pending) or '-'}",
            f"이미 보낸 사례(건너뜀) {len(self.skipped)}: {' '.join(self.skipped) or '-'}",
            f"예상 최대 비용 {usd(self.planned_max_micro)}",
            f"누적 사용(최대액 포함) {usd(self.spent_before_micro)} / 상한 {usd(CAP_MICRO)}",
        ]
        if self.real:
            out += [
                f"응답 받음 {len(self.sent)} · 실패 {len(self.failed)}"
                f" · 미전송 {len(self.released)} · 상한 차단 {len(self.blocked)}",
                f"상한 차단 사례: {' '.join(self.blocked) or '-'}",
                f"실행 후 누적 {usd(self.spent_after_micro)}",
            ]
        return out


def usd(micro: int) -> str:
    return f"${micro / 1_000_000:.6f}"


def _price(model: str) -> Price:
    price = PRICES.get(model)
    if price is None:
        raise EvalError("단가가 없는 모델이다(budget.PRICES에 있는 모델만)")
    return price


def run(
    workspace: Workspace,
    model: str,
    case_ids: Sequence[str],
    real: bool,
    factory: ExtractorFactory,
) -> RunReport:
    """`real`이 False면 `factory`를 부르지 않는다(키 읽기·전송 0회)."""
    valid_model(model)
    price = _price(model)
    report = RunReport(model, real)
    with workspace.locked():
        ledger = read_ledger(workspace)
        report.spent_before_micro = report.spent_after_micro = ledger.spent_micro
        # 같은 ID를 두 번 줘도 한 번만(승인은 사례·모델당 1회)
        selected = list(dict.fromkeys(case_ids)) or workspace.case_ids()
        if not selected:
            raise EvalError("사례가 없다")
        cases = [load_case(workspace, case_id) for case_id in selected]  # 하나라도 틀리면 중단
        todo: list[Case] = []
        for case in cases:
            case_id = case.info.case_id
            if workspace.run_path(model, case_id).exists() or ledger.sent(case_id, model):
                report.skipped.append(case_id)
            else:
                todo.append(case)
                report.pending.append(case_id)
                report.planned_max_micro += max_cost(price, len(case.images))
        if not real or not todo:
            return report
        extractor = factory()
        for index, case in enumerate(todo):
            case_id = case.info.case_id
            # 전송 직전에도 다시 본다(계획 뒤 같은 사례·모델 기록이 생겼으면 보내지 않는다)
            if workspace.run_path(model, case_id).exists() or ledger.sent(case_id, model):
                report.pending.remove(case_id)
                report.skipped.append(case_id)
                continue
            maximum = max_cost(price, len(case.images))
            if ledger.spent_micro + maximum > CAP_MICRO:
                report.blocked = [c.info.case_id for c in todo[index:]]
                break
            _send(workspace, ledger, extractor, price, model, case, maximum, report)
            report.spent_after_micro = ledger.spent_micro
    return report


def _send(
    workspace: Workspace,
    ledger: Ledger,
    extractor: DocumentExtractor,
    price: Price,
    model: str,
    case: Case,
    maximum: int,
    report: RunReport,
) -> None:
    case_id = case.info.case_id
    call_id = secrets.token_hex(8)
    reserved_at = datetime.now(UTC).isoformat(timespec="seconds")
    _append(
        workspace,
        {
            "type": "reserve",
            "call_id": call_id,
            "case_id": case_id,
            "model": model,
            "max_micro": maximum,
            "at": reserved_at,
        },
    )
    ledger.calls[call_id] = _Call(case_id, model, maximum)
    started = time.monotonic()
    text: str | None = None
    reason: str | None = None
    try:
        reply = extractor.request(case.images, model)
        text, usage = reply.text, reply.usage
    except ProviderFailure as failure:
        if not failure.sent:  # 연결을 맺지 못했다: 확실히 보내지 않음 → 해제
            _append(workspace, {"type": "release", "call_id": call_id})
            ledger.calls[call_id].state = "released"
            report.released.append(case_id)
            return
        reason, usage = failure.reason, failure.usage
    except Exception as exc:
        # 결과 불명: 예약을 그대로 둔다(최대액으로 셈, 같은 사례·모델은 다시 보내지 않는다)
        raise EvalError(
            f"{case_id}: 호출 결과 불명({type(exc).__name__}). 최대액으로 둔다"
        ) from None
    latency_ms = round((time.monotonic() - started) * 1000)
    cost, basis = (usage_cost(price, usage), "usage") if usage else (maximum, "max")
    _append(workspace, {"type": "settle", "call_id": call_id, "cost_micro": cost, "basis": basis})
    ledger.calls[call_id].state, ledger.calls[call_id].cost_micro = "settled", cost
    result = {
        "case_id": case_id,
        "model": model,
        "outcome": "failure" if reason else "reply",
        "failure_reason": reason,
        "response_text": text,
        "truth_sha256": sha256(case.truth_bytes),
        "image_sha256": [image.sha256 for image in case.info.images],
        "input_tokens": usage.input_tokens if usage else None,
        "output_tokens": usage.output_tokens if usage else None,
        "cost_micro": cost,
        "cost_basis": basis,
        "max_micro": maximum,
        "latency_ms": latency_ms,
        "sent_at": reserved_at,
    }
    write_replace(workspace.run_path(model, case_id), dump_json(result))
    (report.failed if reason else report.sent).append(case_id)
