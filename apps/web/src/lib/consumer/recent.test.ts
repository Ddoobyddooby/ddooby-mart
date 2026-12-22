import { afterEach, describe, expect, it, vi } from "vitest";

import { listRecent, newestFirst } from "./recent";

const item = (id: string, viewed_at: number) => ({ product_id: id, name: "양파", spec: "1kg", category_code: "vegetables", viewed_at });

describe("최근 조회", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("최근에 연 순서, 손상된 값은 버린다", () => {
    expect(newestFirst([item("a", 1), null, { product_id: "x" }, item("b", 3), item("c", 2)]).map((v) => v.product_id)).toEqual(["b", "c", "a"]);
  });

  it("저장소가 없거나 열기를 거부하면 '사용할 수 없음'(빈 목록이 아니다)", async () => {
    expect(await listRecent()).toEqual({ ok: false, reason: "unavailable" }); // node에는 indexedDB가 없다
    vi.stubGlobal("indexedDB", { open: () => { throw new DOMException("denied", "SecurityError"); } });
    expect(await listRecent()).toEqual({ ok: false, reason: "unavailable" });
  });

  it("열렸지만 읽지 못하면 '실패'", async () => {
    const db = { transaction: () => { throw new DOMException("gone", "InvalidStateError"); } };
    vi.stubGlobal("indexedDB", {
      open: () => {
        const request: Record<string, unknown> = { result: db };
        queueMicrotask(() => (request.onsuccess as () => void)());
        return request;
      },
    });
    expect(await listRecent()).toEqual({ ok: false, reason: "failed" });
  });
});
