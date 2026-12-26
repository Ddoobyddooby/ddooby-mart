/** IndexedDB 저장소 하나짜리 DB. 최근 조회(recent.ts)와 오프라인 가격(lib/offline/store.ts)이 각자 DB를 하나씩 쓴다. */

/** unavailable: 이 브라우저에서 저장소를 쓸 수 없음. failed: 있지만 읽지 못함 */
export type StoreResult<T> = { ok: true; value: T } | { ok: false; reason: "unavailable" | "failed" };

class Unavailable extends Error {}

export function createStore(dbName: string, storeName: string, keyPath: string) {
  let opening: Promise<IDBDatabase> | null = null;

  function openDb(): Promise<IDBDatabase> {
    // 한 연결을 나눠 써서 기록(쓰기) 다음의 읽기가 항상 그 결과를 본다
    opening ??= new Promise<IDBDatabase>((resolve, reject) => {
      let request: IDBOpenDBRequest;
      try {
        request = indexedDB.open(dbName, 1);
      } catch {
        return reject(new Unavailable()); // 저장소 차단·미지원
      }
      request.onupgradeneeded = () => request.result.createObjectStore(storeName, { keyPath });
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

  return async function run<T>(mode: IDBTransactionMode, work: (store: IDBObjectStore) => () => T): Promise<StoreResult<T>> {
    try {
      const db = await openDb();
      const value = await new Promise<T>((resolve, reject) => {
        const tx = db.transaction(storeName, mode);
        const read = work(tx.objectStore(storeName));
        tx.oncomplete = () => resolve(read());
        tx.onabort = tx.onerror = () => reject(tx.error);
      });
      return { ok: true, value };
    } catch (error) {
      return { ok: false, reason: error instanceof Unavailable ? "unavailable" : "failed" };
    }
  };
}
