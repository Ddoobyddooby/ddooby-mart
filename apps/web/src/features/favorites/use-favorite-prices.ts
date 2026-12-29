"use client";

import { useCallback, useState } from "react";
import type { RowPrice } from "@/features/search/product-row";
import { createFavoriteFeed, nextAsked, type FavoritePrices, type Unavailable } from "@/lib/consumer/favorite-prices";
import { favoriteProducts } from "@/lib/consumer/favorite-store";
import { toFavoriteProduct } from "@/lib/consumer/favorites";
import type { FeedOptions } from "@/lib/consumer/price-feed";
import { usePriceFeed } from "@/lib/consumer/use-price-feed";

const NO_IDS: readonly string[] = [];

/** 서버가 알려 준 새 이름·규격을 저장한 목록에도 맞춘다 */
function onLoaded(page: FavoritePrices) {
  void favoriteProducts.describe([...page.items.values()].flatMap((i) => (typeof i === "object" ? [toFavoriteProduct(i)] : [])));
}

/** 관심 상품들의 지금 가격. `enabled`가 아니면(오프라인·지역 확인 불가) 묻지 않고 앞서 받은 가격도 내보내지 않는다. */
export function useFavoritePrices(ids: readonly string[], regionCode: string, enabled: boolean) {
  const [asked, setAsked] = useState(ids);
  const next = nextAsked(asked, ids);
  if (next !== asked) setAsked(next);
  const key = (enabled ? next : NO_IDS).join(",");
  const create = useCallback(
    (on: Pick<FeedOptions<FavoritePrices, Unavailable>, "onState" | "onRegionGone">) => createFavoriteFeed(regionCode, key ? key.split(",") : NO_IDS, onLoaded, on),
    [key, regionCode],
  );
  const { state, start } = usePriceFeed(create);
  const page = state.kind === "ok" ? state.page : null;

  const priceOf = (id: string): RowPrice | "unavailable" => {
    if (!enabled) return "none";
    if (state.kind === "error") return "unknown";
    if (state.kind === "loading") return state.outline?.has(id) ? "unavailable" : "loading";
    const price = page?.items.get(id);
    return price === undefined || price === "unreadable" ? "unknown" : price;
  };
  return { priceOf, asOf: page?.as_of, failed: enabled && state.kind === "error", loading: enabled && state.kind === "loading", retry: start };
}
