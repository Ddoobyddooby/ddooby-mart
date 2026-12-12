/** 서버 전용(next/headers 쿠키 사용). 가격·행사·출처(T08) 관리자 API 조회. 클라이언트 컴포넌트에서 가져오지 않는다. */
import { PAGE_LIMIT, activeQuery, isUuid, type ActiveFilter, type Page } from "@/lib/admin/catalog";
import { adminApi } from "@/lib/admin/catalog-server";
import {
  parsePage,
  parsePriceDetail,
  parsePriceRecord,
  parsePriceSource,
  parsePromotion,
  type PriceDetail,
  type PriceRecord,
  type PriceSource,
  type PriceType,
  type Promotion,
  type SourceType,
  type StateFilter,
} from "@/lib/admin/prices";
import { parseItemsPage, parseStoreProduct, type StoreProduct } from "@/lib/admin/products";
import type { Fetched } from "@/lib/admin/products-server";

const MAX_ALL_PAGES = 10;

/** 여러 쪽을 이어 받는다(최대 1,000건). 넘으면 truncated. */
async function collectAll<T>(fetchPage: (cursor?: string) => Promise<Fetched<Page<T>>>): Promise<Fetched<{ items: T[]; truncated: boolean }>> {
  const items: T[] = [];
  let cursor: string | undefined;
  for (let page = 0; page < MAX_ALL_PAGES; page += 1) {
    const result = await fetchPage(cursor);
    if (!result.ok) return result;
    items.push(...result.value.items);
    if (!result.value.nextCursor) return { ok: true, value: { items, truncated: false } };
    cursor = result.value.nextCursor;
  }
  return { ok: true, value: { items, truncated: true } };
}

// ───────────────────────────── 가격 ─────────────────────────────

export type PriceListOptions = {
  storeId?: string;
  storeProductId?: string;
  productId?: string;
  promotionId?: string;
  state: StateFilter;
  priceType?: PriceType;
  cursor?: string;
  limit?: number;
};

/** 필터가 하나는 있어야 한다(계약 보완 1: 없으면 422 filter_required). 호출 쪽이 확인한다. */
export function hasPriceFilter(options: Pick<PriceListOptions, "storeId" | "storeProductId" | "productId" | "promotionId">): boolean {
  return Boolean(options.storeId || options.storeProductId || options.productId || options.promotionId);
}

export async function listPrices(options: PriceListOptions): Promise<Fetched<Page<PriceRecord>>> {
  const result = await adminApi({
    method: "GET",
    path: "/api/v1/admin/prices",
    query: {
      store_id: options.storeId,
      store_product_id: options.storeProductId,
      product_id: options.productId,
      promotion_id: options.promotionId,
      state: options.state,
      price_type: options.priceType,
      limit: String(options.limit ?? PAGE_LIMIT),
      cursor: options.cursor,
    },
  });
  if (!result.ok) return { ok: false, status: result.status };
  const page = parsePage(result.data, parsePriceRecord);
  return page ? { ok: true, value: page } : { ok: false, status: null };
}

export async function getPrice(id: string): Promise<Fetched<PriceDetail>> {
  if (!isUuid(id)) return { ok: false, status: 404 };
  const result = await adminApi({ method: "GET", path: `/api/v1/admin/prices/${id}` });
  if (!result.ok) return { ok: false, status: result.status };
  const detail = parsePriceDetail(result.data);
  return detail ? { ok: true, value: detail } : { ok: false, status: null };
}

// ───────────────────────────── 행사 ─────────────────────────────

export type PromotionListOptions = { storeId?: string; filter: ActiveFilter; current?: boolean; cursor?: string; limit?: number };

export async function listPromotions(options: PromotionListOptions): Promise<Fetched<Page<Promotion>>> {
  const result = await adminApi({
    method: "GET",
    path: "/api/v1/admin/promotions",
    query: {
      store_id: options.storeId,
      active: activeQuery(options.filter),
      current: options.current ? "true" : undefined,
      limit: String(options.limit ?? PAGE_LIMIT),
      cursor: options.cursor,
    },
  });
  if (!result.ok) return { ok: false, status: result.status };
  const page = parsePage(result.data, parsePromotion);
  return page ? { ok: true, value: page } : { ok: false, status: null };
}

export function listAllPromotions(options: Omit<PromotionListOptions, "cursor" | "limit">) {
  return collectAll((cursor) => listPromotions({ ...options, cursor, limit: 100 }));
}

export async function getPromotion(id: string): Promise<Fetched<Promotion>> {
  if (!isUuid(id)) return { ok: false, status: 404 };
  const result = await adminApi({ method: "GET", path: `/api/v1/admin/promotions/${id}` });
  if (!result.ok) return { ok: false, status: result.status };
  const promotion = parsePromotion(result.data);
  return promotion ? { ok: true, value: promotion } : { ok: false, status: null };
}

// ───────────────────────────── 출처·마트별 상품 ─────────────────────────────

async function listSources(options: { storeId?: string; sourceType?: SourceType; cursor?: string; limit?: number }): Promise<Fetched<Page<PriceSource>>> {
  const result = await adminApi({
    method: "GET",
    path: "/api/v1/admin/price-sources",
    query: { store_id: options.storeId, source_type: options.sourceType, limit: String(options.limit ?? 100), cursor: options.cursor },
  });
  if (!result.ok) return { ok: false, status: result.status };
  const page = parsePage(result.data, parsePriceSource);
  return page ? { ok: true, value: page } : { ok: false, status: null };
}

/** 출처 화면: 조건에 맞는 출처 전부(최대 1,000건). */
export function listAllSources(options: { storeId?: string; sourceType?: SourceType }) {
  return collectAll((cursor) => listSources({ ...options, cursor }));
}

/**
 * 한 마트에서 고를 수 있는 출처: 그 마트 출처 + 공유 출처(store_id 없음).
 * 공유 출처만 거르는 필터가 계약에 없어 전체를 받아 나눈다(관리자 수십~수백 건 규모).
 */
export async function listSourcesForStore(storeId: string): Promise<Fetched<{ items: PriceSource[]; truncated: boolean }>> {
  const all = await collectAll((cursor) => listSources({ cursor }));
  if (!all.ok) return all;
  return { ok: true, value: { items: all.value.items.filter((source) => source.storeId === null || source.storeId === storeId), truncated: all.value.truncated } };
}

async function listStoreProductsByStore(storeId: string, cursor?: string): Promise<Fetched<Page<StoreProduct>>> {
  const result = await adminApi({
    method: "GET",
    path: "/api/v1/admin/store-products",
    query: { store_id: storeId, limit: "100", cursor },
  });
  if (!result.ok) return { ok: false, status: result.status };
  const page = parseItemsPage(result.data, parseStoreProduct);
  return page ? { ok: true, value: page } : { ok: false, status: null };
}

/** 가격을 넣을 수 있는(실효 활성) 마트별 상품만. */
export async function listActiveStoreProducts(storeId: string): Promise<Fetched<{ items: StoreProduct[]; truncated: boolean }>> {
  const all = await collectAll((cursor) => listStoreProductsByStore(storeId, cursor));
  if (!all.ok) return all;
  return { ok: true, value: { items: all.value.items.filter((item) => item.effectiveActive), truncated: all.value.truncated } };
}
