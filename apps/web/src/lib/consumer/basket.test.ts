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
