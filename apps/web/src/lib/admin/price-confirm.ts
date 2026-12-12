/**
 * 가격 폼의 확인 단계 상태(T08 리뷰 S1-R1).
 * - 확인을 열 때 검증된 제출 입력·본문을 스냅숏으로 고정하고, 요약과 저장은 그 스냅숏만 쓴다
 * - 새 출처 만들기가 진행 중이면 확인을 열지 않는다
 * - 확인 단계에서 입력이 바뀌면(늦게 끝난 출처 응답 등) 확인을 닫고 다시 확인하게 한다. 그동안 저장할 수 없다
 */
import type { PriceBody } from "@/lib/admin/prices";

export type ConfirmSnapshot = {
  /** 서버 액션에 그대로 보내는 입력(서버 액션이 다시 검증한다) */
  input: Record<string, string>;
  /** 요약을 만드는 검증된 본문 */
  body: PriceBody;
};

export type ConfirmState = {
  step: "edit" | "confirm";
  snapshot: ConfirmSnapshot | null;
  /** 진행 중인 새 출처 만들기 요청 수 */
  sourceCreating: number;
  notice: string | null;
};

export type ConfirmAction =
  | { type: "open"; snapshot: ConfirmSnapshot }
  | { type: "edit"; notice?: string | null }
  | { type: "sourceStart" }
  /** 새 출처 요청이 끝남. changed: 그 응답으로 폼 입력(선택 출처)이 바뀌었는지 */
  | { type: "sourceDone"; changed: boolean };

export const CONFIRM_MESSAGES = {
  changed: "내용이 바뀌었어요. 다시 확인해 주세요.",
  sourceCreating: "새 출처를 만드는 중이에요. 끝난 뒤 확인해 주세요.",
};

export const INITIAL_CONFIRM: ConfirmState = { step: "edit", snapshot: null, sourceCreating: 0, notice: null };

export function confirmReducer(state: ConfirmState, action: ConfirmAction): ConfirmState {
  switch (action.type) {
    case "open":
      if (state.sourceCreating > 0) return { ...state, step: "edit", snapshot: null, notice: CONFIRM_MESSAGES.sourceCreating };
      return { ...state, step: "confirm", snapshot: action.snapshot, notice: null };
    case "edit":
      return { ...state, step: "edit", snapshot: null, notice: action.notice ?? null };
    case "sourceStart":
      return { ...state, sourceCreating: state.sourceCreating + 1 };
    case "sourceDone": {
      const sourceCreating = Math.max(0, state.sourceCreating - 1);
      if (state.step === "confirm" && action.changed) return { step: "edit", snapshot: null, sourceCreating, notice: CONFIRM_MESSAGES.changed };
      return { ...state, sourceCreating, notice: state.notice === CONFIRM_MESSAGES.sourceCreating && sourceCreating === 0 ? null : state.notice };
    }
  }
}

/** 저장 요청에 보낼 입력. 확인 단계의 스냅숏이 있을 때만 있다(없으면 저장하지 않는다). */
export function inputToSave(state: ConfirmState): Record<string, string> | null {
  return state.step === "confirm" && state.snapshot ? state.snapshot.input : null;
}
