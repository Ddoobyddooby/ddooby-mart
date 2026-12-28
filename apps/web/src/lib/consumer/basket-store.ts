/**
 * 장바구니 저장소(IndexedDB, 이 기기에만). 최근 조회·오프라인 가격과 DB를 나눠 서로 막거나 지우지 않는다.
 *
 * - 바꾸기는 한 거래 안에서 "지금 저장된 목록"에 적용한다. 두 탭이 함께 바꿔도 서로의 변경을 덮지 않는다
 * - 화면에는 아직 저장 중인 변경까지 미리 적용해 보인다. 저장하지 못하면 그 변경만 되돌리고 알린다
 * - 저장이 막힌 브라우저에서는 이 문서의 메모리에만 두고 `temporary`로 알린다
 */
import { applyOp, parseBasket, type Applied, type BasketInfo, type BasketItem, type BasketOp } from "@/lib/consumer/basket";
import { createStore, type StoreResult } from "@/lib/consumer/idb";

export type BasketState =
  /** 아직 읽지 않았다. 0종이라고 말하면 안 된다 */
  | { kind: "loading" }
  | { kind: "failed" }
  | { kind: "ready"; items: BasketItem[]; temporary: boolean };

export type BasketOutcome = Applied["outcome"] | "failed";

type Run = <T>(mode: IDBTransactionMode, work: (store: IDBObjectStore) => () => T) => Promise<StoreResult<T>>;
/** 다른 탭에 바뀐 것을 알린다 */
type Signal = { send: () => void; listen: (onChange: () => void) => () => void };

export const LOADING: BasketState = { kind: "loading" };

/** 상단 아이콘의 종류 수. 읽기 전이거나 읽지 못했으면 null(0종이라고 말하지 않는다) */
export const countOf = (state: BasketState): number | null => (state.kind === "ready" ? state.items.length : null);

export function createBasket(run: Run, signal: Signal) {
  let state: BasketState = LOADING;
  /** 저장된 목록. null이면 아직 읽지 못했다 */
  let base: BasketItem[] | null = null;
  let temporary = false;
  let pending: BasketOp[] = [];
  /** 읽기와 바꾸기를 부른 순서대로 하나씩 한다. 먼저 부른 읽기가 나중 결과를 덮지 않는다 */
  let queue: Promise<unknown> = Promise.resolve();
  const listeners = new Set<() => void>();
  let stopListening: (() => void) | null = null;

  const emit = (failed = false) => {
    if (base) state = { kind: "ready", items: pending.reduce((items, op) => applyOp(items, op).items, base), temporary };
    else if (failed) state = { kind: "failed" };
    for (const listener of listeners) listener();
  };
  const inOrder = <T>(work: () => Promise<T>): Promise<T> => {
    const result = queue.then(work);
    queue = result.catch(() => undefined);
    return result;
  };
  const keepInMemory = () => {
    temporary = true;
    base ??= [];
  };

  const refresh = () =>
    inOrder(async () => {
      if (temporary) return;
      const result = await run("readonly", (store) => {
        const all = store.getAll();
        return () => parseBasket(all.result);
      });
      if (result.ok) base = result.value;
      else if (result.reason === "unavailable") keepInMemory();
      emit(!result.ok);
    });

  const save = (op: BasketOp) =>
    run<Applied>("readwrite", (store) => {
      const all = store.getAll();
      let applied: Applied = { items: [], outcome: "same" };
      all.onsuccess = () => {
        const before = parseBasket(all.result);
        applied = applyOp(before, op);
        if (op.type === "clear") return void store.clear(); // 읽을 수 없는 값까지 지운다
        const kept = new Set(applied.items.map((i) => i.product_id));
        for (const item of before) if (!kept.has(item.product_id)) store.delete(item.product_id);
        for (const item of applied.items) if (!before.includes(item)) store.put(item);
      };
      return () => applied;
    });

  function dispatch(op: BasketOp): Promise<BasketOutcome> {
    pending = [...pending, op];
    emit();
    return inOrder(async () => {
      const result = temporary ? null : await save(op);
      pending = pending.filter((p) => p !== op);
      let outcome: BasketOutcome = "failed";
      if (result?.ok) {
        base = result.value.items;
        outcome = result.value.outcome;
        if (outcome === "done") signal.send();
      } else if (temporary || (result && !result.ok && result.reason === "unavailable")) {
        keepInMemory();
        const applied = applyOp(base!, op);
        base = applied.items;
        outcome = applied.outcome;
      }
      emit(outcome === "failed");
      return outcome;
    });
  }

  return {
    getState: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener);
      if (listeners.size === 1) {
        stopListening = signal.listen(() => void refresh());
        void refresh();
      }
      return () => {
        listeners.delete(listener);
        if (listeners.size === 0) stopListening?.();
      };
    },
    refresh: () => void refresh(),
    dispatch,
    /** 서버가 알려 준 이름·규격으로 맞춘다. 달라진 것이 없으면 저장소를 건드리지 않는다 */
    async describe(infos: readonly BasketInfo[]): Promise<void> {
      const op: BasketOp = { type: "describe", infos };
      if (state.kind === "ready" && applyOp(state.items, op).outcome === "done") await dispatch(op);
    },
  };
}

/** BroadcastChannel이 없는 브라우저와 잠들었던 탭은 화면으로 돌아올 때 다시 읽는다. */
function browserSignal(name: string): Signal {
  let channel: BroadcastChannel | null = null;
  const open = () => (channel ??= typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel(name));
  return {
    send: () => open()?.postMessage(null),
    listen(onChange) {
      const onVisible = () => document.visibilityState === "visible" && onChange();
      const opened = open();
      opened?.addEventListener("message", onChange);
      document.addEventListener("visibilitychange", onVisible);
      window.addEventListener("pageshow", onVisible);
      return () => {
        // 듣는 화면이 없으면 채널도 닫는다
        opened?.close();
        channel = null;
        document.removeEventListener("visibilitychange", onVisible);
        window.removeEventListener("pageshow", onVisible);
      };
    },
  };
}

export const basket = createBasket(createStore("ddooby-mart-basket", "items", "product_id"), browserSignal("ddooby-mart-basket"));
