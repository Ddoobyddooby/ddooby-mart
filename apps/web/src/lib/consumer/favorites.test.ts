import { describe, expect, it } from "vitest";
import {
  FAVORITE_PRODUCTS_MAX,
  applyFavorite,
  favoritesOnTop,
  fixTop,
  isFavoriteProduct,
  isFavoriteStore,
  parseFavorites,
  splitStores,
  toFavoriteProduct,
  toFavoriteStore,
  type FavoriteOp,
  type FavoriteProduct,
  type FavoriteProductInfo,
} from "./favorites";

const id = (n: number) => `aaaaaaaa-0000-4000-8000-${String(n).padStart(12, "0")}`;
const info = (n: number): FavoriteProductInfo => ({ id: id(n), name: `상품${n}`, spec: "1L", category_code: "milk" });
const run = (items: FavoriteProduct[], ...ops: FavoriteOp<FavoriteProductInfo>[]) => ops.reduce((now, op) => applyFavorite(now, op, 3).items, items);
const names = (items: readonly { name: string }[]) => items.map((i) => i.name);

describe("관심 목록", () => {
  it("최근에 저장한 것이 위다. 뺐다가 다시 저장하면 맨 위로 온다", () => {
    const items = run([], { type: "add", info: info(1) }, { type: "add", info: info(2) }, { type: "add", info: info(3) });
    expect(names(items)).toEqual(["상품3", "상품2", "상품1"]);
    expect(names(run(items, { type: "remove", id: id(1) }, { type: "add", info: info(1) }))).toEqual(["상품1", "상품3", "상품2"]);
  });

  it("이미 저장한 것은 그대로고, 가득 차면 저장하지 않는다", () => {
    const items = run([], ...[1, 2, 3].map((n) => ({ type: "add", info: info(n) }) as const));
    expect(applyFavorite(items, { type: "add", info: info(2) }, 3)).toEqual({ items, outcome: "same" });
    expect(applyFavorite(items, { type: "add", info: info(4) }, 3)).toEqual({ items, outcome: "full" });
    expect(applyFavorite(items, { type: "restore", item: { ...info(4), position: 9 } }, 3)).toEqual({ items, outcome: "full" });
  });

  it("되돌리면 원래 자리로 간다. 맨 위를 뺀 뒤 다른 것을 저장했어도 그 바로 아래다", () => {
    const items = run([], { type: "add", info: info(1) }, { type: "add", info: info(2) });
    const [top, bottom] = [items[0]!, items[1]!];
    expect(names(run(items, { type: "remove", id: id(1) }, { type: "restore", item: bottom }))).toEqual(["상품2", "상품1"]);
    const after = run(items, { type: "remove", id: id(2) }, { type: "add", info: info(3) }, { type: "restore", item: top });
    expect(names(after)).toEqual(["상품3", "상품2", "상품1"]);
    expect(new Set(after.map((i) => i.position)).size).toBe(3);
    // 다시 읽어도 같은 순서다
    expect(names(parseFavorites([...after].reverse(), isFavoriteProduct, 3))).toEqual(["상품3", "상품2", "상품1"]);
  });

  it("새 이름은 자리를 지키며 바꾸고, 같으면 바꾸지 않는다", () => {
    const items = run([], { type: "add", info: info(1) }, { type: "add", info: info(2) });
    expect(applyFavorite(items, { type: "describe", infos: [info(1), info(2), info(3)] }, 3).outcome).toBe("same");
    const next = applyFavorite(items, { type: "describe", infos: [{ ...info(1), spec: "900mL" }] }, 3);
    expect(next.outcome).toBe("done");
    expect(next.items[0]).toBe(items[0]);
    expect(next.items[1]).toEqual({ ...info(1), spec: "900mL", position: 1 });
  });

  it("손상된 값은 버리고 정한 개수만 읽는다", () => {
    const good = Array.from({ length: 52 }, (_, n) => ({ ...info(n), position: n }));
    const bad = [null, "x", { ...info(90) }, { ...info(91), position: NaN }, { ...info(92), id: "92", position: 1 }, { ...info(93), name: " ", position: 1 }];
    const items = parseFavorites([...bad, ...good], isFavoriteProduct, FAVORITE_PRODUCTS_MAX);
    expect(items).toHaveLength(50);
    expect(items[0]!.name).toBe("상품51");
    expect(isFavoriteStore({ id: id(1), name: "마트", address: null, region_code: "r", position: 1 })).toBe(true);
    expect(isFavoriteStore({ id: id(1), name: "마트", address: null, position: 1 })).toBe(false);
  });

  it("상품과 마트를 저장할 모양으로 바꾼다. 가격은 담기지 않는다", () => {
    const product = { id: id(1).toUpperCase(), name: "우유", brand: "합성", origin: null, category_code: "milk", quantity: "900", quantity_unit: "mL", pack_count: 2, regular: { sale_price: "1000" } } as const;
    expect(toFavoriteProduct(product)).toEqual({ id: id(1), name: "우유", spec: "합성 · 900mL × 2", category_code: "milk" });
    expect(toFavoriteStore({ id: id(2), name: "마트", address: null, region_code: "r" })).toEqual({ id: id(2), name: "마트", address: null, region_code: "r" });
  });
});

describe("관심 마트", () => {
  const store = (n: number, region_code = "r") => ({ id: id(n), name: `마트${n}`, address: null, region_code });
  it("맨 위로 올리되 묶음 안의 순서는 그대로다", () => {
    expect(names(favoritesOnTop([store(1), store(2), store(3), store(4)], new Set([id(4), id(2)])))).toEqual(["마트2", "마트4", "마트1", "마트3"]);
  });
  it("맨 위에 둘 마트는 목록이 보이기 전에만, 한 번만 정한다", () => {
    const ready = (...n: number[]) => ({ kind: "ready", items: n.map((x) => store(x)), temporary: false }) as const;
    const loading = { kind: "loading" } as const;
    expect(fixTop(null, loading, false)).toBeNull();
    expect(fixTop(null, ready(2), false)).toEqual(new Set([id(2)]));
    expect(fixTop(null, { kind: "failed" }, false)).toEqual(new Set());
    // 이미 보였다: 읽기가 끝났든 아니든 올리지 않는다
    expect(fixTop(null, loading, true)).toEqual(new Set());
    expect(fixTop(null, ready(2), true)).toEqual(new Set());
    // 정한 뒤에는 목록이 바뀌어도 그대로다
    const fixed = new Set([id(2)]);
    expect(fixTop(fixed, ready(1, 3), false)).toBe(fixed);
    expect(fixTop(fixed, ready(1, 3), true)).toBe(fixed);
  });
  it("지금 지역의 것만 고르고 다른 지역은 센다. 목록을 읽지 못했으면 없는 마트라고 하지 않는다", () => {
    const items = [store(1), store(2), store(3, "other")];
    const split = splitStores(items, "r", [{ id: id(1).toUpperCase() }]);
    expect([names(split.here), [...split.gone], split.elsewhere]).toEqual([["마트1", "마트2"], [id(2)], 1]);
    expect(splitStores(items, "r", null).gone.size).toBe(0);
    expect(splitStores(items, "r", []).gone.size).toBe(2);
  });
});
