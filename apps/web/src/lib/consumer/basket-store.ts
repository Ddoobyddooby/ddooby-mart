/** 장바구니 저장소(IndexedDB, 이 기기에만). 최근 조회·오프라인 가격·관심 목록과 DB를 나눠 서로 막거나 지우지 않는다. 저장 방식은 list-store.ts */
import { applyOp, parseBasket, type BasketInfo, type BasketItem, type BasketOp } from "@/lib/consumer/basket";
import { createStore } from "@/lib/consumer/idb";
import { browserSignal, createListStore, type ListState, type Run, type Signal } from "@/lib/consumer/list-store";

export type BasketState = ListState<BasketItem>;

/** 상단 아이콘의 종류 수. 읽기 전이거나 읽지 못했으면 null(0종이라고 말하지 않는다) */
export const countOf = (state: BasketState): number | null => (state.kind === "ready" ? state.items.length : null);

export function createBasket(run: Run, signal: Signal) {
  const store = createListStore<BasketItem, BasketOp>(run, signal, { parse: parseBasket, apply: applyOp, keyOf: (item) => item.product_id });
  return {
    ...store,
    /** 서버가 알려 준 이름·규격으로 맞춘다. 달라진 것이 없으면 저장소를 건드리지 않는다 */
    describe: (infos: readonly BasketInfo[]): Promise<void> => store.dispatchIfChanged({ type: "describe", infos }),
  };
}

export const basket = createBasket(createStore("ddooby-mart-basket", "items", "product_id"), browserSignal("ddooby-mart-basket"));
