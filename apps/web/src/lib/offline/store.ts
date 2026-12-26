/**
 * 가격 사본의 저장소(IndexedDB, 이 기기에만). 최근 조회(recent.ts)는 가격을 담지 않기로 한 저장소라 DB를 따로 둔다.
 * 기존 DB의 버전을 올리지 않으므로 최근 조회가 그대로 남고, 옛 화면이 열린 다른 탭 때문에 막히지도 않는다.
 */
import { createStore, type StoreResult } from "@/lib/consumer/idb";
import { isSuperseded, parseSaved, productKey, staleKeys, type Saved } from "@/lib/offline/saved";

const run = createStore("ddooby-mart-offline", "saved", "key");

/** 저장하고 오래된 것·넘친 것을 지운다. 다른 탭이 더 늦게 물어 받은 사본은 덮지 않는다. 실패해도 화면은 그대로 쓴다. */
export function saveOffline(saved: Saved): Promise<StoreResult<void>> {
  return run("readwrite", (store) => {
    const all = store.getAll();
    all.onsuccess = () => {
      const now = Date.now();
      if (isSuperseded(saved, all.result, now)) return;
      store.put(saved);
      const others = all.result.filter((v) => v?.key !== saved.key);
      for (const key of staleKeys([...others, saved], now, true)) store.delete(key);
    };
    return () => undefined;
  });
}

/** 저장한 것 모두. 7일이 지난 것과 읽을 수 없는 것은 지운다. 지금 보여도 되는지는 visibleAt이 가린다. */
export function readOffline(): Promise<StoreResult<Saved[]>> {
  return run("readwrite", (store) => {
    const all = store.getAll();
    all.onsuccess = () => {
      for (const key of staleKeys(all.result, Date.now(), false)) store.delete(key);
    };
    return () => all.result.map(parseSaved).filter((s) => s !== null);
  });
}

/** 온라인에서 없어진 것을 확인한 상품. 주소의 id는 대문자일 수 있다 */
export function forgetOfflineProduct(id: string): Promise<StoreResult<void>> {
  return run("readwrite", (store) => {
    store.delete(productKey(id.toLowerCase()));
    return () => undefined;
  });
}

/** 온라인에서 없어진 것을 확인한 지역의 홈과 상품. 다른 지역의 사본은 둔다 */
export function forgetOfflineRegion(code: string): Promise<StoreResult<void>> {
  return run("readwrite", (store) => {
    const all = store.getAll();
    all.onsuccess = () => {
      for (const saved of all.result.map(parseSaved)) if (saved?.region.code === code) store.delete(saved.key);
    };
    return () => undefined;
  });
}

export function clearOffline(): Promise<StoreResult<void>> {
  return run("readwrite", (store) => {
    store.clear();
    return () => undefined;
  });
}
