/**
 * 최근 조회(IndexedDB, 이 기기에만). 사용자가 상품을 실제로 열 때만 `recordRecent`를 부른다.
 * 상품을 알아볼 정보만 담고 가격은 담지 않는다(오래된 가격을 다시 보여 주지 않기 위해).
 * T23 상품 상세는 같은 함수로 주소를 직접 연 경우도 기록한다.
 */

export type RecentProduct = {
  product_id: string;
  name: string;
  /** 예: "국산 · 1kg" */
  spec: string;
  category_code: string;
};
type Stored = RecentProduct & { viewed_at: number };

/** unavailable: 이 브라우저에서 저장소를 쓸 수 없음. failed: 있지만 읽지 못함 */
export type RecentResult<T> = { ok: true; value: T } | { ok: false; reason: "unavailable" | "failed" };

export const RECENT_KEEP = 20;
export const RECENT_SHOWN = 5;
const DB_NAME = "ddooby-mart";
const STORE = "recent_products";

class Unavailable extends Error {}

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

let opening: Promise<IDBDatabase> | null = null;

function openDb(): Promise<IDBDatabase> {
  // 한 연결을 나눠 써서 기록(쓰기) 다음의 읽기가 항상 그 결과를 본다
  opening ??= new Promise<IDBDatabase>((resolve, reject) => {
    let request: IDBOpenDBRequest;
    try {
      request = indexedDB.open(DB_NAME, 1);
    } catch {
      return reject(new Unavailable()); // 저장소 차단·미지원
    }
    request.onupgradeneeded = () => request.result.createObjectStore(STORE, { keyPath: "product_id" });
    request.onerror = () => reject(new Unavailable());
    request.onblocked = () => reject(new Error("blocked"));
    request.onsuccess = () => {
      const db = request.result;
      const forget = () => { opening = null; };
      db.onversionchange = () => { db.close(); forget(); };
      db.onclose = forget;
      resolve(db);
    };
  }).catch((error: unknown) => {
    opening = null; // 다시 시도할 수 있게
    throw error;
  });
  return opening;
}

async function run<T>(mode: IDBTransactionMode, work: (store: IDBObjectStore) => () => T): Promise<RecentResult<T>> {
  try {
    const db = await openDb();
    const value = await new Promise<T>((resolve, reject) => {
      const tx = db.transaction(STORE, mode);
      const read = work(tx.objectStore(STORE));
      tx.oncomplete = () => resolve(read());
      tx.onabort = tx.onerror = () => reject(tx.error);
    });
    return { ok: true, value };
  } catch (error) {
    return { ok: false, reason: error instanceof Unavailable ? "unavailable" : "failed" };
  }
}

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

export function findRecent(productId: string): Promise<RecentResult<RecentProduct | null>> {
  return run("readonly", (store) => {
    const one = store.get(productId);
    return () => (isStored(one.result) ? one.result : null);
  });
}
