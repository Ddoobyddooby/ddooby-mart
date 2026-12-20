/**
 * 가림 편집기 상태(순수 리듀서). 화면은 이 상태만 그린다.
 * - 사진(display)이 화면에 로드되기 전·실패 중에는 편집·확인·저장을 모두 막는다(보지 못한 사진을 가림 완료로 만들 수 없다)
 * - 409 redaction_mismatch(conflict): 자동 재시도·덮어쓰기 금지. 사용자가 '다시 불러오기'를 골라야 풀린다
 * - 저장·해제·다시 불러오는 중에는 상자를 고칠 수 없다(응답이 오기 전 값이 바뀌어 서버 결과와 어긋나지 않게, 늦게 온 조회 응답이
 *   새 편집·저장 결과를 덮지 못하게 조회도 같은 잠금에 넣는다)
 * - 해제 확인(removing)은 확인을 연 시점의 가린 본 id에 묶인다. 저장·충돌·다시 불러오기로 바뀌면 닫는다
 * - 상자 좌표는 이 상태에만 있고 로그·URL·localStorage로 내보내지 않는다
 */
import type { Redaction } from "@/lib/admin/collections-types";
import { addBox, removeBox, type Box } from "@/lib/admin/redaction-geometry";
import { buildPutBody, type RedactionFailure } from "@/lib/admin/redaction";

export type EditorPhase = "editing" | "saving" | "deleting" | "reloading" | "conflict";
export type ImageLoad = "loading" | "ready" | "failed";

export type EditorState = {
  boxes: Box[];
  noPii: boolean;
  /** 서버에 있는 가린 본(화면이 알고 있는 현재 값). 저장·해제의 base_redaction_id */
  saved: Redaction | null;
  phase: EditorPhase;
  /** 보기용 사진이 화면에 실제로 그려졌는지 */
  image: ImageLoad;
  /** 다시 불러오기를 시작하기 전의 단계(실패하면 여기로 돌아간다. 충돌이면 충돌 잠금 유지) */
  reloadFrom: "editing" | "conflict" | null;
  /** 해제 확인이 열려 있으면 그 확인이 가리키는 가린 본 id */
  removing: string | null;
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
  | { type: "imageLoaded" }
  | { type: "imageFailed" }
  | { type: "imageRetry" }
  | { type: "askRemove" }
  | { type: "cancelRemove" }
  | { type: "reloadStart" }
  | { type: "saveStart" }
  | { type: "deleteStart" }
  | { type: "saved"; redaction: Redaction }
  | { type: "removed" }
  | { type: "failed"; failure: RedactionFailure }
  /** 사용자가 '현재 상태 다시 불러오기'를 골랐고 서버 상태(없으면 null)를 받았다 */
  | { type: "reloaded"; redaction: Redaction | null };

export function initialEditorState(saved: Redaction | null, image: ImageLoad = "loading"): EditorState {
  return {
    boxes: saved ? saved.boxes.map((box) => ({ ...box })) : [],
    noPii: saved?.no_pii_confirmed ?? false,
    saved,
    phase: "editing",
    image,
    reloadFrom: null,
    removing: null,
    failure: null,
    notice: null,
  };
}

/** 새 서버 상태로 바꾼다. 사진 로드 상태는 그대로 이어 간다. */
const fresh = (state: EditorState, saved: Redaction | null, notice: EditorState["notice"]): EditorState => ({ ...initialEditorState(saved, state.image), notice });

export function editorReducer(state: EditorState, action: EditorAction): EditorState {
  // 상자·확인을 고치는 동작은 편집 중이고 사진이 보일 때만
  const locked = state.phase !== "editing" || state.image !== "ready";
  switch (action.type) {
    case "add":
      return locked ? state : { ...state, boxes: addBox(state.boxes, action.box), noPii: false, removing: null, notice: null, failure: null };
    case "remove":
      return locked ? state : { ...state, boxes: removeBox(state.boxes, action.index), removing: null, notice: null, failure: null };
    case "replace":
      return locked ? state : { ...state, boxes: state.boxes.map((box, i) => (i === action.index ? action.box : box)), removing: null, notice: null };
    case "clear":
      return locked ? state : { ...state, boxes: [], removing: null, notice: null, failure: null };
    case "noPii":
      // 상자가 있으면 '가릴 정보 없음'은 모순(서버 422 no_pii_with_boxes)이라 켤 수 없다
      return locked || state.boxes.length > 0 ? state : { ...state, noPii: action.value, removing: null, notice: null, failure: null };
    case "imageLoaded":
      return state.image === "ready" ? state : { ...state, image: "ready" };
    case "imageFailed":
      return state.image === "failed" ? state : { ...state, image: "failed" };
    case "imageRetry":
      return state.image === "failed" ? { ...state, image: "loading" } : state;
    case "askRemove":
      return state.phase !== "editing" || !state.saved ? state : { ...state, removing: state.saved.id, failure: null, notice: null };
    case "cancelRemove":
      return state.removing === null ? state : { ...state, removing: null };
    case "reloadStart":
      // 충돌이거나 저장 결과가 불명일 때만(편집 중 임의로 덮어쓰지 않는다)
      if (state.phase === "conflict" || (state.phase === "editing" && state.failure?.kind === "uncertain")) return { ...state, phase: "reloading", reloadFrom: state.phase, removing: null };
      return state;
    case "saveStart":
      if (saveBlocker(state) !== null) return state;
      return { ...state, phase: "saving", removing: null, failure: null, notice: null };
    case "deleteStart":
      // 확인을 연 가린 본이 지금도 같은 것일 때만
      if (state.phase !== "editing" || !state.saved || state.removing !== state.saved.id) return state;
      return { ...state, phase: "deleting", removing: null, failure: null, notice: null };
    case "saved":
      return fresh(state, action.redaction, "saved");
    case "removed":
      return fresh(state, null, "removed");
    case "failed": {
      // 충돌은 멈춘다(편집·재시도 잠금, 다시 불러오기 실패로도 풀리지 않는다). 그 밖의 실패는 상자를 지우지 않고 다시 시도하게 한다
      const phase: EditorPhase = action.failure.kind === "conflict" || state.phase === "conflict" || state.reloadFrom === "conflict" ? "conflict" : "editing";
      return { ...state, phase, reloadFrom: null, removing: null, failure: action.failure, notice: null };
    }
    case "reloaded":
      return fresh(state, action.redaction, "reloaded");
  }
}

export type SaveBlocker = "locked" | "image" | "need_confirm" | "invalid_box" | "too_many" | null;

/** 저장 버튼을 누를 수 있는지와 못 누르는 이유(안내용). null이면 저장할 수 있다. */
export function saveBlocker(state: EditorState): SaveBlocker {
  if (state.phase !== "editing") return "locked";
  if (state.image !== "ready") return "image";
  const built = buildPutBody(state.boxes, state.noPii, state.saved?.id ?? null);
  return built.ok ? null : built.problem;
}
