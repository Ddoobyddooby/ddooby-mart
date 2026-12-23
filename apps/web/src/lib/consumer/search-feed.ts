/** 검색 결과의 갱신. 다시 읽을 때는 보던 만큼, 뒤로 왔을 때는 방문 기록에 저장한 만큼 한 번에 채운다. */
import { createPriceFeed, type FeedOptions } from "@/lib/consumer/price-feed";
import { PAGE_SIZE, loadSearch, type SearchConditions, type SearchItem, type SearchPage, type SearchProduct } from "@/lib/consumer/search";
import { placeKey, readPlace } from "@/lib/consumer/search-place";

function withoutPrice(item: SearchItem): SearchProduct {
  const product: Partial<SearchItem> = { ...item };
  delete product.regular;
  delete product.on_deal;
  return product as SearchProduct;
}
const outlineOf = (page: SearchPage) => page.items.map(withoutPrice);

export function createSearchFeed(
  conditions: SearchConditions,
  regionCode: string,
  on: Pick<FeedOptions<SearchPage, SearchProduct[]>, "onState" | "onRegionGone">,
) {
  const key = placeKey(conditions, regionCode);
  return createPriceFeed<SearchPage, SearchProduct[]>({
    ...on,
    outlineOf,
    load: (signal, outline) => loadSearch(conditions, regionCode, { signal, count: Math.max(PAGE_SIZE, outline?.length ?? readPlace(key)?.count ?? 0) }),
    loadMore: (signal, after) => loadSearch(conditions, regionCode, { signal, after }),
  });
}
