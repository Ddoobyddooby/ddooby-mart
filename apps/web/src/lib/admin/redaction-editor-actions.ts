/**
 * 가림 편집기의 서버 호출 흐름(저장·해제·다시 불러오기). 화면(React)과 따로 두어 호출 수를 테스트로 확인한다.
 * - 막힌 상태(사진 미로드·충돌·확인 대상 불일치)에서는 요청을 보내지 않고 false를 돌려준다
 * - 409 redaction_mismatch는 자동 재시도하지 않는다
 */
import type { CollectionsApi, RedactionApi } from "@/lib/admin/collections-client";
import type { AdminCollectionImage } from "@/lib/admin/collections-types";
import { buildPutBody, classifyRedactionFailure } from "@/lib/admin/redaction";
import { saveBlocker, type EditorAction, type EditorState } from "@/lib/admin/redaction-editor-state";

export type EditorContext = {
  redactionApi: Pick<RedactionApi, "putRedaction" | "deleteRedaction">;
  collectionsApi: Pick<CollectionsApi, "get">;
  collectionId: string;
  imageId: string;
  dispatch: (action: EditorAction) => void;
  /** 서버가 돌려준 이미지 항목(갤러리 갱신용) */
  onImage: (image: AdminCollectionImage) => void;
};

/** 저장. 요청을 보냈으면 true. */
export async function performSave(state: EditorState, ctx: EditorContext): Promise<boolean> {
  if (saveBlocker(state) !== null) return false;
  const built = buildPutBody(state.boxes, state.noPii, state.saved?.id ?? null);
  if (!built.ok) return false;
  ctx.dispatch({ type: "saveStart" });
  const result = await ctx.redactionApi.putRedaction(ctx.collectionId, ctx.imageId, built.body);
  if (!result.ok) {
    ctx.dispatch({ type: "failed", failure: classifyRedactionFailure(result.status, result.error) });
    return true;
  }
  if (!result.data.redaction) {
    ctx.dispatch({ type: "failed", failure: { kind: "uncertain", message: "저장 결과를 확인하지 못했어요. ‘현재 상태 다시 불러오기’로 확인해 주세요." } });
    return true;
  }
  ctx.onImage(result.data);
  ctx.dispatch({ type: "saved", redaction: result.data.redaction });
  return true;
}

/** 해제. 확인(removing)을 연 가린 본 id로만 보낸다. 요청을 보냈으면 true. */
export async function performRemove(state: EditorState, ctx: EditorContext): Promise<boolean> {
  const target = state.removing;
  if (state.phase !== "editing" || !state.saved || target === null || target !== state.saved.id) return false;
  ctx.dispatch({ type: "deleteStart" });
  const result = await ctx.redactionApi.deleteRedaction(ctx.collectionId, ctx.imageId, target);
  if (!result.ok) {
    ctx.dispatch({ type: "failed", failure: classifyRedactionFailure(result.status, result.error) });
    return true;
  }
  ctx.onImage(result.data);
  ctx.dispatch({ type: "removed" });
  return true;
}

/**
 * 사용자가 고른 다시 불러오기: 서버의 현재 상태로 바꾸고 화면의 미저장 상자는 버린다.
 * 조회 중에는 편집·저장·해제가 잠겨(phase reloading) 늦게 온 응답이 새 작업을 덮을 수 없다.
 * 충돌이거나 저장 결과가 불명일 때만 시작한다.
 */
export async function performReload(state: EditorState, ctx: EditorContext): Promise<boolean> {
  if (state.phase !== "conflict" && !(state.phase === "editing" && state.failure?.kind === "uncertain")) return false;
  ctx.dispatch({ type: "reloadStart" });
  const result = await ctx.collectionsApi.get(ctx.collectionId);
  const image = result.ok ? result.data.images?.find((item) => item.id === ctx.imageId) : undefined;
  if (!image) {
    ctx.dispatch({ type: "failed", failure: { kind: "uncertain", message: "현재 상태를 불러오지 못했어요. 잠시 뒤 다시 불러오기를 눌러 주세요." } });
    return false;
  }
  ctx.onImage(image);
  ctx.dispatch({ type: "reloaded", redaction: image.redaction ?? null });
  return true;
}
