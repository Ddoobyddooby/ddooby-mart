/**
 * 관심 상품의 지금 가격(contract 5.24). 브라우저에서 같은 출처 프록시로 읽고, 갱신 규칙은 price-feed.ts.
 * 상품 하나는 검색 항목(5.16)과 모양이 같아 search.ts의 검사를 그대로 쓴다. 가격은 저장하지 않는다.
 */
import type { Schema } from "@ddooby-mart/api-client";

import { createPriceFeed, stopwatch, type FeedOptions, type FeedResult, type FeedState, type PriceFeed } from "@/lib/consumer/price-feed";
import { isTimeOrNull } from "@/lib/consumer/product-prices";
import { isObj, isTime } from "@/lib/consumer/response-check";
import { parseItem, priceTtl, type SearchItem } from "@/lib/consumer/search";

/** unavailable: 지금 볼 수 없는 상품. unreadable: 답이 왔지만 믿을 수 없는 값(볼 수 없다고 말하면 안 된다) */
export type FavoritePrice = SearchItem | "unavailable" | "unreadable";
export type FavoritePrices = { as_of: string; items: ReadonlyMap<string, FavoritePrice> };
/** 다시 읽는 동안에도 남겨 두는 것: 지금 볼 수 없는 상품의 id */
export type Unavailable = ReadonlySet<string>;

/** 요청한 상품과 순서가 하나라도 어긋나면 다른 상품의 가격일 수 있어 전체를 실패로 본다. */
export function parseFavoritePrices(data: unknown, ids: readonly string[]): { page: FavoritePrices; ttl: number } | null {
  if (!isObj(data) || !isTime(data.as_of) || !isTimeOrNull(data.refresh_at)) return null;
  if (!Array.isArray(data.items) || data.items.length !== ids.length) return null;
  const items = new Map<string, FavoritePrice>();
  for (const [n, o] of data.items.entries()) {
    const id = ids[n]!;
    if (!isObj(o) || o.product_id !== id) return null;
    if (o.status === "UNAVAILABLE" && o.product === null) items.set(id, "unavailable");
    else if (o.status === "OK") {
      const item = parseItem(o.product);
      if (item && item.id !== id) return null;
      items.set(id, item ?? "unreadable");
    } else return null;
  }
  const ttl = priceTtl(data.as_of, data.refresh_at as string | null, [...items.values()].filter((i) => typeof i === "object"));
  return ttl === null ? null : { page: { as_of: data.as_of, items }, ttl };
}

export async function loadFavoritePrices(
  regionCode: string,
  ids: readonly string[],
  { signal, fetcher = fetch }: { signal?: AbortSignal; fetcher?: typeof fetch } = {},
): Promise<FeedResult<FavoritePrices>> {
  const response = await fetcher("/api/v1/products/lookup", {
    method: "POST",
    cache: "no-store",
    credentials: "omit",
    headers: { accept: "application/json", "content-type": "application/json" },
    body: JSON.stringify({ region: regionCode, product_ids: [...ids] } satisfies Schema<"ProductLookupRequest">),
    signal,
  });
  if (response.status === 404) return { kind: "region-gone" };
  if (response.status === 422) return { kind: "rejected" };
  const parsed = response.ok ? parseFavoritePrices(await response.json(), ids) : null;
  return parsed ? { kind: "ok", ...parsed } : { kind: "error" };
}

/** 물을 것이 없거나 오프라인일 때. 아무것도 읽지 않는다 */
const IDLE: PriceFeed = { start() {}, more() {}, resume() {}, suspend() {}, stop() {} };

export function createFavoriteFeed(
  regionCode: string,
  ids: readonly string[],
  onLoaded: (page: FavoritePrices) => void,
  on: Pick<FeedOptions<FavoritePrices, Unavailable>, "onState" | "onRegionGone">,
): PriceFeed {
  if (ids.length === 0) return IDLE;
  return createPriceFeed<FavoritePrices, Unavailable>({
    ...on,
    outlineOf: (page) => new Set([...page.items].filter(([, price]) => price === "unavailable").map(([id]) => id)),
    load: async (signal) => {
      const elapsed = stopwatch();
      const result = await loadFavoritePrices(regionCode, ids, { signal });
      if (result.kind === "ok" && !signal.aborted && elapsed() < result.ttl) onLoaded(result.page);
      return result;
    },
  });
}

/** 한 줄에 보일 가격. 읽지 못한 것(unknown)을 볼 수 없는 상품이나 가격 없음으로 말하지 않는다. */
export function priceIn(state: FeedState<FavoritePrices, Unavailable>, id: string): SearchItem | "unavailable" | "unknown" | "loading" {
  if (state.kind === "error") return "unknown";
  if (state.kind === "loading") return state.outline?.has(id) ? "unavailable" : "loading";
  const price = state.page.items.get(id);
  return price === undefined || price === "unreadable" ? "unknown" : price;
}

/** 이미 물은 상품만 남았으면(하나를 뺌·순서 바뀜·되돌림) 다시 묻지 않고 받은 가격을 그대로 쓴다. */
export const nextAsked = (asked: readonly string[], ids: readonly string[]): readonly string[] => (ids.every((id) => asked.includes(id)) ? asked : ids);
