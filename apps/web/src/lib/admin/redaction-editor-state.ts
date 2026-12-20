/**
 * 가림 편집기 상태(순수 리듀서). 화면은 이 상태만 그린다.
 * - 409 redaction_mismatch(conflict): 자동 재시도·덮어쓰기 금지. 사용자가 '다시 불러오기'를 골라야 풀린다
 * - 저장·해제 중에는 상자를 고칠 수 없다(응답이 오기 전 값이 바뀌어 서버 결과와 어긋나지 않게)
 * - 상자 좌표는 이 상태에만 있고 로그·URL·localStorage로 내보내지 않는다
 */
import type { Redaction } from "@/lib/admin/collections-types";
import { addBox, removeBox, type Box } from "@/lib/admin/redaction-geometry";
import { buildPutBody, type RedactionFailure } from "@/lib/admin/redaction";

export type EditorPhase = "editing" | "saving" | "deleting" | "conflict";

export type EditorState = {
  boxes: Box[];
  noPii: boolean;
  /** 서버에 있는 가린 본(화면이 알고 있는 현재 값). 저장·해제의 base_redaction_id */
  saved: Redaction | null;
  phase: EditorPhase;
  /** 마지막 실패(충돌 포함). 성공하면 지운다 */
  failure: RedactionFailure | null;
  /** 저장·해제가 성공했을 때 안내 */
  notice: "saved" | "removed" | "reloaded" | null;
};

export type EditorAction =
  | { type: "add"; box: Box | null }
  | { type: "remove"; index: number }
  | { type: "replace"; index: number; box: Box }
  | { type: "clear" }
  | { type: "noPii"; value: boolean }
  | { type: "saveStart" }
  | { type: "deleteStart" }
  | { type: "saved"; redaction: Redaction }
  | { type: "removed" }
  | { type: "failed"; failure: RedactionFailure }
  /** 사용자가 '현재 상태 다시 불러오기'를 골랐고 서버 상태(없으면 null)를 받았다 */
  | { type: "reloaded"; redaction: Redaction | null };

export function initialEditorState(saved: Redaction | null): EditorState {
  return { boxes: saved ? saved.boxes.map((box) => ({ ...box })) : [], noPii: saved?.no_pii_confirmed ?? false, saved, phase: "editing", failure: null, notice: null };
}

export function editorReducer(state: EditorState, action: EditorAction): EditorState {
  const locked = state.phase !== "editing";
  switch (action.type) {
    case "add":
      return locked ? state : { ...state, boxes: addBox(state.boxes, action.box), noPii: false, notice: null, failure: null };
    case "remove":
      return locked ? state : { ...state, boxes: removeBox(state.boxes, action.index), notice: null, failure: null };
    case "replace":
      return locked ? state : { ...state, boxes: state.boxes.map((box, i) => (i === action.index ? action.box : box)), notice: null };
    case "clear":
      return locked ? state : { ...state, boxes: [], notice: null, failure: null };
    case "noPii":
      // 상자가 있으면 '가릴 정보 없음'은 모순(서버 422 no_pii_with_boxes)이라 켤 수 없다
      return locked || state.boxes.length > 0 ? state : { ...state, noPii: action.value, notice: null, failure: null };
    case "saveStart": {
      if (locked || !buildPutBody(state.boxes, state.noPii, state.saved?.id ?? null).ok) return state;
      return { ...state, phase: "saving", failure: null, notice: null };
    }
    case "deleteStart":
      return locked || !state.saved ? state : { ...state, phase: "deleting", failure: null, notice: null };
    case "saved":
      return { ...initialEditorState(action.redaction), notice: "saved" };
    case "removed":
      return { ...initialEditorState(null), notice: "removed" };
    case "failed":
      // 충돌은 멈춘다(편집·재시도 잠금). 그 밖의 실패는 그대로 두고 다시 시도하게 한다(상자는 지우지 않는다)
      return { ...state, phase: action.failure.kind === "conflict" ? "conflict" : "editing", failure: action.failure, notice: null };
    case "reloaded":
      return { ...initialEditorState(action.redaction), notice: "reloaded" };
  }
}

/** 저장 버튼을 누를 수 있는지와 못 누르는 이유(안내용). */
export function saveBlocker(state: EditorState): "locked" | "need_confirm" | null {
  if (state.phase !== "editing") return "locked";
  const built = buildPutBody(state.boxes, state.noPii, state.saved?.id ?? null);
  if (!built.ok) return built.problem === "need_confirm" ? "need_confirm" : "locked";
  return null;
}
