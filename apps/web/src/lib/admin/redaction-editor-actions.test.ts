import { describe, expect, it, vi } from "vitest";

import type { AdminCollectionImage, Redaction } from "./collections-types";
import { performReload, performRemove, performSave, type EditorContext } from "./redaction-editor-actions";
import { CONFLICT_MESSAGE } from "./redaction";
import { editorReducer, initialEditorState, type EditorAction, type EditorState } from "./redaction-editor-state";

const C = "11111111-1111-4111-8111-111111111111";
const I = "33333333-3333-4333-8333-000000000001";
const box = { x: 0.1, y: 0.2, width: 0.3, height: 0.1 };
const redaction = (id: string, over: Partial<Redaction> = {}): Redaction => ({ id, boxes: [box], no_pii_confirmed: false, redacted_at: "t", redacted_by_name: null, ...over });
const imageWith = (r: Redaction | null) => ({ id: I, redaction: r, ai_ready: r !== null }) as unknown as AdminCollectionImage;
const ok = <T,>(data: T) => ({ ok: true as const, status: 200, data });
const fail = (status: number | null, type?: string) => ({ ok: false as const, status, error: type ? { code: "CONFLICT", details: [{ loc: [], message: "", type }] } : null });

/** 리듀서를 실제로 돌리면서 호출 수를 센다. */
function harness(initial: EditorState, responses: { put?: () => unknown; del?: () => unknown; get?: () => unknown } = {}) {
  let state = initial;
  const dispatch = vi.fn((action: EditorAction) => {
    state = editorReducer(state, action);
  });
  const put = vi.fn(async () => (responses.put ? responses.put() : ok(imageWith(redaction("r-new")))));
  const del = vi.fn(async () => (responses.del ? responses.del() : ok(imageWith(null))));
  const get = vi.fn(async () => (responses.get ? responses.get() : ok({ images: [imageWith(redaction("r-b"))] })));
  const onImage = vi.fn();
  const ctx = {
    redactionApi: { putRedaction: put, deleteRedaction: del },
    collectionsApi: { get },
    collectionId: C,
    imageId: I,
    dispatch,
    onImage,
  } as unknown as EditorContext;
  return { ctx, put, del, get, onImage, dispatch, state: () => state, set: (next: EditorState) => (state = next) };
}

describe("performSave — 사진이 보이지 않으면 PUT을 보내지 않는다", () => {
  it("로드 전·실패 중에는 0번, 로드되면 1번", async () => {
    for (const image of ["loading", "failed"] as const) {
      const s = editorReducer(initialEditorState(null, image), { type: "noPii", value: true });
      const h = harness(s);
      expect(await performSave(h.state(), h.ctx)).toBe(false);
      expect(h.put).not.toHaveBeenCalled();
    }
    const h = harness(initialEditorState(null, "failed"));
    h.set(editorReducer(editorReducer(h.state(), { type: "imageRetry" }), { type: "imageLoaded" }));
    h.set(editorReducer(h.state(), { type: "noPii", value: true }));
    expect(await performSave(h.state(), h.ctx)).toBe(true);
    expect(h.put).toHaveBeenCalledTimes(1);
    expect(h.state().saved?.id).toBe("r-new");
  });

  it("저장 본문은 서버 상자를 보존하고 현재 가린 본 id를 base로 보낸다", async () => {
    const thin = { x: 0.55, y: 0.31, width: 0.25, height: 0.004 };
    const h = harness(initialEditorState({ ...redaction("r1"), boxes: [box, thin] }, "ready"));
    await performSave(h.state(), h.ctx);
    expect(h.put).toHaveBeenCalledWith(C, I, { boxes: [box, thin], no_pii_confirmed: false, base_redaction_id: "r1" });
  });

  it("409는 한 번만 보내고 자동 재시도하지 않으며 충돌로 잠근다", async () => {
    const h = harness(initialEditorState(redaction("r1"), "ready"), { put: () => fail(409, "redaction_mismatch") });
    await performSave(h.state(), h.ctx);
    expect(h.put).toHaveBeenCalledTimes(1);
    expect(h.state().phase).toBe("conflict");
    expect(h.state().failure?.message).toBe(CONFLICT_MESSAGE);
    expect(await performSave(h.state(), h.ctx)).toBe(false);
    expect(h.put).toHaveBeenCalledTimes(1);
  });

  it("연결이 끊기면 결과 불명(uncertain)이고 편집은 계속할 수 있다", async () => {
    const h = harness(initialEditorState(redaction("r1"), "ready"), { put: () => fail(null) });
    await performSave(h.state(), h.ctx);
    expect(h.state().failure?.kind).toBe("uncertain");
    expect(h.state().phase).toBe("editing");
  });
});

describe("performRemove — 확인을 연 가린 본에만 적용된다", () => {
  it("확인 없이는 DELETE 0번", async () => {
    const h = harness(initialEditorState(redaction("r1"), "ready"));
    expect(await performRemove(h.state(), h.ctx)).toBe(false);
    expect(h.del).not.toHaveBeenCalled();
  });

  it("확인 뒤에는 그 id로 1번", async () => {
    const h = harness(editorReducer(initialEditorState(redaction("r1"), "ready"), { type: "askRemove" }));
    expect(await performRemove(h.state(), h.ctx)).toBe(true);
    expect(h.del).toHaveBeenCalledTimes(1);
    expect(h.del).toHaveBeenCalledWith(C, I, "r1");
    expect(h.state().saved).toBeNull();
  });

  it("A에서 연 확인은 저장 409→다시 불러오기(B) 뒤 B를 지울 수 없다", async () => {
    const h = harness(editorReducer(initialEditorState(redaction("r-a"), "ready"), { type: "askRemove" }), { put: () => fail(409, "redaction_mismatch") });
    await performSave(h.state(), h.ctx); // 노출된 확인은 저장 시작과 함께 닫힌다
    h.set(editorReducer(h.state(), { type: "noPii", value: false }));
    await performReload(h.state(), h.ctx);
    expect(h.state().saved?.id).toBe("r-b");
    expect(h.state().removing).toBeNull();
    expect(await performRemove(h.state(), h.ctx)).toBe(false);
    expect(h.del).not.toHaveBeenCalled();
  });

  it("확인을 연 채 서버 상태가 바뀌어도(reloaded) 예전 확인 id로는 보내지 않는다", async () => {
    let s = editorReducer(initialEditorState(redaction("r-a"), "ready"), { type: "askRemove" });
    s = { ...s, saved: redaction("r-b") }; // 방어: 확인 대상과 저장본이 어긋난 상태
    const h = harness(s);
    expect(await performRemove(h.state(), h.ctx)).toBe(false);
    expect(h.del).not.toHaveBeenCalled();
  });
});

describe("performSave — 이미 상자가 있어도 사진이 보이지 않으면 PUT 0번(재리뷰 권장)", () => {
  it("유효한 상자 두 개 + 로드 전·실패는 0번, 로드되면 1번", async () => {
    const two = { ...redaction("r1"), boxes: [box, { ...box, x: 0.6 }] };
    for (const image of ["loading", "failed"] as const) {
      const h = harness(initialEditorState(two, image));
      h.set(editorReducer(h.state(), { type: "add", box: { ...box, y: 0.7 } })); // 막혀서 무시
      expect(await performSave(h.state(), h.ctx)).toBe(false);
      expect(h.put).not.toHaveBeenCalled();
    }
    const ready = harness(initialEditorState(two, "loading"));
    ready.set(editorReducer(ready.state(), { type: "imageLoaded" }));
    expect(await performSave(ready.state(), ready.ctx)).toBe(true);
    expect(ready.put).toHaveBeenCalledTimes(1);
  });

  it("일반 상자만 옮겨도 얇은 상자가 함께 저장된다", async () => {
    const thin = { x: 0.55, y: 0.31, width: 0.25, height: 0.004 };
    const h = harness(initialEditorState({ ...redaction("r1"), boxes: [box, thin] }, "ready"));
    h.set(editorReducer(h.state(), { type: "replace", index: 0, box: { ...box, x: 0.2 } }));
    await performSave(h.state(), h.ctx);
    expect(h.put).toHaveBeenCalledWith(C, I, { boxes: [{ ...box, x: 0.2 }, thin], no_pii_confirmed: false, base_redaction_id: "r1" });
  });
});

describe("조회(다시 불러오기) 중에는 잠기고 늦은 응답이 새 작업을 덮지 못한다", () => {
  it("결과 불명 → 조회 보류 중 편집·저장·해제·재조회가 모두 막히고, 응답은 한 번만 반영된다", async () => {
    let release!: (value: unknown) => void;
    const pending = new Promise((resolve) => (release = resolve));
    const h = harness(initialEditorState(redaction("r-a"), "ready"), { put: () => fail(null), get: () => pending });
    h.set(editorReducer(h.state(), { type: "noPii", value: false }));
    h.set(editorReducer(h.state(), { type: "add", box: { ...box, y: 0.7 } }));
    await performSave(h.state(), h.ctx); // 연결 끊김 → uncertain
    expect(h.state().failure?.kind).toBe("uncertain");
    expect(h.put).toHaveBeenCalledTimes(1);

    const reload = performReload(h.state(), h.ctx); // GET 보류
    expect(h.state().phase).toBe("reloading");
    // 조회 중: 추가·저장·해제·두 번째 조회 모두 무시
    h.set(editorReducer(h.state(), { type: "add", box }));
    expect(h.state().boxes).toHaveLength(2);
    expect(await performSave(h.state(), h.ctx)).toBe(false);
    expect(await performRemove(h.state(), h.ctx)).toBe(false);
    expect(await performReload(h.state(), h.ctx)).toBe(false);
    expect(h.put).toHaveBeenCalledTimes(1);
    expect(h.get).toHaveBeenCalledTimes(1);

    release(ok({ images: [imageWith(redaction("r-b"))] }));
    expect(await reload).toBe(true);
    expect(h.state().saved?.id).toBe("r-b");
    expect(h.state().phase).toBe("editing");
  });

  it("조회가 실패하면 충돌이었던 경우 잠금이 유지되고, 불명이었던 경우 편집으로 돌아간다", async () => {
    const c = harness(editorReducer(initialEditorState(redaction("r-a"), "ready"), { type: "failed", failure: { kind: "conflict", message: "m" } }), { get: () => fail(null) });
    await performReload(c.state(), c.ctx);
    expect(c.state().phase).toBe("conflict");
    const u = harness(editorReducer(initialEditorState(redaction("r-a"), "ready"), { type: "failed", failure: { kind: "uncertain", message: "m" } }), { get: () => fail(null) });
    await performReload(u.state(), u.ctx);
    expect(u.state().phase).toBe("editing");
    expect(u.state().failure?.kind).toBe("uncertain");
  });

  it("충돌도 불명도 아닐 때는 조회를 시작하지 않는다", async () => {
    const h = harness(initialEditorState(redaction("r-a"), "ready"));
    expect(await performReload(h.state(), h.ctx)).toBe(false);
    expect(h.get).not.toHaveBeenCalled();
  });
});

describe("performReload", () => {
  it("서버 상태로 바꾼다", async () => {
    const h = harness(editorReducer(initialEditorState(redaction("r-a"), "ready"), { type: "failed", failure: { kind: "conflict", message: "m" } }));
    expect(await performReload(h.state(), h.ctx)).toBe(true);
    expect(h.state().phase).toBe("editing");
    expect(h.state().saved?.id).toBe("r-b");
    expect(h.onImage).toHaveBeenCalled();
  });

  it("불러오기가 실패하면 충돌 잠금을 유지한다", async () => {
    const h = harness(editorReducer(initialEditorState(redaction("r-a"), "ready"), { type: "failed", failure: { kind: "conflict", message: "m" } }), { get: () => fail(503) });
    expect(await performReload(h.state(), h.ctx)).toBe(false);
    expect(h.state().phase).toBe("conflict");
  });
});
