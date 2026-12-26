/** 온라인에서 읽고 오프라인 사본에 반영한다. 읽었으면 저장, 없다는 답(404)이면 지우고, 실패·중단이면 그대로 둔다. */
import { fetchHomeDeals } from "@/lib/consumer/deals";
import type { Product } from "@/lib/consumer/product";
import { loadProductPrices } from "@/lib/consumer/product-prices";
import type { Region } from "@/lib/consumer/region";
import { savedHome, savedProduct } from "@/lib/offline/saved";
import { forgetOfflineProduct, forgetOfflineRegion, saveOffline } from "@/lib/offline/store";

type Options = { signal?: AbortSignal; fetcher?: typeof fetch };

export async function loadHomeAndSave(region: Region, options: Options) {
  const askedAt = Date.now();
  const result = await fetchHomeDeals(region.code, options);
  if (result.kind === "ok") void saveOffline(savedHome(region, result.page, askedAt));
  else if (result.kind === "region-gone") void forgetOfflineRegion(region.code);
  return result;
}

export async function loadProductAndSave(product: Product, region: Region, options: Options) {
  const askedAt = Date.now();
  const result = await loadProductPrices(product.id, region.code, options);
  if (result.kind === "ok") void saveOffline(savedProduct(product, region, result, askedAt));
  else if (result.kind === "region-gone") void forgetOfflineProduct(product.id);
  return result;
}
