/**
 * 최근 조회(IndexedDB, 이 기기에만). 상품 상세가 상품을 읽는 데 성공했을 때만 `recordRecent`를 부른다.
 * 상품을 알아볼 정보만 담고 가격은 담지 않는다(오래된 가격을 다시 보여 주지 않기 위해).
 * 누른 링크가 아니라 열린 화면이 기록하므로 주소로 직접 열어도 남고, 없는 상품은 남지 않는다.
 */
import { createStore, type StoreResult } from "@/lib/consumer/idb";

export type RecentProduct = {
  product_id: string;
  name: string;
  /** 예: "국산 · 1kg" */
  spec: string;
  category_code: string;
};
type Stored = RecentProduct & { viewed_at: number };

export type RecentResult<T> = StoreResult<T>;

export const RECENT_KEEP = 20;
export const RECENT_SHOWN = 5;

export function isStored(value: unknown): value is Stored {
  const v = value as Partial<Stored> | null;
  return (
    typeof v === "object" && v !== null &&
    typeof v.product_id === "string" && typeof v.name === "string" && typeof v.spec === "string" &&
    typeof v.category_code === "string" && typeof v.viewed_at === "number"
  );
}

/** 최근에 연 순서. 모양이 다른 값(예전 버전·손상)은 버린다. */
export function newestFirst(values: readonly unknown[]): Stored[] {
  return values.filter(isStored).sort((a, b) => b.viewed_at - a.viewed_at || a.product_id.localeCompare(b.product_id));
}

const run = createStore("ddooby-mart", "recent_products", "product_id");

/** 기록하고, 오래된 것은 RECENT_KEEP개만 남기고 지운다. 실패해도 화면 이동을 막지 않는다. */
export function recordRecent(item: RecentProduct, now: number = Date.now()): Promise<RecentResult<void>> {
  const { product_id, name, spec, category_code } = item;
  return run("readwrite", (store) => {
    store.put({ product_id, name, spec, category_code, viewed_at: now } satisfies Stored);
    const all = store.getAll();
    all.onsuccess = () => {
      for (const old of newestFirst(all.result).slice(RECENT_KEEP)) store.delete(old.product_id);
    };
    return () => undefined;
  });
}

export function listRecent(): Promise<RecentResult<RecentProduct[]>> {
  return run("readonly", (store) => {
    const all = store.getAll();
    return () => newestFirst(all.result).slice(0, RECENT_SHOWN);
  });
}
