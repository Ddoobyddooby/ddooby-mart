import { describe, expect, it } from "vitest";
import { BASKET_MAX, applyOp, parseBasket, pieceCount, toBasketInfo, type BasketItem } from "./basket";

const id = (n: number) => `aaaaaaaa-0000-4000-8000-${String(n).padStart(12, "0")}`;
const item = (n: number, more: Partial<BasketItem> = {}): BasketItem => ({ product_id: id(n), name: `상품${n}`, spec: "1L", category_code: "milk", quantity: 1, position: n, ...more });
const info = (n: number) => {
  const { product_id, name, spec, category_code } = item(n);
  return { product_id, name, spec, category_code };
};
const many = (count: number) => Array.from({ length: count }, (_, n) => item(n + 1));

it("모양이 다른 값은 버리고 담은 순서로 읽는다", () => {
  const broken = [
    null, 1, {}, { ...item(3), product_id: "x" }, { ...item(3), product_id: id(3).toUpperCase() }, { ...item(3), name: "" }, { ...item(3), quantity: 0 },
    { ...item(3), quantity: 100 }, { ...item(3), quantity: 1.5 }, { ...item(3), quantity: "2" }, { ...item(3), position: NaN }, { ...item(3), category_code: undefined },
  ];
  expect(parseBasket([item(2), ...broken, item(1)]).map((i) => i.product_id)).toEqual([id(1), id(2)]);
  expect(parseBasket(many(60))).toHaveLength(BASKET_MAX);
});

describe("담기", () => {
  it("1개로 맨 뒤에 담고, 이미 담겼으면 그대로 둔다", () => {
    const added = applyOp([item(1, { position: 7 })], { type: "add", info: info(2) });
    expect(added).toMatchObject({ outcome: "done", items: [{}, { product_id: id(2), quantity: 1, position: 8 }] });
    const items = [item(1, { quantity: 4 })];
    expect(applyOp(items, { type: "add", info: info(1) })).toEqual({ items, outcome: "same" });
  });
  it("50종이 차면 새 상품만 막고 수량은 바꿀 수 있다", () => {
    const items = many(BASKET_MAX);
    expect(applyOp(items.slice(1), { type: "add", info: info(99) }).outcome).toBe("done");
    expect(applyOp(items, { type: "add", info: info(99) })).toEqual({ items, outcome: "full" });
    expect(applyOp(items, { type: "add", info: info(3) }).outcome).toBe("same");
    expect(applyOp(items, { type: "change", product_id: id(3), by: 1 }).items[2]!.quantity).toBe(2);
  });
});

it("수량은 1~99를 벗어나지 않는다", () => {
  const change = (quantity: number, by: number) => applyOp([item(1, { quantity })], { type: "change", product_id: id(1), by });
  expect(change(98, 1).items[0]!.quantity).toBe(99);
  expect(change(99, 1).outcome).toBe("same");
  expect(change(1, -1).outcome).toBe("same");
  expect(applyOp([item(1)], { type: "change", product_id: id(2), by: 1 }).outcome).toBe("same");
});

it("지운 상품은 원래 자리와 수량으로 되돌린다", () => {
  const items = [item(1), item(2, { quantity: 5 }), item(3)];
  const removed = applyOp(items, { type: "remove", product_id: id(2) });
  expect(removed.items).toHaveLength(2);
  expect(applyOp(removed.items, { type: "restore", item: items[1]! })).toEqual({ items, outcome: "done" });
  // 그사이 다시 담았으면 지금 것을 둔다
  expect(applyOp([item(2, { quantity: 9 })], { type: "restore", item: items[1]! })).toMatchObject({ outcome: "same", items: [{ quantity: 9 }] });
  expect(applyOp(many(50), { type: "restore", item: item(77) }).outcome).toBe("full");
});

describe("자리(position)", () => {
  const ids = (items: BasketItem[]) => items.map((i) => i.product_id);
  const distinct = (items: BasketItem[]) => new Set(items.map((i) => i.position)).size === items.length;

  it("마지막 상품을 지우고 새로 담은 뒤 되돌리면 새 상품 앞으로 간다", () => {
    // 새 상품의 id가 앞서도, 뒤서도 같다
    for (const [removed, added] of [[5, 3], [3, 5]] as const) {
      const start = [item(1), item(2), item(removed, { position: 3, quantity: 4 })];
      const without = applyOp(start, { type: "remove", product_id: id(removed) }).items;
      const grown = applyOp(without, { type: "add", info: info(added) }).items;
      const { items, outcome } = applyOp(grown, { type: "restore", item: start[2]! });
      expect(outcome).toBe("done");
      expect(ids(items)).toEqual([id(1), id(2), id(removed), id(added)]);
      expect(items[2]).toEqual(start[2]);
      expect(distinct(items)).toBe(true);
      expect(parseBasket([...items].reverse())).toEqual(items); // 저장했다 읽어도 같다
    }
  });
  it("여러 상품을 담았어도 나머지 순서는 그대로고, 자리가 남으면 다른 상품을 건드리지 않는다", () => {
    const back = applyOp([item(1), item(9, { position: 2 }), item(8, { position: 3 }), item(7, { position: 9 })], { type: "restore", item: item(2) }).items;
    expect(ids(back)).toEqual([id(1), id(2), id(9), id(8), id(7)]);
    expect(back.map((i) => i.position)).toEqual([1, 2, 3, 4, 9]);
  });
  it("이미 저장된 같은 자리는 늘 같은 순서로 읽고 서로 다르게 맞춘다", () => {
    const stored = [item(5, { position: 2 }), item(4, { position: 3 }), item(3, { position: 2 }), item(1)];
    const read = parseBasket(stored);
    expect(ids(read)).toEqual([id(1), id(3), id(5), id(4)]);
    expect(distinct(read)).toBe(true);
    expect(parseBasket([...stored].reverse())).toEqual(read);
    const without = applyOp(read, { type: "remove", product_id: id(3) }).items;
    expect(ids(applyOp(without, { type: "restore", item: read[1]! }).items)).toEqual(ids(read));
  });
});

it("이름·규격만 새로 맞추고 수량과 자리는 둔다. 없는 상품을 새로 담지 않는다", () => {
  const items = [item(1, { quantity: 3 })];
  expect(applyOp(items, { type: "describe", infos: [info(1), info(2)] })).toEqual({ items, outcome: "same" });
  expect(applyOp(items, { type: "describe", infos: [{ ...info(1), name: "새 이름" }] }).items).toEqual([{ ...items[0], name: "새 이름" }]);
});

it("담는 정보에 가격이 없다", () => {
  const product = { name: "우유", brand: null, origin: "국산", category_code: "milk", quantity: "1000", quantity_unit: "mL" as const, pack_count: 1, sale_price: "2890" };
  expect(toBasketInfo(id(1).toUpperCase(), product)).toEqual({ product_id: id(1), name: "우유", spec: "국산 · 1,000mL", category_code: "milk" });
  expect(pieceCount([item(1, { quantity: 2 }), item(2)])).toBe(3);
});
