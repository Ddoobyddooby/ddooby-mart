import { describe, expect, it } from "vitest";

import type { ProductGroup, Region, Store } from "@/lib/admin/catalog";
import { applyUpdate, collectPages, focusAfterReload, focusAfterRemoval, focusAfterUpdate, itemVisible, mergeById, movedOutOfRange, resolveReload } from "@/lib/admin/list-state";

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

  it("상품군은 카테고리 필터를 본다", () => {
    const group: ProductGroup = { id: "g", categoryId: A, categoryCode: "a", categoryName: "a", name: "g", active: true };
    expect(itemVisible("product-groups", group, "all", A)).toBe(true);
    expect(itemVisible("product-groups", group, "all", B)).toBe(false);
    expect(itemVisible("product-groups", group, "inactive", A)).toBe(false);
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

describe("재적재 ID 중복 제거(리뷰 codex S2-R4)", () => {
  type Row = { id: string; name: string };
  const sample = (i: number): Row => ({ id: `id-${String(i).padStart(3, "0")}`, name: `Sample ${String(i).padStart(3, "0")}` });

  /** 계약대로: (name, id) 순 정렬, 커서는 발급 당시 경계(마지막 행의 name·id)를 담는다. */
  function fakeApi(rows: Row[]) {
    const calls: { cursor: string | undefined; limit: number }[] = [];
    const sorted = () => [...rows].sort((a, b) => (a.name === b.name ? a.id.localeCompare(b.id) : a.name < b.name ? -1 : 1));
    const fetchPage = async (cursor: string | undefined, limit: number) => {
      calls.push({ cursor, limit });
      const after = cursor ? (JSON.parse(cursor) as [string, string]) : null;
      const rest = sorted().filter((r) => !after || r.name > after[0] || (r.name === after[0] && r.id > after[1]));
      const items = rest.slice(0, limit).map((r) => ({ ...r }));
      const last = items[items.length - 1];
      return { ok: true as const, page: { items, nextCursor: rest.length > limit && last ? JSON.stringify([last.name, last.id]) : null } };
    };
    return { rows, calls, fetchPage };
  }

  it("두 페이지 사이에 경계 행 이름이 뒤로 바뀌어도 ID당 한 행, 미수정 행 유지, 다음 커서는 마지막 페이지 것", async () => {
    const api = fakeApi(Array.from({ length: 125 }, (_, i) => sample(i)));
    let first = true;
    const fetchPage = async (cursor: string | undefined, limit: number) => {
      const result = await api.fetchPage(cursor, limit);
      if (first) {
        first = false;
        // 첫 100개를 받은 직후 다른 관리자가 경계 행 Sample 099를 뒤로 옮긴다
        const row = api.rows.find((r) => r.id === "id-099");
        if (row) row.name = "Sample 099b moved";
      }
      return result;
    };
    const result = await collectPages(fetchPage, 120, { pageSize: 100, maxPages: 15 });
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    const ids = result.page.items.map((r) => r.id);
    expect(ids).toHaveLength(120);
    expect(new Set(ids).size).toBe(120);
    // 이전에 보이던 미수정 행(Sample 000~119, 099 제외)이 모두 남고, 119가 밀려나지 않는다
    for (let i = 0; i < 120; i++) expect(ids).toContain(sample(i).id);
    // 바뀐 행은 최신 값·새 위치(098 바로 뒤가 아니라 서버 순서대로 100 앞)
    const moved = result.page.items.find((r) => r.id === "id-099");
    expect(moved?.name).toBe("Sample 099b moved");
    expect(ids.indexOf("id-099")).toBe(99);
    // 요청: 100 → 20(중복 1 포함) → 1
    expect(api.calls.map((c) => c.limit)).toEqual([100, 20, 1]);
    expect(result.complete).toBe(true);
    // 다음 '더 보기' 커서는 마지막 페이지의 것 → 이어 받으면 120~124
    expect(result.page.nextCursor).toBe(JSON.stringify(["Sample 119", "id-119"]));
    const more = await api.fetchPage(result.page.nextCursor ?? undefined, 20);
    expect(more.ok && more.page.items.map((r) => r.id)).toEqual(["id-120", "id-121", "id-122", "id-123", "id-124"]);
    // 포커스: 수정 대상(첫 행)이 남아 있으면 그대로, 고유 ID로만 판단
    const request = { kind: "row" as const, id: "id-000", action: "edit" as const };
    expect(focusAfterReload(ids, ids, request)).toBe(request);
  });

  it("마지막 페이지에 이르면 target보다 적어도 멈추고 커서 null", async () => {
    const api = fakeApi(Array.from({ length: 30 }, (_, i) => sample(i)));
    const result = await collectPages(api.fetchPage, 120, { pageSize: 100, maxPages: 15 });
    expect(result.ok && result.page.items).toHaveLength(30);
    expect(result.ok && result.page.nextCursor).toBeNull();
    expect(result.ok && result.complete).toBe(true);
  });

  it("같은 행만 되풀이하는 응답에도 maxPages에서 멈춘다", async () => {
    let n = 0;
    const result = await collectPages(
      async () => ({ ok: true as const, page: { items: [sample(1)], nextCursor: `c${++n}` } }),
      20,
      { pageSize: 100, maxPages: 15 },
    );
    expect(n).toBe(15);
    expect(result.ok && result.page.items).toEqual([sample(1)]);
    expect(result.ok && result.page.nextCursor).toBe("c15");
    expect(result.ok && result.complete).toBe(false);
  });

  it("오류는 그대로 돌려준다", async () => {
    const result = await collectPages(async () => ({ ok: false as const, error: 401 }), 20, { pageSize: 100, maxPages: 15 });
    expect(result).toEqual({ ok: false, error: 401 });
  });

  it("mergeById: 같은 ID는 새 값·새 위치로 한 행, 한 페이지 안 중복도 한 행", () => {
    const a = { id: "a", name: "A" };
    const b = { id: "b", name: "B" };
    const c = { id: "c", name: "C" };
    expect(mergeById([a, b], [{ id: "a", name: "A2" }, c])).toEqual([b, { id: "a", name: "A2" }, c]);
    expect(mergeById([a], [b, b])).toEqual([a, b]);
  });

  it("15쪽 상한 미완료(codex 사례): 1,010개 중 1,000개 목표, 이미 받은 6개 행이 하나씩 경계 뒤로 이동", async () => {
    const pad = (i: number) => String(i).padStart(4, "0");
    const rows: Row[] = Array.from({ length: 1010 }, (_, i) => ({ id: `id-${pad(i)}`, name: `Sample ${pad(i)}` }));
    const api = fakeApi(rows);
    let pages = 0;
    const fetchPage = async (cursor: string | undefined, limit: number) => {
      const result = await api.fetchPage(cursor, limit);
      pages++;
      if (pages === 1) {
        // 첫 페이지 직후 이미 받은 0000~0005를 999번째(0998)와 1,000번째(0999) 사이로 한 번씩 옮긴다
        for (let k = 0; k < 6; k++) {
          const row = api.rows.find((r) => r.id === `id-${pad(k)}`);
          if (row) row.name = `Sample 0998~${k}`;
        }
      }
      return result;
    };
    const result = await collectPages(fetchPage, 1000, { pageSize: 100, maxPages: 15 });
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(pages).toBe(15);
    // 미완료로 표시: 목표 미달·마지막 페이지 아님
    expect(result.complete).toBe(false);
    const ids = result.page.items.map((r) => r.id);
    expect(ids).toHaveLength(999);
    expect(new Set(ids).size).toBe(999);
    expect(ids).not.toContain("id-0999");
    // 빠진 미수정 행(0999)은 반환 커서 바로 다음: '더 보기'로 회수
    const more = await api.fetchPage(result.page.nextCursor ?? undefined, 20);
    expect(more.ok).toBe(true);
    if (!more.ok) return;
    expect(more.page.items[0]?.id).toBe("id-0999");
    const merged = mergeById(result.page.items, more.page.items);
    const mergedIds = merged.map((r) => r.id);
    expect(new Set(mergedIds).size).toBe(mergedIds.length);
    // 펼쳐 두었던 1,000개(0000~0999)가 모두 한 행씩 돌아온다
    for (let i = 0; i < 1000; i++) expect(mergedIds).toContain(`id-${pad(i)}`);
    // 옮겨진 행은 최신 이름으로 한 행
    expect(merged.filter((r) => r.id === "id-0003").map((r) => r.name)).toEqual(["Sample 0998~3"]);
    // 포커스: 수정한 행(0010)이 받은 결과에 있으면 그대로
    const prev = rows.slice(0, 1000).map((r) => r.id);
    const request = { kind: "row" as const, id: "id-0010", action: "edit" as const };
    expect(focusAfterReload(prev, ids, request)).toBe(request);
  });

  it("미완료면 기존 펼침 상태·기존 커서 유지, 수정한 행만 갱신(수정 6차, codex 사례)", async () => {
    const pad = (i: number) => String(i).padStart(4, "0");
    const rows: Row[] = Array.from({ length: 1010 }, (_, i) => ({ id: `id-${pad(i)}`, name: `Sample ${pad(i)}` }));
    // 화면: 1,000개 펼침, 기존 커서는 Sample 0999 다음
    const shownBefore = rows.slice(0, 1000).map((r) => ({ ...r }));
    const oldCursor = JSON.stringify(["Sample 0999", "id-0999"]);
    // 첫 행(0010)을 수정 → onUpdated가 그 자리에서 API 응답 값으로 갱신
    const edited = { id: "id-0010", name: "Sample 0010 수정" };
    const update = applyUpdate(shownBefore, edited, true);
    const request = focusAfterUpdate(update, edited.id, "edit");
    // 재적재: 첫 페이지 직후 0000~0005가 0998·0999 사이로 이동 → 15쪽에서 999개 미완료
    const api = fakeApi(rows.map((r) => (r.id === edited.id ? { ...edited } : { ...r })));
    let pages = 0;
    const fetchPage = async (cursor: string | undefined, limit: number) => {
      const result = await api.fetchPage(cursor, limit);
      if (++pages === 1) {
        for (let k = 0; k < 6; k++) {
          const row = api.rows.find((r) => r.id === `id-${pad(k)}`);
          if (row) row.name = `Sample 0998~${k}`;
        }
      }
      return result;
    };
    const collected = await collectPages(fetchPage, update.items.length, { pageSize: 100, maxPages: 15 });
    expect(collected.ok && collected.complete).toBe(false);
    if (!collected.ok) return;
    expect(collected.page.items).toHaveLength(999);

    const outcome = resolveReload(
      { items: update.items, cursor: oldCursor },
      collected,
      request,
      shownBefore.map((r) => r.id),
      { id: edited.id, visible: true },
    );
    expect(outcome.notice).toBe("partial");
    expect(outcome.items).toHaveLength(1000);
    expect(new Set(outcome.items.map((r) => r.id)).size).toBe(1000);
    expect(outcome.items.find((r) => r.id === "id-0999")?.name).toBe("Sample 0999");
    expect(outcome.items[10]).toEqual(edited);
    expect(outcome.cursor).toBe(oldCursor);
    expect(outcome.focus).toEqual({ kind: "row", id: "id-0010", action: "edit" });
  });

  it("미완료 + 수정한 행이 필터 밖: 그 행만 빠지고 포커스는 기존 폴백(다음 행)", () => {
    const shown = [sample(0), sample(1), sample(2)];
    const update = applyUpdate(shown, { ...sample(1), name: "x" }, false);
    const request = focusAfterUpdate(update, "id-001", "toggle");
    const outcome = resolveReload({ items: update.items, cursor: "old" }, { page: { items: [sample(0)], nextCursor: "new" }, complete: false }, request, shown.map((r) => r.id), {
      id: "id-001",
      visible: false,
    });
    expect(outcome.items.map((r) => r.id)).toEqual(["id-000", "id-002"]);
    expect(outcome.cursor).toBe("old");
    expect(outcome.focus).toEqual({ kind: "row", id: "id-002", action: "edit" });
    expect(outcome.notice).toBe("partial");
  });

  it("완료면 지금 동작 그대로: 받은 목록·커서, 범위 밖이면 moved", () => {
    const shown = [sample(0), sample(1), sample(2)];
    const request = { kind: "row" as const, id: "id-000", action: "edit" as const };
    const outcome = resolveReload({ items: shown, cursor: "old" }, { page: { items: [sample(1), sample(2), sample(3)], nextCursor: "new" }, complete: true }, request, shown.map((r) => r.id), {
      id: "id-000",
      visible: true,
    });
    expect(outcome.items.map((r) => r.id)).toEqual(["id-001", "id-002", "id-003"]);
    expect(outcome.cursor).toBe("new");
    expect(outcome.focus).toEqual({ kind: "row", id: "id-001", action: "edit" });
    expect(outcome.notice).toBe("moved");
  });
});
