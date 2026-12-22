import { describe, expect, it } from "vitest";

import {
  ATTEMPT_STATE_LABELS, attemptState, budgetView, costText, formatUsd, monthLabel, monthNav, monthParam, parseAttemptPage, parseSources, parseUsage, syncState, type AiUsage, type AttemptLog, type SyncLog,
} from "./operations";
import { failureReasonText } from "./review";

const id = (n: number) => `00000000-0000-4000-8000-00000000000${n}`;
const usage = (extra: Partial<AiUsage> = {}): AiUsage => ({
  month: "2026-12", is_current: true, budget_micro: 5_000_000, reserved_micro: 0, used_micro: 0, unknown_micro: 0, models: [],
  attempts: { total: 0, called: 0, succeeded: 0, failed: 0, running: 0 }, ...extra,
});
const attempt = (extra: Partial<AttemptLog> = {}): AttemptLog => ({
  id: id(1), collection_id: id(2), collection_type: "FLYER", store_name: "합성마트", collection_status: "FAILED", is_current: true,
  started_at: "2026-12-23T01:00:00Z", finished_at: "2026-12-23T01:01:00Z", called: true, outcome: "FAILED", failure_reason: "timeout",
  extraction_model: "m", cost_micro: null, ...extra,
});
const log = (extra: Partial<SyncLog> = {}): SyncLog => ({
  id: id(3), source: "KAMIS", origin: "live", status: "SUCCEEDED", observed_on: "2026-12-22", item_count: 3, inserted_count: 3, updated_count: 0, unchanged_count: 0,
  error_code: null, requested_by_name: null, started_at: "2026-12-23T01:00:00Z", finished_at: "2026-12-23T01:00:05Z", ...extra,
});

describe("금액(micro-USD)", () => {
  it.each([
    [0, "$0.00"], [1, "$0.000001"], [4_999, "$0.004999"], [10_000, "$0.01"], [48_400, "$0.0484"], [100_000, "$0.10"], [999_999, "$0.999999"],
    [1_000_000, "$1.00"], [5_000_000, "$5.00"], [1_234_567_890, "$1,234.56789"], [Number.MAX_SAFE_INTEGER, "$9,007,199,254.740991"],
  ])("%i → %s", (micro, text) => expect(formatUsd(micro)).toBe(text));

  it("모르는 비용은 0원이 아니다", () => {
    expect(costText(null)).toBe("—");
    expect(costText(0)).toBe("$0.00");
  });
});

describe("한도", () => {
  it("한도가 없으면 이번 달과 지난달의 이유가 다르고 금액을 만들지 않는다", () => {
    expect(budgetView(usage({ budget_micro: null }))).toEqual({ kind: "unknown", reason: "실제 AI 호출이 꺼져 있거나 한도 설정이 없어요." });
    expect(budgetView(usage({ budget_micro: null, is_current: false }))).toEqual({ kind: "unknown", reason: "그때의 한도는 저장하지 않아요." });
  });

  it("예약까지 더해 남은 금액과 비율을 계산한다", () => {
    expect(budgetView(usage({ used_micro: 1_000_000, reserved_micro: 500_000 }))).toMatchObject({ level: "ok", remaining: "$3.50", note: "한도의 30%를 썼어요(예약 포함).", usedWidth: 20, reservedWidth: 10 });
    expect(budgetView(usage({ budget_micro: 100, used_micro: 29 }))).toMatchObject({ note: "한도의 29%를 썼어요(예약 포함)." });
  });

  it("조금 쓴 것을 0%로, 다 쓰지 않은 것을 100%로 보이지 않는다", () => {
    expect(budgetView(usage({ used_micro: 1 }))).toMatchObject({ level: "ok", note: "한도의 1% 미만을 썼어요(예약 포함).", remaining: "$4.999999" });
    expect(budgetView(usage({ used_micro: 4_999_999 }))).toMatchObject({ level: "ok", note: "한도의 99%를 썼어요(예약 포함)." });
    expect(budgetView(usage())).toMatchObject({ note: "한도의 0%를 썼어요(예약 포함)." });
  });

  it("정확히 다 씀과 초과를 구분하고 막대는 100%를 넘지 않는다", () => {
    expect(budgetView(usage({ used_micro: 4_000_000, reserved_micro: 1_000_000 }))).toMatchObject({ level: "full", remaining: "$0.00", usedWidth: 80, reservedWidth: 20 });
    expect(budgetView(usage({ used_micro: 4_000_000, reserved_micro: 1_000_001 }))).toMatchObject({ level: "over", remaining: "$0.00", reservedWidth: 20, note: expect.stringContaining("$0.000001 넘었어요") });
    expect(budgetView(usage({ used_micro: 9_000_000, reserved_micro: 1 }))).toMatchObject({ level: "over", usedWidth: 100, reservedWidth: 0 });
  });
});

describe("달 이동", () => {
  it("해를 넘기고, 이번 달에는 다음 달이 없다", () => {
    expect(monthNav("2026-12", "2026-12")).toEqual({ previous: "2026-11", next: null });
    expect(monthNav("2026-01", "2026-12")).toEqual({ previous: "2025-12", next: "2026-02" });
    expect(monthNav("2025-12", "2026-12")).toEqual({ previous: "2025-11", next: "2026-01" });
    expect(monthNav("2020-01", "2026-12").previous).toBeNull();
    expect(monthLabel("2026-02")).toBe("2026년 2월");
  });
  it("미래·이번 달·잘못된 값은 이번 달로 본다", () => {
    for (const bad of [undefined, "", "2027-01", "2026-12", "2026-13", "2026-00", "2026-1", "2019-12", "abc", "2026-11-01"]) expect(monthParam(bad, "2026-12")).toBeUndefined();
    expect(monthParam("2026-11", "2026-12")).toBe("2026-11");
  });
});

describe("추출 기록", () => {
  it("끝나지 않은 시도는 처리 중인 현재 시도일 때만 '처리 중'", () => {
    const now = Date.parse(attempt().started_at) + 60_000;
    const open = { outcome: null, finished_at: null } as const;
    expect(attemptState(attempt(), now)).toBe("failed");
    expect(attemptState(attempt({ outcome: "PENDING_REVIEW" }), now)).toBe("succeeded");
    expect(attemptState(attempt({ ...open, collection_status: "PROCESSING" }), now)).toBe("running");
    expect(attemptState(attempt({ ...open, collection_status: "PROCESSING", is_current: false }), now)).toBe("unknown");
    expect(attemptState(attempt({ ...open, collection_status: "FAILED" }), now)).toBe("unknown");
  });
  it("현재 시도도 10분을 넘으면 '끝나지 않음'(정확히 10분은 처리 중)", () => {
    const running = attempt({ outcome: null, finished_at: null, collection_status: "PROCESSING" });
    const limit = Date.parse(running.started_at) + 10 * 60_000;
    expect(attemptState(running, limit)).toBe("running");
    expect(attemptState(running, limit + 1)).toBe("stalled");
    expect(ATTEMPT_STATE_LABELS.stalled).toBe("끝나지 않음");
    // 끝난 시도와 지난 시도는 오래돼도 바뀌지 않는다
    expect(attemptState(attempt(), limit + 1)).toBe("failed");
    expect(attemptState({ ...running, is_current: false }, limit + 1)).toBe("unknown");
  });
  it("실패 사유는 검수 화면 문구를 쓰고 모르는 값도 문장으로 알린다", () => {
    expect(failureReasonText("timeout")).toBe("AI 응답이 제시간에 오지 않았어요.");
    expect(failureReasonText("redaction_required")).toBe("개인정보 가림을 마치지 않은 사진이 있어요.");
    for (const unknown of [null, "new_reason", "constructor"]) expect(failureReasonText(unknown)).toBe("실패 이유를 확인할 수 없어요.");
  });
});

describe("공공데이터 수집", () => {
  const now = Date.parse("2026-12-23T01:10:00Z");
  it("실패 사유와 멈춘 수집을 알린다", () => {
    expect(syncState(log(), now)).toMatchObject({ kind: "succeeded", detail: null });
    expect(syncState(log({ status: "FAILED", error_code: "rate_limit" }), now)).toMatchObject({ kind: "failed", detail: "호출 한도에 걸렸어요." });
    for (const error_code of [null, "toString"]) expect(syncState(log({ status: "FAILED", error_code }), now).detail).toBe("실패 이유를 확인할 수 없어요.");
    expect(syncState(log({ status: "RUNNING" }), now).kind).toBe("running");
    expect(syncState(log({ status: "RUNNING" }), now + 1).kind).toBe("stalled");
  });
});

describe("응답 확인", () => {
  it("계약에 맞는 응답은 통과한다", () => {
    const model = { model: "m", settled_calls: 1, pending_calls: 0, released_calls: 0, input_tokens: 1, output_tokens: 1, used_micro: 1, reserved_micro: 0 };
    expect(parseUsage(usage({ models: [model] }))).not.toBeNull();
    expect(parseUsage(usage({ budget_micro: null }))).not.toBeNull();
    expect(parseAttemptPage({ items: [attempt()], next_cursor: null })?.items).toHaveLength(1);
    expect(parseAttemptPage({ items: [] })).toEqual({ items: [], next_cursor: null });
    expect(parseSources({ items: ["KAMIS", "KCA"].map((source) => ({ source, attribution: "출처", enabled: false, last_success: null, last_attempt: log() })) })).toHaveLength(2);
  });
  it.each([
    ["음수 금액", usage({ used_micro: -1 })],
    ["소수 금액", usage({ used_micro: 0.5 })],
    ["안전 범위 밖 금액", usage({ used_micro: Number.MAX_SAFE_INTEGER + 1 })],
    ["한도 누락(null과 다름)", { ...usage(), budget_micro: undefined }],
    ["이전 계약의 응답", { month: "2026-12", budget_micro: null, reserved_micro: 0, used_micro: 0 }],
  ])("사용량 거부: %s", (_, raw) => expect(parseUsage(raw)).toBeNull());
  it("다른 목록도 계약과 다르면 거부한다", () => {
    expect(parseAttemptPage({ items: [attempt({ cost_micro: undefined })], next_cursor: null })).toBeNull();
    expect(parseAttemptPage({ items: [{ ...attempt(), outcome: "DONE" }], next_cursor: null })).toBeNull();
    expect(parseSources({ items: [{ source: "KAMIS", attribution: "출처", enabled: true, last_success: null, last_attempt: null }] })).toBeNull();
  });
});
