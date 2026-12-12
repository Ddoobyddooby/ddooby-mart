import { describe, expect, it } from "vitest";

import { CONFIRM_MESSAGES, INITIAL_CONFIRM, confirmReducer, inputToSave, type ConfirmAction, type ConfirmState } from "@/lib/admin/price-confirm";
import { priceSummary, validatePriceInput } from "@/lib/admin/prices";

const SP = "11111111-1111-4111-8111-111111111111";
const OLD = "22222222-2222-4222-8222-222222222222";
const NEW = "33333333-3333-4333-8333-333333333333";
const sources = [
  { id: OLD, sourceType: "FLYER" as const, label: "기존 전단" },
  { id: NEW, sourceType: "FLYER" as const, label: "새 전단" },
];

/** 폼이 하는 일을 흉내: 현재 입력값(values)과 확인 상태를 함께 굴린다 */
function harness() {
  let state: ConfirmState = INITIAL_CONFIRM;
  const values: Record<string, string> = {
    store_product_id: SP,
    price_type: "REGULAR",
    sale_price: "1,290",
    source_id: OLD,
    observed_at: "2026-12-12T09:05",
    idempotency_key: "web-0b9f1c2e-1111-4111-8111-111111111111",
  };
  const send = (action: ConfirmAction) => (state = confirmReducer(state, action));
  return {
    values,
    get state() {
      return state;
    },
    sourceStart: () => send({ type: "sourceStart" }),
    /** 새 출처 응답 도착: 선택 출처가 새 출처로 바뀐다 */
    sourceArrives: () => {
      send({ type: "sourceDone", changed: true });
      values.source_id = NEW;
    },
    openConfirm: () => {
      if (state.sourceCreating > 0) return send({ type: "open", snapshot: { input: { ...values }, body: {} as never } });
      const input = { ...values };
      const validated = validatePriceInput(input, { mode: "create", needsQuantity: false });
      if (!validated.ok) throw new Error("invalid");
      return send({ type: "open", snapshot: { input, body: validated.value } });
    },
    summarySource: () => {
      const body = state.snapshot?.body;
      if (!body) return null;
      return priceSummary(body, { source: sources.find((s) => s.id === body.source_id) }).find((row) => row.label === "출처")?.value;
    },
  };
}

describe("확인 단계 스냅숏 (T08 리뷰 S1-R1)", () => {
  it("순서 1: 새 출처 응답이 확인 전에 끝나면 확인·저장 모두 새 출처", () => {
    const h = harness();
    h.sourceStart();
    h.openConfirm(); // 진행 중에는 확인이 열리지 않는다
    expect(h.state.step).toBe("edit");
    expect(h.state.notice).toBe(CONFIRM_MESSAGES.sourceCreating);
    expect(inputToSave(h.state)).toBeNull();
    h.sourceArrives();
    expect(h.state.notice).toBeNull();
    h.openConfirm();
    expect(h.state.step).toBe("confirm");
    expect(h.summarySource()).toBe("전단지 · 새 전단");
    expect(inputToSave(h.state)?.source_id).toBe(NEW);
  });

  it("순서 2: 확인을 연 뒤 늦게 끝나면 확인을 닫고 저장할 수 없다. 다시 확인하면 요약과 저장이 같은 새 출처", () => {
    const h = harness();
    h.openConfirm();
    expect(h.summarySource()).toBe("전단지 · 기존 전단");
    // 확인 단계에서 요청이 시작돼 늦게 끝나는 경우(예: 열려 있던 만들기 창)
    h.sourceStart();
    expect(inputToSave(h.state)?.source_id).toBe(OLD); // 아직 응답 전: 스냅숏 그대로
    h.sourceArrives();
    expect(h.state.step).toBe("edit");
    expect(h.state.notice).toBe(CONFIRM_MESSAGES.changed);
    expect(inputToSave(h.state)).toBeNull(); // 저장 호출이 나가지 않는다
    h.openConfirm();
    expect(h.summarySource()).toBe("전단지 · 새 전단");
    expect(inputToSave(h.state)?.source_id).toBe(NEW);
  });

  it("확인 단계에서 스냅숏은 현재 입력이 바뀌어도 그대로다(저장 = 요약)", () => {
    const h = harness();
    h.openConfirm();
    h.values.source_id = NEW; // 확인 뒤 상태가 바뀐다고 해도
    expect(inputToSave(h.state)?.source_id).toBe(OLD);
    expect(h.summarySource()).toBe("전단지 · 기존 전단");
  });

  it("실패한 출처 요청은 확인을 닫지 않는다", () => {
    const h = harness();
    h.openConfirm();
    h.sourceStart();
    expect(confirmReducer(h.state, { type: "sourceDone", changed: false })).toMatchObject({ step: "confirm", sourceCreating: 0 });
  });
});
