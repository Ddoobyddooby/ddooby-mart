import { beforeEach, expect, it, vi } from "vitest";
import type { StoreResult } from "@/lib/consumer/idb";
import type { BasketItem } from "./basket";
import { countOf, createBasket, type BasketState } from "./basket-store";

const id = (n: number) => `aaaaaaaa-0000-4000-8000-${String(n).padStart(12, "0")}`;
const info = (n: number) => ({ product_id: id(n), name: `상품${n}`, spec: "1L", category_code: "milk" });
const item = (n: number, quantity = 1): BasketItem => ({ ...info(n), quantity, position: n });

/** 두 탭이 함께 쓰는 저장소. 거래는 한 번에 하나씩 끝까지 돈다(IndexedDB의 readwrite와 같다) */
let rows: Map<string, unknown>;
let lock: Promise<unknown>;
let broken: "unavailable" | "failed" | null;
let writes: number;
const run = <T>(_mode: IDBTransactionMode, work: (store: IDBObjectStore) => () => T): Promise<StoreResult<T>> => {
  const mine = lock.then(async (): Promise<StoreResult<T>> => {
    await new Promise((r) => setTimeout(r, 1));
    if (broken) return { ok: false, reason: broken };
    const request: { result: unknown[]; onsuccess?: () => void } = { result: [...rows.values()] };
    const read = work({
      getAll: () => request,
      put: (v: BasketItem) => void (writes++, rows.set(v.product_id, structuredClone(v))),
      delete: (key: string) => void rows.delete(key),
      clear: () => rows.clear(),
    } as unknown as IDBObjectStore);
    request.onsuccess?.();
    return { ok: true, value: read() };
  });
  lock = mine;
  return mine;
};
const listeners = new Set<() => void>();
const tab = () => {
  let own: (() => void) | null = null;
  return createBasket(run, {
    send: () => listeners.forEach((l) => l !== own && l()),
    listen: (l) => (listeners.add((own = l)), () => void listeners.delete(l)),
  });
};
const quantities = (state: BasketState) => (state.kind === "ready" ? state.items.map((i) => i.quantity) : state.kind);
const settled = () => vi.waitFor(async () => { const before = lock; await before; await new Promise((r) => setTimeout(r, 5)); expect(lock).toBe(before); });

beforeEach(() => {
  rows = new Map();
  lock = Promise.resolve();
  broken = null;
  writes = 0;
  listeners.clear();
});

it("읽기 전에는 0종이 아니라 읽는 중이다", async () => {
  rows.set(id(1), item(1, 2));
  const a = tab();
  expect(a.getState()).toEqual({ kind: "loading" });
  a.subscribe(() => undefined);
  expect(a.getState()).toEqual({ kind: "loading" });
  expect(countOf(a.getState())).toBeNull();
  await settled();
  expect(quantities(a.getState())).toEqual([2]);
  expect(countOf(a.getState())).toBe(1);
  expect(countOf({ kind: "failed" })).toBeNull();
  await a.dispatch({ type: "clear" });
  expect(countOf(a.getState())).toBe(0);
});

it("빠르게 여러 번 눌러도 화면은 바로, 저장은 정확히 그만큼 바뀐다", async () => {
  rows.set(id(1), item(1));
  const a = tab();
  a.subscribe(() => undefined);
  await settled();
  for (let n = 0; n < 7; n++) void a.dispatch({ type: "change", product_id: id(1), by: 1 });
  void a.dispatch({ type: "change", product_id: id(1), by: -1 });
  expect(quantities(a.getState())).toEqual([7]);
  await settled();
  expect(quantities(a.getState())).toEqual([7]);
  expect(rows.get(id(1))).toMatchObject({ quantity: 7 });
});

it("두 탭이 함께 바꿔도 서로 덮지 않고 같은 목록이 된다", async () => {
  rows.set(id(1), item(1, 5));
  const [a, b] = [tab(), tab()];
  a.subscribe(() => undefined);
  b.subscribe(() => undefined);
  await settled();
  for (let n = 0; n < 3; n++) {
    void a.dispatch({ type: "change", product_id: id(1), by: 1 });
    void b.dispatch({ type: "change", product_id: id(1), by: -1 });
  }
  void a.dispatch({ type: "add", info: info(2) });
  void b.dispatch({ type: "add", info: info(3) });
  await settled();
  expect(rows.get(id(1))).toMatchObject({ quantity: 5 });
  expect([...rows.keys()].sort()).toEqual([id(1), id(2), id(3)]);
  expect(new Set([...rows.values()].map((v) => (v as BasketItem).position)).size).toBe(3);
  expect(a.getState()).toEqual(b.getState());
});

it("다른 탭이 지운 상품의 수량을 바꿔도 되살아나지 않는다", async () => {
  rows.set(id(1), item(1));
  const a = tab();
  a.subscribe(() => undefined);
  await settled();
  rows.clear();
  expect(await a.dispatch({ type: "change", product_id: id(1), by: 1 })).toBe("same");
  expect(rows.size).toBe(0);
  expect(quantities(a.getState())).toEqual([]);
});

it("동시에 담아도 50종을 넘지 않는다", async () => {
  for (let n = 1; n <= 49; n++) rows.set(id(n), item(n));
  const [a, b] = [tab(), tab()];
  const outcomes = await Promise.all([a.dispatch({ type: "add", info: info(60) }), b.dispatch({ type: "add", info: info(61) })]);
  expect(outcomes).toEqual(["done", "full"]);
  expect(rows.size).toBe(50);
});

it("저장이 막힌 브라우저에서는 임시 목록으로 이어 간다", async () => {
  broken = "unavailable";
  const a = tab();
  a.subscribe(() => undefined);
  await settled();
  expect(a.getState()).toEqual({ kind: "ready", items: [], temporary: true });
  expect(await a.dispatch({ type: "add", info: info(1) })).toBe("done");
  expect(await a.dispatch({ type: "change", product_id: id(1), by: 1 })).toBe("done");
  expect(quantities(a.getState())).toEqual([2]);
  a.refresh();
  await settled();
  expect(quantities(a.getState())).toEqual([2]);
});

it("읽지 못한 것을 빈 목록으로 보이지 않고, 저장하지 못한 변경만 되돌린다", async () => {
  rows.set(id(1), item(1, 3));
  broken = "failed";
  const a = tab();
  a.subscribe(() => undefined);
  await settled();
  expect(a.getState()).toEqual({ kind: "failed" });
  broken = null;
  a.refresh();
  await settled();
  expect(quantities(a.getState())).toEqual([3]);
  broken = "failed";
  const outcome = a.dispatch({ type: "change", product_id: id(1), by: 1 });
  expect(quantities(a.getState())).toEqual([4]);
  expect(await outcome).toBe("failed");
  expect(quantities(a.getState())).toEqual([3]);
});

it("손상된 값은 무시하고, 비우면 함께 지운다", async () => {
  rows.set("junk", { product_id: "junk" });
  rows.set(id(1), item(1));
  const a = tab();
  a.subscribe(() => undefined);
  await settled();
  expect(quantities(a.getState())).toEqual([1]);
  await a.dispatch({ type: "clear" });
  expect(rows.size).toBe(0);
});

it("이름이 그대로면 저장소를 건드리지 않고, 바뀐 상품만 다시 쓴다", async () => {
  for (const n of [1, 2]) rows.set(id(n), item(n));
  const a = tab();
  a.subscribe(() => undefined);
  await settled();
  await a.describe([info(1), info(2)]);
  expect(writes).toBe(0);
  await a.describe([info(1), { ...info(2), name: "새 이름" }]);
  expect(writes).toBe(1);
  expect(rows.get(id(2))).toMatchObject({ name: "새 이름", quantity: 1, position: 2 });
});
