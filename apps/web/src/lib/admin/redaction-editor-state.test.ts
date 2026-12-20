import { describe, expect, it } from "vitest";

import type { Redaction } from "./collections-types";
import { buildPutBody } from "./redaction";
import { editorReducer, initialEditorState, saveBlocker, type EditorState } from "./redaction-editor-state";
import { CONFLICT_MESSAGE } from "./redaction";

const box = { x: 0.1, y: 0.2, width: 0.3, height: 0.1 };
const saved: Redaction = { id: "r1", boxes: [box], no_pii_confirmed: false, redacted_at: "t", redacted_by_name: null };
const conflict = { kind: "conflict", message: CONFLICT_MESSAGE } as const;

describe("편집기 상태", () => {
  it("사진이 로드되기 전·실패 중에는 편집·확인·저장이 모두 막힌다", () => {
    for (const image of ["loading", "failed"] as const) {
      const s = initialEditorState(null, image);
      expect(editorReducer(s, { type: "add", box })).toBe(s);
      expect(editorReducer(s, { type: "noPii", value: true })).toBe(s);
      expect(editorReducer(s, { type: "saveStart" })).toBe(s);
      expect(saveBlocker(s)).toBe("image");
    }
  });

  it("실패한 사진은 다시 시도(imageRetry)로만 loading으로 돌아가고, 로드되면 풀린다", () => {
    let s = initialEditorState(null, "loading");
    s = editorReducer(s, { type: "imageFailed" });
    expect(editorReducer(s, { type: "imageLoaded" }).image).toBe("ready");
    s = editorReducer(s, { type: "imageRetry" });
    expect(s.image).toBe("loading");
    s = editorReducer(s, { type: "imageLoaded" });
    expect(saveBlocker(editorReducer(s, { type: "noPii", value: true }))).toBeNull();
  });

  it("서버에서 읽은 아주 얇은 상자도 상자 목록에 남고 저장 본문에 그대로 들어간다", () => {
    const thin = { x: 0.55, y: 0.31, width: 0.25, height: 0.004 };
    const s = initialEditorState({ ...saved, boxes: [box, thin] }, "ready");
    expect(saveBlocker(s)).toBeNull();
    const b = buildPutBody(s.boxes, s.noPii, "r1");
    expect(b.ok && b.body.boxes).toEqual([box, thin]);
  });

  it("해제 확인은 연 시점의 가린 본 id에 묶인다: 충돌→다시 불러오기(B) 뒤에는 확인이 닫혀 있다", () => {
    let s = editorReducer(initialEditorState(saved, "ready"), { type: "askRemove" });
    expect(s.removing).toBe("r1");
    s = editorReducer(editorReducer(s, { type: "saveStart" }), { type: "failed", failure: conflict });
    expect(s.removing).toBeNull();
    s = editorReducer(s, { type: "reloaded", redaction: { ...saved, id: "r2" } });
    expect(s.removing).toBeNull();
    expect(editorReducer(s, { type: "deleteStart" })).toBe(s);
  });

  it("다시 불러오기가 실패해도 충돌 잠금은 풀리지 않는다", () => {
    let s = editorReducer(initialEditorState(saved, "ready"), { type: "failed", failure: conflict });
    s = editorReducer(s, { type: "failed", failure: { kind: "uncertain", message: "x" } });
    expect(s.phase).toBe("conflict");
  });

  it("상자 0개 저장은 확인 체크가 켜져야 한다", () => {
    const s = initialEditorState(null, "ready");
    expect(saveBlocker(s)).toBe("need_confirm");
    expect(saveBlocker(editorReducer(s, { type: "noPii", value: true }))).toBeNull();
  });

  it("상자를 그리면 '가릴 정보 없음' 확인은 꺼지고 다시 켤 수 없다", () => {
    let s = editorReducer(initialEditorState(null, "ready"), { type: "noPii", value: true });
    s = editorReducer(s, { type: "add", box });
    expect(s.noPii).toBe(false);
    expect(editorReducer(s, { type: "noPii", value: true }).noPii).toBe(false);
    expect(saveBlocker(s)).toBeNull();
  });

  it("지우기·전체 지우기", () => {
    let s = initialEditorState(null, "ready");
    s = editorReducer(s, { type: "add", box });
    s = editorReducer(s, { type: "add", box: { ...box, x: 0.5 } });
    s = editorReducer(s, { type: "remove", index: 0 });
    expect(s.boxes.map((b) => b.x)).toEqual([0.5]);
    expect(editorReducer(s, { type: "clear" }).boxes).toEqual([]);
  });

  it("저장 중에는 편집할 수 없다", () => {
    let s = editorReducer(editorReducer(initialEditorState(null, "ready"), { type: "add", box }), { type: "saveStart" });
    expect(s.phase).toBe("saving");
    s = editorReducer(s, { type: "add", box });
    expect(s.boxes).toHaveLength(1);
    expect(saveBlocker(s)).toBe("locked");
  });

  it("저장하면 서버 결과가 기준이 된다(saved·base id)", () => {
    const s = editorReducer(editorReducer(initialEditorState(null, "ready"), { type: "add", box }), { type: "saveStart" });
    const done = editorReducer(s, { type: "saved", redaction: saved });
    expect(done.saved?.id).toBe("r1");
    expect(done.phase).toBe("editing");
    expect(done.notice).toBe("saved");
  });

  it("409 충돌은 멈춘다: 편집·저장·해제 모두 잠기고 상자는 그대로 남는다", () => {
    let s: EditorState = editorReducer(initialEditorState(saved, "ready"), { type: "add", box: { ...box, x: 0.6 } });
    s = editorReducer(editorReducer(s, { type: "saveStart" }), { type: "failed", failure: conflict });
    expect(s.phase).toBe("conflict");
    expect(s.boxes).toHaveLength(2);
    expect(editorReducer(s, { type: "saveStart" })).toBe(s);
    expect(editorReducer(s, { type: "deleteStart" })).toBe(s);
    expect(editorReducer(s, { type: "add", box })).toBe(s);
    expect(saveBlocker(s)).toBe("locked");
  });

  it("충돌은 사용자가 다시 불러올 때만 풀리고, 서버 상태로 바뀐다", () => {
    let s: EditorState = editorReducer(initialEditorState(saved, "ready"), { type: "failed", failure: conflict });
    s = editorReducer(s, { type: "reloaded", redaction: { ...saved, id: "r2", boxes: [] , no_pii_confirmed: true } });
    expect(s.phase).toBe("editing");
    expect(s.saved?.id).toBe("r2");
    expect(s.boxes).toEqual([]);
    expect(s.noPii).toBe(true);
    expect(s.notice).toBe("reloaded");
  });

  it("그 밖의 실패(503 등)는 상자를 지우지 않고 다시 시도할 수 있다", () => {
    let s = editorReducer(editorReducer(initialEditorState(null, "ready"), { type: "add", box }), { type: "saveStart" });
    s = editorReducer(s, { type: "failed", failure: { kind: "busy", message: "잠시" } });
    expect(s.phase).toBe("editing");
    expect(s.boxes).toHaveLength(1);
    expect(saveBlocker(s)).toBeNull();
  });

  it("해제는 저장본이 있을 때만, 성공하면 빈 상태", () => {
    const none = initialEditorState(null, "ready");
    expect(editorReducer(none, { type: "deleteStart" })).toBe(none);
    const s = editorReducer(editorReducer(initialEditorState(saved, "ready"), { type: "deleteStart" }), { type: "removed" });
    expect(s.saved).toBeNull();
    expect(s.boxes).toEqual([]);
    expect(s.notice).toBe("removed");
  });
});
