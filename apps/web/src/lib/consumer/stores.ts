/** 마트 이름·주소(GET /stores, /stores/{id}). 서버 컴포넌트에서만 부른다. 가격은 price-list.ts가 브라우저에서 읽는다. */
import type { Schema } from "@ddooby-mart/api-client";

import { isObj, isText } from "@/lib/consumer/response-check";
import { getApiBaseUrl } from "@/lib/env";

export type Store = Pick<Schema<"StorePublic">, "id" | "region_code" | "name" | "address">;
/** missing: 없거나 비활성이거나 마트 주소가 아님. error: 있는지 모름 */
export type StoreResult = { kind: "ok"; store: Store } | { kind: "missing" } | { kind: "error" };

type Options = { baseUrl?: URL | null; fetcher?: typeof fetch };
const TIMEOUT_MS = 5_000;
const PAGES_MAX = 10;
const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

/** 읽을 수 없는 주소는 없는 것으로 본다. 지도는 이름과 지역으로 찾을 수 있다. */
export function parseStore(o: unknown): Store | null {
  if (!isObj(o) || !isText(o.id) || !isText(o.name) || !isText(o.region_code)) return null;
  return { id: o.id, name: o.name, region_code: o.region_code, address: isText(o.address) ? o.address : null };
}

function get(path: string, { baseUrl = getApiBaseUrl(), fetcher = fetch }: Options, signal: AbortSignal): Promise<Response> {
  if (!baseUrl) throw new Error("API_BASE_URL");
  return fetcher(new URL(`/api/v1${path}`, baseUrl), { cache: "no-store", headers: { accept: "application/json" }, signal });
}

/** 지역의 활성 마트 전체(이름순). 일부만 읽혔으면 그 마트만 있는 것처럼 보이지 않게 null */
export async function fetchStores(regionCode: string, options: Options = {}): Promise<Store[] | null> {
  const signal = AbortSignal.timeout(TIMEOUT_MS);
  const stores = new Map<string, Store>();
  let cursor: string | null = null;
  try {
    for (let i = 0; i < PAGES_MAX; i++) {
      const query = new URLSearchParams({ region: regionCode, limit: "100", ...(cursor ? { cursor } : null) });
      const response = await get(`/stores?${query}`, options, signal);
      const data: unknown = response.ok ? await response.json() : null;
      if (!isObj(data) || !Array.isArray(data.items)) return null;
      for (const item of data.items) {
        const store = parseStore(item);
        if (!store) return null;
        stores.set(store.id, store);
      }
      if (!isText(data.next_cursor)) return [...stores.values()];
      cursor = data.next_cursor;
    }
  } catch {
    // 연결 실패·시간 초과·JSON 아님
  }
  return null;
}

export async function fetchStore(id: string, options: Options = {}): Promise<StoreResult> {
  if (!UUID.test(id)) return { kind: "missing" };
  try {
    const response = await get(`/stores/${id}`, options, AbortSignal.timeout(TIMEOUT_MS));
    if (response.status === 404) return { kind: "missing" };
    const store = response.ok ? parseStore(await response.json()) : null;
    return store ? { kind: "ok", store } : { kind: "error" };
  } catch {
    return { kind: "error" };
  }
}

/** 다른 지역의 마트는 그 지역 화면에 보이지 않는다. */
export const storeInRegion = (result: StoreResult, regionCode: string): StoreResult =>
  result.kind === "ok" && result.store.region_code !== regionCode ? { kind: "missing" } : result;

/** 주소로 고른 마트가 이 지역에 없는지. stores가 null이면 목록을 읽지 못한 것이라 없다고 단정하지 않는다. */
export const isUnknownStore = (wanted: string, stores: readonly Pick<Store, "id">[] | null): boolean =>
  wanted !== "" && stores !== null && !stores.some((s) => s.id === wanted);

/**
 * 네이버 지도 웹 검색. 주소가 없으면 지역 이름을 붙여 같은 이름의 다른 동네 마트를 줄인다.
 * 형식은 2026-12-25에 서울역 1건으로 확인했다(공식 문서로 정해진 주소는 아니다).
 */
export const naverMapHref = ({ name, address }: Pick<Store, "name" | "address">, regionName: string) =>
  `https://map.naver.com/p/search/${encodeURIComponent(`${name} ${address ?? regionName}`)}`;
