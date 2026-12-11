import { describe, expect, it } from "vitest";

import type { Region, Store } from "@/lib/admin/catalog";
import { applyUpdate, focusAfterReload, focusAfterRemoval, focusAfterUpdate, itemVisible, movedOutOfRange } from "@/lib/admin/list-state";

const region = (id: string, active = true): Region => ({ id, code: id, name: id, active });
const A = "aaaaaaaa-0000-4000-8000-000000000001";
const B = "bbbbbbbb-0000-4000-8000-000000000002";

describe("itemVisible: 현재 필터에 맞는지", () => {
  it("활성 필터는 활성만, 비활성 필터는 비활성만, 전체는 모두", () => {
    expect(itemVisible("regions", region("r", false), "active")).toBe(false);
    expect(itemVisible("regions", region("r", true), "active")).toBe(true);
    expect(itemVisible("regions", region("r", true), "inactive")).toBe(false);
    expect(itemVisible("regions", region("r", false), "inactive")).toBe(true);
    expect(itemVisible("regions", region("r", false), "all")).toBe(true);
  });

  it("마트는 지역 필터도 본다", () => {
    const store: Store = { id: "s", regionId: A, regionCode: "a", name: "s", address: null, active: true };
    expect(itemVisible("stores", store, "all", A)).toBe(true);
    expect(itemVisible("stores", store, "all", B)).toBe(false);
    expect(itemVisible("stores", store, "all")).toBe(true);
  });
});

describe("applyUpdate + 포커스", () => {
  const items = [region("r1"), region("r2"), region("r3")];

  it("활성 필터에서 비활성화: 행이 빠지고 포커스는 다음 행의 '수정'", () => {
    const updated = { ...items[1]!, active: false };
    const result = applyUpdate(items, updated, itemVisible("regions", updated, "active"));
    expect(result.items.map((r) => r.id)).toEqual(["r1", "r3"]);
    expect(result.removedIndex).toBe(1);
    expect(focusAfterUpdate(result, "r2", "toggle")).toEqual({ kind: "row", id: "r3", action: "edit" });
  });

  it("비활성 필터에서 마지막 행 재활성화: 이전 행으로", () => {
    const inactive = items.map((r) => ({ ...r, active: false }));
    const updated = { ...inactive[2]!, active: true };
    const result = applyUpdate(inactive, updated, itemVisible("regions", updated, "inactive"));
    expect(result.items.map((r) => r.id)).toEqual(["r1", "r2"]);
    expect(focusAfterUpdate(result, "r3", "toggle")).toEqual({ kind: "row", id: "r2", action: "edit" });
  });

  it("하나뿐인 행이 빠지면 등록 버튼으로", () => {
    const updated = { ...items[0]!, active: false };
    const result = applyUpdate([items[0]!], updated, false);
    expect(result.items).toEqual([]);
    expect(focusAfterUpdate(result, "r1", "toggle")).toEqual({ kind: "create" });
  });

  it("전체 필터: 행은 남고 같은 행의 같은 버튼(재활성화/수정)으로", () => {
    const updated = { ...items[1]!, active: false };
    const result = applyUpdate(items, updated, itemVisible("regions", updated, "all"));
    expect(result.items[1]).toEqual(updated);
    expect(result.removedIndex).toBeNull();
    expect(focusAfterUpdate(result, "r2", "toggle")).toEqual({ kind: "row", id: "r2", action: "toggle" });
    expect(focusAfterUpdate(result, "r2", "edit")).toEqual({ kind: "row", id: "r2", action: "edit" });
  });

  it("목록에 없는 항목은 무시", () => {
    const result = applyUpdate(items, region("zz"), true);
    expect(result.items).toBe(items);
    expect(result.removedIndex).toBeNull();
  });

  it("focusAfterRemoval 경계", () => {
    expect(focusAfterRemoval(["a", "b"], 0)).toBe("a");
    expect(focusAfterRemoval(["a", "b"], 2)).toBe("b");
    expect(focusAfterRemoval([], 0)).toBeNull();
  });
});

describe("다시 받은 뒤 포커스(리뷰 codex S2-R2)", () => {
  const prev = ["r1", "r2", "r3", "r4"];

  it("정렬 이동으로 표시 범위 밖: 원래 자리의 다음 행 '수정', 문구 알림 대상", () => {
    // 21개 중 20개 표시, 첫 행 이름을 정렬상 마지막으로 → 다시 받은 20개에 r1 없음
    const next = ["r2", "r3", "r4", "r21"];
    expect(focusAfterReload(prev, next, { kind: "row", id: "r1", action: "edit" })).toEqual({ kind: "row", id: "r2", action: "edit" });
    expect(movedOutOfRange("r1", true, next)).toBe(true);
  });

  it("마지막 자리 행이 밀려나면 이전 행", () => {
    expect(focusAfterReload(prev, ["r1", "r2", "r3"], { kind: "row", id: "r4", action: "toggle" })).toEqual({
      kind: "row",
      id: "r3",
      action: "edit",
    });
  });

  it("대상이 남아 있으면(순서만 바뀜) 그대로", () => {
    const request = { kind: "row" as const, id: "r1", action: "edit" as const };
    expect(focusAfterReload(prev, ["r2", "r1", "r3", "r4"], request)).toBe(request);
    expect(movedOutOfRange("r1", true, ["r2", "r1"])).toBe(false);
  });

  it("필터 밖으로 빠진 경우는 '뒤쪽 이동' 문구 대상이 아니다", () => {
    expect(movedOutOfRange("r1", false, ["r2"])).toBe(false);
  });

  it("다시 받은 목록이 비면 등록 버튼, 등록 버튼 요청·없음은 그대로", () => {
    expect(focusAfterReload(prev, [], { kind: "row", id: "r2", action: "edit" })).toEqual({ kind: "create" });
    expect(focusAfterReload(prev, [], { kind: "create" })).toEqual({ kind: "create" });
    expect(focusAfterReload(prev, ["r1"], null)).toBeNull();
  });

  it("바꾸기 전 목록에 없던 대상이면 첫 행으로", () => {
    expect(focusAfterReload(prev, ["r2", "r3"], { kind: "row", id: "zz", action: "edit" })).toEqual({ kind: "row", id: "r2", action: "edit" });
  });
});
