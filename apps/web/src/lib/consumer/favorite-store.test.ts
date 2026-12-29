import { beforeEach, expect, it, vi } from "vitest";
import type { StoreResult } from "@/lib/consumer/idb";
import { createFavorites } from "./favorite-store";
import { isFavoriteProduct, type FavoriteProductInfo } from "./favorites";

const id = (n: number) => `aaaaaaaa-0000-4000-8000-${String(n).padStart(12, "0")}`;
const info = (n: number): FavoriteProductInfo => ({ id: id(n), name: `상품${n}`, spec: "1L", category_code: "milk" });

// 큐·두 탭·임시 보관의 자세한 검사는 같은 list-store를 쓰는 basket-store.test.ts에 있다. 여기서는 관심 목록의 규칙이 이어졌는지 본다
let rows: Map<string, unknown>;
let lock: Promise<unknown>;
let broken: "unavailable" | "failed" | null;
const run = <T>(_mode: IDBTransactionMode, work: (store: IDBObjectStore) => () => T): Promise<StoreResult<T>> => {
  const mine = lock.then((): StoreResult<T> => {
    if (broken) return { ok: false, reason: broken };
    const request: { result: unknown[]; onsuccess?: () => void } = { result: [...rows.values()] };
    const read = work({
      getAll: () => request,
      put: (v: { id: string }) => void rows.set(v.id, structuredClone(v)),
      delete: (key: string) => void rows.delete(key),
      clear: () => rows.clear(),
    } as unknown as IDBObjectStore);
    request.onsuccess?.();
    return { ok: true, value: read() };
  });
  lock = mine;
  return mine;
};
const tab = (max = 50) => createFavorites<FavoriteProductInfo>(run, { send: () => undefined, listen: () => () => undefined }, isFavoriteProduct, max);

beforeEach(() => {
  rows = new Map();
  lock = Promise.resolve();
  broken = null;
});

it("두 탭이 함께 저장해도 서로 덮지 않고 정한 개수를 넘지 않는다", async () => {
  const [a, b] = [tab(2), tab(2)];
  const add = (n: number) => ({ type: "add", info: info(n) }) as const;
  expect(await Promise.all([a.dispatch(add(1)), b.dispatch(add(2)), a.dispatch(add(3)), b.dispatch(add(1))])).toEqual(["done", "done", "full", "same"]);
  expect([...rows.values()]).toEqual([{ ...info(1), position: 1 }, { ...info(2), position: 2 }]);
});

it("읽기 전에는 읽는 중이고, 저장하지 못하면 빈 하트로 되돌린다", async () => {
  const a = tab();
  expect(a.getState()).toEqual({ kind: "loading" });
  a.subscribe(() => undefined);
  await vi.waitFor(() => expect(a.getState()).toEqual({ kind: "ready", items: [], temporary: false }));
  broken = "failed";
  const outcome = a.dispatch({ type: "add", info: info(1) });
  expect(a.getState()).toMatchObject({ items: [{ id: id(1) }] });
  expect(await outcome).toBe("failed");
  expect(a.getState()).toMatchObject({ items: [] });
});

it("막힌 브라우저에서는 임시로 두고 알린다. 비우면 손상된 값까지 지운다", async () => {
  rows.set("junk", { id: "junk" });
  await tab().dispatch({ type: "clear" });
  expect(rows.size).toBe(0);
  broken = "unavailable";
  const a = tab();
  expect(await a.dispatch({ type: "add", info: info(1) })).toBe("done");
  expect(a.getState()).toMatchObject({ kind: "ready", temporary: true, items: [{ id: id(1) }] });
});
