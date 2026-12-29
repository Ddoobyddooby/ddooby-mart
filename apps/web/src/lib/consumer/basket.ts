/**
 * 장바구니의 규칙(SPEC F-12). 이 기기에만 두고 상품을 알아볼 정보와 수량만 담는다. **가격은 담지 않는다.**
 * 저장(basket-store.ts)과 화면이 같은 `applyOp`를 쓰므로 먼저 보인 결과와 저장된 결과가 다르지 않다.
 */
import { productText } from "@/lib/consumer/offer-text";
import type { Product } from "@/lib/consumer/product";
import type { Applied as ListApplied } from "@/lib/consumer/list-store";
import { isCount, isObj, isText } from "@/lib/consumer/response-check";

export const BASKET_MAX = 50;
export const QUANTITY_MAX = 99;

export type BasketInfo = {
  product_id: string;
  name: string;
  /** 예: "국산 · 1,000mL" */
  spec: string;
  category_code: string;
};
/** position: 담은 순서. 목록 안에서 서로 다르다. 되돌리면 원래 자리로 간다 */
export type BasketItem = BasketInfo & { quantity: number; position: number };

export type BasketOp =
  | { type: "add"; info: BasketInfo }
  /** 늘리고 줄인 만큼만 적는다. 다른 탭이 바꾼 수량을 덮어쓰지 않는다 */
  | { type: "change"; product_id: string; by: number }
  | { type: "remove"; product_id: string }
  | { type: "restore"; item: BasketItem }
  /** 서버가 알려 준 새 이름·규격 */
  | { type: "describe"; infos: readonly BasketInfo[] }
  | { type: "clear" };

/** full: 50종이 차서 담지 못함. same: 바꿀 것이 없었음(이미 담김·이미 지움) */
export type Applied = ListApplied<BasketItem>;

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;

export function isBasketItem(v: unknown): v is BasketItem {
  return (
    isObj(v) &&
    typeof v.product_id === "string" && UUID.test(v.product_id) &&
    isText(v.name) && typeof v.spec === "string" && isText(v.category_code) &&
    isCount(v.quantity, 1) && (v.quantity as number) <= QUANTITY_MAX &&
    typeof v.position === "number" && Number.isFinite(v.position)
  );
}

/** 순서를 그대로 두고 같은 자리만 뒤로 민다. 자리가 남으면 뒤 상품은 건드리지 않는다. */
function spread(items: readonly BasketItem[]): BasketItem[] {
  let last = -Infinity;
  return items.map((item) => {
    const position = item.position > last ? item.position : last + 1;
    last = position;
    return position === item.position ? item : { ...item, position };
  });
}

/** 저장소에서 꺼낸 값. 모양이 다른 것(예전 버전·손상)은 버린다. 하나가 섞이면 전체 합계가 거부되기 때문이다. 자리가 같으면 id 순으로 읽는다. */
export function parseBasket(values: readonly unknown[]): BasketItem[] {
  const sorted = values.filter(isBasketItem).sort((a, b) => a.position - b.position || a.product_id.localeCompare(b.product_id));
  return spread(sorted.slice(0, BASKET_MAX));
}

const clamp = (quantity: number) => Math.min(Math.max(quantity, 1), QUANTITY_MAX);
const sameInfo = (a: BasketInfo, b: BasketInfo) => a.name === b.name && a.spec === b.spec && a.category_code === b.category_code;

export function applyOp(items: BasketItem[], op: BasketOp): Applied {
  const same: Applied = { items, outcome: "same" };
  const has = (id: string) => items.some((i) => i.product_id === id);
  switch (op.type) {
    case "add":
      if (has(op.info.product_id)) return same;
      if (items.length >= BASKET_MAX) return { items, outcome: "full" };
      return { items: [...items, { ...op.info, quantity: 1, position: Math.max(0, ...items.map((i) => i.position)) + 1 }], outcome: "done" };
    case "change": {
      const next = items.map((i) => (i.product_id === op.product_id ? { ...i, quantity: clamp(i.quantity + op.by) } : i));
      return next.some((i, n) => i.quantity !== items[n]!.quantity) ? { items: next, outcome: "done" } : same;
    }
    case "remove":
      return has(op.product_id) ? { items: items.filter((i) => i.product_id !== op.product_id), outcome: "done" } : same;
    case "restore": {
      if (has(op.item.product_id)) return same; // 그사이 다른 탭에서 다시 담았다
      if (items.length >= BASKET_MAX) return { items, outcome: "full" };
      // 지운 뒤에 담은 상품이 같은 자리를 받았을 수 있다. 그 앞에 끼운다
      const at = items.findIndex((i) => i.position >= op.item.position);
      return { items: spread(items.toSpliced(at < 0 ? items.length : at, 0, op.item)), outcome: "done" };
    }
    case "describe": {
      const infos = new Map(op.infos.map((i) => [i.product_id, i]));
      let changed = false;
      const next = items.map((item) => {
        const info = infos.get(item.product_id);
        if (!info || sameInfo(info, item)) return item;
        changed = true;
        return { ...item, name: info.name, spec: info.spec, category_code: info.category_code };
      });
      return changed ? { items: next, outcome: "done" } : same;
    }
    case "clear":
      return { items: [], outcome: "done" };
  }
}

type Named = Pick<Product, "name" | "brand" | "origin" | "category_code" | "quantity" | "quantity_unit" | "pack_count">;
export const toBasketInfo = (id: string, product: Named): BasketInfo => ({
  product_id: id.toLowerCase(),
  name: product.name,
  spec: productText(product),
  category_code: product.category_code,
});

export const pieceCount = (items: readonly BasketItem[]) => items.reduce((sum, i) => sum + i.quantity, 0);
