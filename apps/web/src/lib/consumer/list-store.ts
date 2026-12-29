/**
 * 이 기기에만 두는 목록의 저장소(IndexedDB). 장바구니(basket-store.ts)와 관심 상품·마트(favorite-store.ts)가 함께 쓴다.
 *
 * - 바꾸기는 한 거래 안에서 "지금 저장된 목록"에 적용한다. 두 탭이 함께 바꿔도 서로의 변경을 덮지 않는다
 * - 화면에는 아직 저장 중인 변경까지 미리 적용해 보인다. 저장하지 못하면 그 변경만 되돌리고 알린다
 * - 저장이 막힌 브라우저에서는 이 문서의 메모리에만 두고 `temporary`로 알린다
 */
import type { StoreResult } from "@/lib/consumer/idb";

export type ListState<T> =
  /** 아직 읽지 않았다. 비었다고 말하면 안 된다 */
  | { kind: "loading" }
  | { kind: "failed" }
  | { kind: "ready"; items: T[]; temporary: boolean };

/** full: 자리가 차서 넣지 못함. same: 바꿀 것이 없었음 */
export type Applied<T> = { items: T[]; outcome: "done" | "same" | "full" };
export type Outcome = Applied<unknown>["outcome"] | "failed";

export type ListRules<T, Op> = {
  /** 저장소에서 꺼낸 값. 모양이 다른 것은 버리고 화면에 보일 순서로 돌려준다 */
  parse: (values: readonly unknown[]) => T[];
  /** 저장과 화면이 함께 쓴다. 바뀌지 않은 항목은 같은 객체로 돌려준다(그 항목은 다시 쓰지 않는다) */
  apply: (items: T[], op: Op) => Applied<T>;
  keyOf: (item: T) => string;
};

export type Run = <T>(mode: IDBTransactionMode, work: (store: IDBObjectStore) => () => T) => Promise<StoreResult<T>>;
/** 다른 탭에 바뀐 것을 알린다 */
export type Signal = { send: () => void; listen: (onChange: () => void) => () => void };

export const LOADING: ListState<never> = { kind: "loading" };

export function createListStore<T, Op extends { type: string }>(run: Run, signal: Signal, { parse, apply, keyOf }: ListRules<T, Op>) {
  let state: ListState<T> = LOADING;
  /** 저장된 목록. null이면 아직 읽지 못했다 */
  let base: T[] | null = null;
  let temporary = false;
  let pending: Op[] = [];
  /** 읽기와 바꾸기를 부른 순서대로 하나씩 한다. 먼저 부른 읽기가 나중 결과를 덮지 않는다 */
  let queue: Promise<unknown> = Promise.resolve();
  const listeners = new Set<() => void>();
  let stopListening: (() => void) | null = null;

  const emit = (failed = false) => {
    if (base) state = { kind: "ready", items: pending.reduce((items, op) => apply(items, op).items, base), temporary };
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
        return () => parse(all.result);
      });
      if (result.ok) base = result.value;
      else if (result.reason === "unavailable") keepInMemory();
      emit(!result.ok);
    });

  const save = (op: Op) =>
    run<Applied<T>>("readwrite", (store) => {
      const all = store.getAll();
      let applied: Applied<T> = { items: [], outcome: "same" };
      all.onsuccess = () => {
        const before = parse(all.result);
        applied = apply(before, op);
        if (op.type === "clear") return void store.clear(); // 읽을 수 없는 값까지 지운다
        const kept = new Set(applied.items.map(keyOf));
        for (const item of before) if (!kept.has(keyOf(item))) store.delete(keyOf(item));
        for (const item of applied.items) if (!before.includes(item)) store.put(item);
      };
      return () => applied;
    });

  function dispatch(op: Op): Promise<Outcome> {
    pending = [...pending, op];
    emit();
    return inOrder(async () => {
      const result = temporary ? null : await save(op);
      pending = pending.filter((p) => p !== op);
      let outcome: Outcome = "failed";
      if (result?.ok) {
        base = result.value.items;
        outcome = result.value.outcome;
        if (outcome === "done") signal.send();
      } else if (temporary || (result && !result.ok && result.reason === "unavailable")) {
        keepInMemory();
        const applied = apply(base!, op);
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
    /** 달라질 것이 있을 때만 저장소를 건드린다 */
    async dispatchIfChanged(op: Op): Promise<void> {
      if (state.kind === "ready" && apply(state.items, op).outcome === "done") await dispatch(op);
    },
  };
}

/** BroadcastChannel이 없는 브라우저와 잠들었던 탭은 화면으로 돌아올 때 다시 읽는다. */
export function browserSignal(name: string): Signal {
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
