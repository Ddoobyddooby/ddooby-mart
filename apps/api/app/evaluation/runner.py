"""평가 실행(run) (T20). 장부 규칙은 `ledger.py`.

- `--real`이 없으면 외부 호출 0회: 보낼 사례와 예상 최대 비용만 계산한다(키도 읽지 않는다)
- 보내기 전에 장부와 결과 파일이 1:1로 맞고, 고른 사례 **전부**가 검사(장부의 내보내기 기록·이미지
  sha256·권리·정답 완성)를 통과해야 한다. 하나라도 틀리면 아무것도 보내지 않는다
- 기존 `OpenAIExtractor`(요청 1회 = 전송 1회)만 쓴다. 재시도·대체 모델 호출 없음(모델별 독립 평가)
- 같은 이미지(sha256)·모델은 한 번만 보낸다(해제되지 않은 호출이 있으면 건너뜀).
  전송 직전에도 다시 본다
- 단계 한도: 유형별·모델별 `STAGE_LIMIT_PER_TYPE`장(해제되지 않은 호출 누적). 넘치면 `--real`은
  아무것도 보내지 않는다

호출마다
1. 장부에 예약(최대 예상액)을 추가하고, 같은 call_id로 `outcome: "unknown"` 결과 파일을 쓴다.
   두 쓰기가 모두 디스크에 끝나야 보낸다.
   `누적 + 최대 ≤ CAP_MICRO`($1.5)일 때만(정확히 상한까지 허용)
2. 응답에 사용량이 있으면 실제 비용으로 정산한다(최대액보다 커도 자르지 않고 그대로 기록).
   실제 비용이 예약을 넘으면 이번 실행의 남은 전송을 멈추고, 다음 실행도 막는다(예약액은 추정치다)
3. 사용량이 없으면 최대액으로 정산한다. 결과를 모르면(예외) 예약을 열어 둔다(최대액으로 셈)
4. 확실히 보내지 않은 실패(연결을 맺지 못함, `ProviderFailure.sent=False`)만 예약을 해제한다
5. 결과 파일을 확정 결과로 바꾼다. 이 쓰기가 실패하면 결과 파일은 `unknown`인 채 남는다
   (정산 후 유실)
"""

import secrets
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from app.evaluation import ledger as ledger_module
from app.evaluation.cases import Case, load_case, sha256
from app.evaluation.ledger import CAP_MICRO, Call, Ledger, result_path
from app.evaluation.workspace import EvalError, Workspace, dump_json, valid_model, write_replace
from app.modules.extraction.budget import PRICES, Price, max_cost, usage_cost
from app.modules.extraction.provider import DocumentExtractor, ProviderFailure

ExtractorFactory = Callable[[], DocumentExtractor]


@dataclass
class RunReport:
    model: str
    real: bool
    pending: list[str] = field(default_factory=lambda: [])
    skipped: list[str] = field(default_factory=lambda: [])  # 이미 보낸 이미지·모델
    over_stage: list[str] = field(default_factory=lambda: [])  # 단계 한도 초과(보내지 않음)
    sent: list[str] = field(default_factory=lambda: [])
    failed: list[str] = field(default_factory=lambda: [])  # 보냈지만 실패(결과 파일에 사유)
    released: list[str] = field(default_factory=lambda: [])  # 보내지 못함(예약 해제, 다시 가능)
    blocked: list[str] = field(default_factory=lambda: [])  # 상한·추정 초과 때문에 보내지 않음
    overrun: list[str] = field(default_factory=lambda: [])  # 실제 비용이 예약을 넘은 호출
    planned_max_micro: int = 0
    spent_before_micro: int = 0
    spent_after_micro: int = 0

    def lines(self) -> list[str]:
        out = [
            f"모델 {self.model} · {'실제 전송' if self.real else '전송 없음(--real 없음)'}",
            f"보낼 사례 {len(self.pending)}: {' '.join(self.pending) or '-'}",
            f"이미 보낸 사례(건너뜀) {len(self.skipped)}: {' '.join(self.skipped) or '-'}",
            f"단계 한도(유형별·모델별 {ledger_module.STAGE_LIMIT_PER_TYPE}장) 초과"
            f" {len(self.over_stage)}: {' '.join(self.over_stage) or '-'}",
            f"예상 최대 비용 {usd(self.planned_max_micro)}",
            f"누적 사용(최대액 포함) {usd(self.spent_before_micro)} / 상한 {usd(CAP_MICRO)}",
        ]
        if self.real:
            out += [
                f"응답 받음 {len(self.sent)} · 실패 {len(self.failed)}"
                f" · 미전송 {len(self.released)} · 차단 {len(self.blocked)}",
                f"차단 사례: {' '.join(self.blocked) or '-'}",
                f"예약 초과 호출: {' '.join(self.overrun) or '-'}",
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


def _overrun_error(ledger: Ledger) -> EvalError:
    ids = " ".join(sorted(f"{c.model}/{c.case_id}" for c in ledger.overruns()))
    return EvalError(
        f"실제 비용이 예약(추정 최대액)을 넘은 호출이 있어 보내지 않는다: {ids}."
        " 추정치를 다시 정한 뒤(별도 커밋) 진행한다"
    )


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
    maximum = max_cost(price, 1)  # 평가 사례는 이미지 1장
    report = RunReport(model, real)
    with workspace.locked():
        ledger = ledger_module.load_history(workspace).ledger  # 장부·결과 대조(어긋나면 중단)
        report.spent_before_micro = report.spent_after_micro = ledger.spent_micro
        if real and ledger.overruns():
            raise _overrun_error(ledger)
        selected = list(dict.fromkeys(case_ids)) or workspace.case_ids()  # 같은 ID는 한 번만
        if not selected:
            raise EvalError("사례가 없다")
        cases = [
            load_case(workspace, ledger, case_id) for case_id in selected
        ]  # 하나라도 틀리면 중단
        todo: list[Case] = []
        seen: set[str] = set()
        stage = {
            kind: ledger.stage_count(model, kind) for kind in ("RECEIPT", "FLYER", "PRICE_TAG")
        }
        for case in cases:
            case_id = case.info.case_id
            if ledger.active_call(case.image_sha256, model) or case.image_sha256 in seen:
                report.skipped.append(case_id)
                continue
            seen.add(case.image_sha256)
            kind = case.info.collection_type
            if stage[kind] >= ledger_module.STAGE_LIMIT_PER_TYPE:
                report.over_stage.append(case_id)
                continue
            stage[kind] += 1
            todo.append(case)
            report.pending.append(case_id)
            report.planned_max_micro += maximum
        if not real:
            return report
        if report.over_stage:  # 하나라도 넘치면 아무것도 보내지 않는다
            limit = ledger_module.STAGE_LIMIT_PER_TYPE
            raise EvalError(
                f"단계 한도(유형별·모델별 {limit}장)를 넘는 사례가 있어 보내지 않는다:"
                f" {' '.join(report.over_stage)}"
            )
        if not todo:
            return report
        extractor = factory()
        for index, case in enumerate(todo):
            case_id = case.info.case_id
            # 전송 직전에도 다시 본다(계획 뒤 같은 이미지·모델 호출이 생겼으면 보내지 않는다)
            if ledger.active_call(case.image_sha256, model):
                report.pending.remove(case_id)
                report.skipped.append(case_id)
                continue
            if ledger.overruns() or ledger.spent_micro + maximum > CAP_MICRO:
                report.blocked = [c.info.case_id for c in todo[index:]]
                break
            _send(workspace, ledger, extractor, price, model, case, maximum, report)
            report.spent_after_micro = ledger.spent_micro
    return report


def _result(call: Call, case: Case, sent_at: str) -> dict[str, object]:
    return {
        "call_id": call.call_id,
        "case_id": call.case_id,
        "model": call.model,
        "image_sha256": call.image_sha256,
        "collection_type": call.collection_type,
        "max_micro": call.max_micro,
        "outcome": "unknown",
        "failure_reason": None,
        "response_text": None,
        "truth_sha256": sha256(case.truth_bytes),
        "input_tokens": None,
        "output_tokens": None,
        "cost_micro": None,
        "cost_basis": None,
        "latency_ms": None,
        "sent_at": sent_at,
    }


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
    sent_at = ledger_module.now()
    ledger_module.append(
        workspace,
        ledger,
        {
            "type": "reserve",
            "call_id": call_id,
            "case_id": case_id,
            "model": model,
            "image_sha256": case.image_sha256,
            "collection_type": case.info.collection_type,
            "max_micro": maximum,
            "at": sent_at,
        },
    )
    call = ledger.calls[call_id]
    path = result_path(workspace, call)
    result = _result(call, case, sent_at)
    try:
        write_replace(path, dump_json(result))
    except OSError:
        # 아직 보내지 않았다: 예약을 해제한다(해제도 실패하면 다음 실행의 대조가 막는다)
        ledger_module.append(workspace, ledger, {"type": "release", "call_id": call_id})
        raise EvalError(f"{case_id}: 결과 파일을 쓰지 못해 보내지 않았다") from None
    started = time.monotonic()
    text: str | None = None
    reason: str | None = None
    try:
        reply = extractor.request([case.image], model)
        text, usage = reply.text, reply.usage
    except ProviderFailure as failure:
        if not failure.sent:  # 연결을 맺지 못했다: 확실히 보내지 않음 → 해제
            ledger_module.append(workspace, ledger, {"type": "release", "call_id": call_id})
            path.unlink(missing_ok=True)
            report.released.append(case_id)
            return
        reason, usage = failure.reason, failure.usage
    except Exception as exc:
        # 결과 불명: 예약과 unknown 결과를 그대로 둔다
        # (최대액으로 셈, 같은 이미지·모델은 다시 보내지 않는다)
        raise EvalError(
            f"{case_id}: 호출 결과 불명({type(exc).__name__}). 최대액으로 둔다"
        ) from None
    latency_ms = round((time.monotonic() - started) * 1000)
    cost, basis = (usage_cost(price, usage), "usage") if usage else (maximum, "max")
    ledger_module.append(
        workspace,
        ledger,
        {"type": "settle", "call_id": call_id, "cost_micro": cost, "basis": basis},
    )
    if cost > maximum:
        report.overrun.append(case_id)
    result |= {
        "outcome": "failure" if reason else "reply",
        "failure_reason": reason,
        "response_text": text,
        "input_tokens": usage.input_tokens if usage else None,
        "output_tokens": usage.output_tokens if usage else None,
        "cost_micro": cost,
        "cost_basis": basis,
        "latency_ms": latency_ms,
    }
    try:
        write_replace(path, dump_json(result))
    except OSError:
        raise EvalError(
            f"{case_id}: 정산 뒤 결과를 쓰지 못했다(장부에 비용 있음, 채점에서 결과 유실로 센다)"
        ) from None
    (report.failed if reason else report.sent).append(case_id)
