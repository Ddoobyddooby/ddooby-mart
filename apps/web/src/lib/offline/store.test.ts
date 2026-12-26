import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { Product } from "@/lib/consumer/product";
import type { Saved, SavedHome, SavedProduct } from "./saved";

const NOW = Date.parse("2026-12-26T03:00:00Z");
const A = "aaaaaaaa-0000-4000-8000-000000000001";
const region = { code: "dasan", name: "다산" };
const product = (id: string): Product => ({ id, name: "우유", brand: null, origin: null, category_code: "milk", quantity: "1", quantity_unit: "L", pack_count: 1, basis: null });
const copy = (id: string, saved_at: number, code = region.code): SavedProduct => ({
  kind: "product", key: `product:${id}`, saved_at, as_of: new Date(NOW).toISOString(), region: { code, name: code }, product: product(id), basis: { base_quantity: "1", base_unit: "L" } as SavedProduct["basis"], regular: [], deals: [],
});
const home = (code: string): SavedHome => ({ kind: "home", key: "home", saved_at: NOW, as_of: new Date(NOW).toISOString(), region: { code, name: code }, deals: [] });

let rows: Map<string, Saved>;
/** 코드가 쓰는 만큼만 흉내 낸 IndexedDB. 요청이 모두 끝나야 거래가 끝난다 */
function fakeIndexedDb() {
  const later = (target: Record<string, unknown>, event: string) => queueMicrotask(() => (target[event] as (() => void) | undefined)?.());
  const transaction = () => {
    const tx: Record<string, unknown> = {};
    const objectStore = () => ({
      put: (v: Saved) => void rows.set(v.key, structuredClone(v)),
      delete: (key: string) => void rows.delete(key),
      clear: () => rows.clear(),
      getAll: () => {
        const request: Record<string, unknown> = { result: [...rows.values()] };
        later(request, "onsuccess");
        return request;
      },
    });
    setTimeout(() => (tx.oncomplete as () => void)(), 0);
    return Object.assign(tx, { objectStore });
  };
  return {
    open: () => {
      const request: Record<string, unknown> = { result: { transaction } };
      later(request, "onsuccess");
      return request;
    },
  };
}
const keys = () => [...rows.keys()].sort();
const settle = () => new Promise((resolve) => setTimeout(resolve, 5));

let store: typeof import("./store");
let load: typeof import("./load");
beforeEach(async () => {
  rows = new Map();
  vi.stubGlobal("indexedDB", fakeIndexedDb());
  vi.spyOn(Date, "now").mockReturnValue(NOW);
  vi.resetModules();
  store = await import("./store");
  load = await import("./load");
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("늦게 온 옛 응답은 새 사본을 덮지 않고, 같거나 새로운 것은 덮는다", async () => {
  await store.saveOffline(copy(A, NOW - 10));
  await store.saveOffline(copy(A, NOW - 20));
  expect(rows.get(`product:${A}`)!.saved_at).toBe(NOW - 10);
  await store.saveOffline(copy(A, NOW - 5));
  expect(rows.get(`product:${A}`)!.saved_at).toBe(NOW - 5);
  await store.saveOffline({ ...copy(A, NOW - 5), as_of: "2026-12-26T03:00:01.000Z" });
  expect(rows.get(`product:${A}`)!.as_of).toBe("2026-12-26T03:00:01.000Z");
});

it("시계를 되돌려 앞선 시각이 된 사본은 새 값으로 바꾼다", async () => {
  rows.set(`product:${A}`, copy(A, NOW + 60_000));
  await store.saveOffline(copy(A, NOW));
  expect(rows.get(`product:${A}`)!.saved_at).toBe(NOW);
});

it("상품은 대문자 주소로도 지우고, 지역은 그 지역의 홈과 상품만 지운다", async () => {
  for (const s of [home("dasan"), copy(A, NOW), copy("b", NOW, "other"), copy("c", NOW)]) rows.set(s.key, s);
  await store.forgetOfflineProduct(A.toUpperCase());
  expect(keys()).toEqual(["home", "product:b", "product:c"]);
  await store.forgetOfflineRegion("typo");
  expect(keys()).toHaveLength(3);
  await store.forgetOfflineRegion("dasan");
  expect(keys()).toEqual(["product:b"]);
});

const as_of = new Date(NOW).toISOString();
const empty = { total: 0, items: [] };
const HOME = { as_of, items: [], next_cursor: null };
const PRICES = { as_of, refresh_at: new Date(NOW + 60_000).toISOString(), value_kind: "UNIT_PRICE", base_quantity: "1", base_unit: "L", groups: [], past: [], unit: empty, similar: empty };
const answer = (body: unknown, status = 200) => ({ fetcher: (async () => Response.json(body, { status })) as typeof fetch });

it("홈: 읽으면 저장, 지역이 없다는 답이면 지우고, 실패하거나 끊기면 그대로 둔다", async () => {
  expect((await load.loadHomeAndSave(region, answer(HOME))).kind).toBe("ok");
  await settle();
  expect(rows.get("home")).toMatchObject({ saved_at: NOW, region });
  expect((await load.loadHomeAndSave(region, answer({}, 503))).kind).toBe("error");
  await expect(load.loadHomeAndSave(region, { fetcher: async () => Promise.reject(new TypeError("offline")) })).rejects.toThrow();
  await settle();
  expect(keys()).toEqual(["home"]);
  expect((await load.loadHomeAndSave(region, answer({}, 404))).kind).toBe("region-gone");
  await settle();
  expect(keys()).toEqual([]);
});

it("상품: 읽으면 저장, 없다는 답이면 그 상품만 지우고, 실패하거나 끊기면 그대로 둔다", async () => {
  rows.set("home", home("dasan"));
  expect((await load.loadProductAndSave(product(A), region, answer(PRICES))).kind).toBe("ok");
  await settle();
  expect(rows.get(`product:${A}`)).toMatchObject({ saved_at: NOW, region });
  expect((await load.loadProductAndSave(product(A), region, answer({}, 500))).kind).toBe("error");
  await expect(load.loadProductAndSave(product(A), region, { fetcher: async () => Promise.reject(new TypeError("offline")) })).rejects.toThrow();
  await settle();
  expect(keys()).toEqual(["home", `product:${A}`]);
  await load.loadProductAndSave(product(A), region, answer({}, 404));
  await settle();
  expect(keys()).toEqual(["home"]);
});
