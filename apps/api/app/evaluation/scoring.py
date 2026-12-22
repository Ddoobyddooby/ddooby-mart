"""저장된 응답 채점(score) (T20). 외부 호출 없음. 같은 입력이면 출력이 바이트까지 같다.

규칙(docs/DEVELOPMENT.md "추출 평가"와 같다):

**품목 짝짓기(1:1)** — 정답 품목과 추출 품목의 모든 쌍의 상품명 유사도를 잰다. 상품명은 NFKC 정규화·
대소문자 무시 뒤 글자·숫자만 남겨 `difflib.SequenceMatcher` 비율로 비교한다(둘 중 하나라도 비면 0).
유사도 `MATCH_THRESHOLD`(0.6) 이상만 후보다. 후보를 (유사도 높은 순, 판매가 같은 쌍 먼저, 정답 순번,
추출 순번)으로 정렬해 앞에서부터 둘 다 안 쓴 쌍을 짝짓는다(탐욕, 결정적). 판매가는 동점 풀이에만
쓰므로 이름이 맞고 가격이 틀린 쌍도 짝이 되어 가격 오류로 잡힌다.

**필드 판정**(짝지은 품목과 문서) — 정답·추출 값을 비교한다. 글자는 NFKC·공백 정리·대소문자 무시,
숫자·유형은 그대로 같아야 한다.
- 맞음 / 틀린 값(둘 다 값, 다름) / 놓침(정답 값 → 추출 null) / 지어냄(정답 null → 추출 값)
- 틀린 값 중 그 필드를 모델이 `uncertain_fields`에 넣지 않은 것은 "불확실 미표시"로 따로 센다
  (문서 필드는 불확실 표시가 없어 틀린 값이 모두 미표시다)
- 정답·추출 모두 null은 "둘 다 null"로 따로 세고 정확도 분모에 넣지 않는다
- 정확도 = 맞음 / (맞음 + 틀린 값 + 놓침 + 지어냄). 분모가 0이면 "해당 없음"

**품목 지표** — precision = 짝 / 추출 품목, recall = 짝 / 정답 품목. 수정 필요 품목 = (필드 오류가
하나라도 있는 짝 + 짝 없는 추출 품목) / 추출 품목.

**실패 사례** — 장애(보냈지만 실패)·구조 오류(`parse_output` 실패)는 빼지 않는다: 실패 사례로 세고
그 사례의 정답 품목은 모두 놓친 것(recall 분모에 포함), 문서 필드는 추출 null로 판정한다.

터미널·`summary.md`에는 숫자와 사례 ID만 쓴다. 상품명·마트명·가격 원문은 `details.json`에만.
"""

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Literal

from app.evaluation.cases import Case, load_case, sha256
from app.evaluation.workspace import EvalError, Workspace, dump_json, read_json, write_replace
from app.modules.extraction.output import (
    ITEM_FIELDS,
    ExtractionOutput,
    StructureError,
    parse_output,
)

MATCH_THRESHOLD = 0.6
DOCUMENT_FIELDS = ("store_name", "observed_at", "promotion_start", "promotion_end")
GROUPS = {
    "product_name": "상품명",
    "brand": "상품",
    "quantity": "규격",
    "quantity_unit": "규격",
    "pack_count": "규격",
    "barcode": "바코드",
    "price_type": "가격",
    "sale_price": "가격",
    "regular_price": "가격",
    "buy_count": "조건",
    "free_count": "조건",
    "bundle_quantity": "조건",
    "condition_description": "조건",
    "store_name": "마트",
    "observed_at": "관측 일시",
    "promotion_start": "기간",
    "promotion_end": "기간",
}
TEXT_FIELDS = frozenset(
    {
        "product_name",
        "brand",
        "quantity_unit",
        "barcode",
        "condition_description",
        "store_name",
        "observed_at",
        "promotion_start",
        "promotion_end",
    }
)
Verdict = Literal["correct", "wrong", "missed", "fabricated", "both_null"]
COUNTED: tuple[Verdict, ...] = ("correct", "wrong", "missed", "fabricated")


def norm_text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split()).casefold()


def name_key(value: str | None) -> str:
    if value is None:
        return ""
    return "".join(c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum())


def similarity(a: str | None, b: str | None) -> float:
    ka, kb = name_key(a), name_key(b)
    if not ka or not kb:
        return 0.0
    return SequenceMatcher(None, ka, kb, autojunk=False).ratio()


def same(name: str, truth: Any, extracted: Any) -> bool:
    if name in TEXT_FIELDS:
        return norm_text(truth) == norm_text(extracted)
    return bool(truth == extracted)


def verdict(name: str, truth: Any, extracted: Any) -> Verdict:
    if truth is None:
        return "both_null" if extracted is None else "fabricated"
    if extracted is None:
        return "missed"
    return "correct" if same(name, truth, extracted) else "wrong"


def match(truth: list[dict[str, Any]], extracted: list[dict[str, Any]]) -> list[tuple[int, int]]:
    """정답·추출 품목의 1:1 짝(정답 순번, 추출 순번). 결정적 탐욕."""
    candidates: list[tuple[float, int, int, int]] = []
    for ti, t in enumerate(truth):
        for ei, e in enumerate(extracted):
            score = similarity(t["product_name"], e["product_name"])
            if score >= MATCH_THRESHOLD:
                price_differs = 0 if t["sale_price"] == e["sale_price"] else 1
                candidates.append((-score, price_differs, ti, ei))
    candidates.sort()
    used_t: set[int] = set()
    used_e: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for _, _, ti, ei in candidates:
        if ti not in used_t and ei not in used_e:
            used_t.add(ti)
            used_e.add(ei)
            pairs.append((ti, ei))
    return sorted(pairs)


# ───────────────────────────── 집계 ─────────────────────────────


@dataclass
class FieldCount:
    correct: int = 0
    wrong: int = 0
    wrong_unflagged: int = 0
    missed: int = 0
    fabricated: int = 0
    both_null: int = 0

    def add(self, v: Verdict, flagged: bool) -> None:
        setattr(self, v, getattr(self, v) + 1)
        if v == "wrong" and not flagged:
            self.wrong_unflagged += 1

    @property
    def denominator(self) -> int:
        return self.correct + self.wrong + self.missed + self.fabricated


@dataclass
class Stats:
    cases: list[str] = field(default_factory=lambda: [])
    failures: list[str] = field(default_factory=lambda: [])  # "사례(사유)"
    truth_items: int = 0
    extracted_items: int = 0
    matched: int = 0
    needs_fix: int = 0
    fields: dict[str, FieldCount] = field(
        default_factory=lambda: {name: FieldCount() for name in (*ITEM_FIELDS, *DOCUMENT_FIELDS)}
    )
    latencies: list[int] = field(default_factory=lambda: [])
    input_tokens: int = 0
    output_tokens: int = 0
    tokens_unknown: int = 0
    cost_micro: int = 0


def ratio(num: int, den: int) -> str:
    if den == 0:
        return f"{num}/{den} (해당 없음)"
    return f"{num}/{den} ({num * 100 / den:.1f}%)"


@dataclass(frozen=True)
class Outcome:
    output: ExtractionOutput | None
    failure: str | None  # 장애 사유 또는 invalid_structure


def _outcome(result: dict[str, Any], image_count: int) -> Outcome:
    if result.get("outcome") == "failure":
        return Outcome(None, str(result.get("failure_reason")))
    text = result.get("response_text")
    if not isinstance(text, str):
        return Outcome(None, "invalid_structure")
    try:
        return Outcome(parse_output(text, image_count), None)
    except StructureError:
        return Outcome(None, "invalid_structure")


def _score_case(case: Case, result: dict[str, Any], stats: Iterable[Stats]) -> dict[str, Any]:
    """한 사례·모델을 집계에 더하고 상세(원문 포함)를 돌려준다."""
    case_id = case.info.case_id
    outcome = _outcome(result, len(case.images))
    truth_items = [item.model_dump() for item in case.truth.items]
    truth_doc = case.truth.document.model_dump()
    extracted: list[dict[str, Any]] = []
    doc: dict[str, Any] = dict.fromkeys(DOCUMENT_FIELDS)
    if outcome.output is not None:
        extracted = [item.model_dump() for item in outcome.output.items]
        doc = outcome.output.document.model_dump()
    pairs = match(truth_items, extracted)
    detail_pairs: list[dict[str, Any]] = []
    pair_verdicts: list[dict[str, Verdict]] = []
    for ti, ei in pairs:
        t, e = truth_items[ti], extracted[ei]
        verdicts: dict[str, Verdict] = {
            name: verdict(name, t[name], e[name]) for name in ITEM_FIELDS
        }
        pair_verdicts.append(verdicts)
        detail_pairs.append(
            {
                "truth_index": ti,
                "extracted_index": ei,
                "similarity": round(similarity(t["product_name"], e["product_name"]), 4),
                "fields": {
                    name: {"verdict": verdicts[name], "truth": t[name], "extracted": e[name]}
                    for name in ITEM_FIELDS
                },
                "uncertain_fields": e["uncertain_fields"],
            }
        )
    doc_verdicts: dict[str, Verdict] = {
        name: verdict(name, truth_doc[name], doc[name]) for name in DOCUMENT_FIELDS
    }
    flagged = [set(extracted[ei]["uncertain_fields"]) for _, ei in pairs]
    errors = sum(
        1 for v in pair_verdicts if any(x in ("wrong", "missed", "fabricated") for x in v.values())
    )
    matched_e = {ei for _, ei in pairs}
    input_tokens, output_tokens = result.get("input_tokens"), result.get("output_tokens")
    for s in stats:
        s.cases.append(case_id)
        if outcome.failure:
            s.failures.append(f"{case_id}({outcome.failure})")
        s.truth_items += len(truth_items)
        s.extracted_items += len(extracted)
        s.matched += len(pairs)
        s.needs_fix += errors + (len(extracted) - len(pairs))
        for verdicts, marks in zip(pair_verdicts, flagged, strict=True):
            for name, v in verdicts.items():
                s.fields[name].add(v, name in marks)
        for name, v in doc_verdicts.items():
            s.fields[name].add(v, False)
        if isinstance(result.get("latency_ms"), int):
            s.latencies.append(result["latency_ms"])
        if isinstance(input_tokens, int) and isinstance(output_tokens, int):
            s.input_tokens += input_tokens
            s.output_tokens += output_tokens
        else:
            s.tokens_unknown += 1
        if isinstance(result.get("cost_micro"), int):
            s.cost_micro += result["cost_micro"]
    return {
        "case_id": case_id,
        "collection_type": case.info.collection_type,
        "failure": outcome.failure,
        "truth_changed_after_run": result.get("truth_sha256") != sha256(case.truth_bytes),
        "pairs": detail_pairs,
        "missed_truth": [
            {"truth_index": i, "product_name": t["product_name"], "sale_price": t["sale_price"]}
            for i, t in enumerate(truth_items)
            if i not in {ti for ti, _ in pairs}
        ],
        "extra_extracted": [
            {"extracted_index": i, "product_name": e["product_name"], "sale_price": e["sale_price"]}
            for i, e in enumerate(extracted)
            if i not in matched_e
        ],
        "document": {
            name: {"verdict": doc_verdicts[name], "truth": truth_doc[name], "extracted": doc[name]}
            for name in DOCUMENT_FIELDS
        },
    }


# ───────────────────────────── 출력 ─────────────────────────────


def _stats_lines(title: str, s: Stats) -> list[str]:
    lat = s.latencies
    latency = f"평균 {sum(lat) // len(lat)} · 최대 {max(lat)}" if lat else "없음"
    lines = [
        f"### {title}",
        "",
        f"사례 {len(s.cases)}: {' '.join(s.cases)}",
        f"실패 사례 {ratio(len(s.failures), len(s.cases))}: {' '.join(s.failures) or '-'}",
        "",
        "| 지표 | 값 |",
        "|---|---|",
        f"| 품목 precision | {ratio(s.matched, s.extracted_items)} |",
        f"| 품목 recall | {ratio(s.matched, s.truth_items)} |",
        f"| 수정 필요 품목 | {ratio(s.needs_fix, s.extracted_items)} |",
        f"| 지연(ms) | {latency} |",
        f"| 토큰 입력·출력 | {s.input_tokens} · {s.output_tokens}"
        f" (사용량 없음 {s.tokens_unknown}) |",
        f"| 비용 | ${s.cost_micro / 1_000_000:.6f} |",
        "",
        "| 필드 | 묶음 | 정확도 | 틀린 값(불확실 미표시) | 놓침 | 지어냄 | 둘 다 null |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, c in s.fields.items():
        lines.append(
            f"| {name} | {GROUPS[name]} | {ratio(c.correct, c.denominator)} "
            f"| {c.wrong}({c.wrong_unflagged}) | {c.missed} | {c.fabricated} | {c.both_null} |"
        )
    return [*lines, ""]


@dataclass(frozen=True)
class ScoreResult:
    summary: str
    details: dict[str, Any]


def score(workspace: Workspace) -> ScoreResult:
    cases: dict[str, Case] = {}
    excluded: list[str] = []
    for case_id in workspace.case_ids():
        try:
            cases[case_id] = load_case(workspace, case_id)
        except EvalError:
            excluded.append(case_id)
    lines = [
        "# 추출 평가 요약",
        "",
        f"정답 완성 사례 {len(cases)}: {' '.join(cases) or '-'}",
        f"제외(정답 미완성·검사 실패) {len(excluded)}: {' '.join(excluded) or '-'}",
        f"짝짓기 상품명 유사도 기준 {MATCH_THRESHOLD}",
        "",
    ]
    details: dict[str, Any] = {"threshold": MATCH_THRESHOLD, "excluded": excluded, "models": {}}
    for model in workspace.run_models():
        overall = Stats()
        by_type: dict[str, Stats] = {}
        model_details: list[dict[str, Any]] = []
        not_run: list[str] = []
        changed: list[str] = []
        for case_id, case in cases.items():
            path = workspace.run_path(model, case_id)
            if not path.exists():
                not_run.append(case_id)
                continue
            try:
                result = read_json(path)
                if not isinstance(result, dict):
                    raise ValueError
            except (OSError, ValueError):
                raise EvalError(f"{case_id}: 결과 파일을 읽을 수 없다({model})") from None
            kind = by_type.setdefault(case.info.collection_type, Stats())
            detail = _score_case(case, result, (overall, kind))  # pyright: ignore[reportUnknownArgumentType]
            if detail["truth_changed_after_run"]:
                changed.append(case_id)
            model_details.append(detail)
        lines += [
            f"## {model}",
            "",
            f"미실행 사례 {len(not_run)}: {' '.join(not_run) or '-'}",
            f"정답이 실행 뒤 바뀐 사례 {len(changed)}: {' '.join(changed) or '-'}",
            "",
        ]
        lines += _stats_lines("전체", overall)
        for kind_name in sorted(by_type):
            lines += _stats_lines(kind_name, by_type[kind_name])
        details["models"][model] = model_details
    return ScoreResult("\n".join(lines).rstrip() + "\n", details)


def score_and_write(workspace: Workspace) -> ScoreResult:
    with workspace.locked():
        result = score(workspace)
        write_replace(workspace.root / "scores" / "summary.md", result.summary.encode())
        write_replace(workspace.root / "scores" / "details.json", dump_json(result.details))
    return result
