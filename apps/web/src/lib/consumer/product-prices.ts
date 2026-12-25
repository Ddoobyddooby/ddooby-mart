/**
 * 상품 상세의 가격 비교(contract 5.17). 브라우저에서 같은 출처 프록시로 읽고, 갱신 규칙은 price-feed.ts.
 * 여기서는 응답 검사와 문구를 맡는다. 순위·통계는 서버 값을 그대로 쓰고 계산하지 않는다(PLAN 2절).
 */
import type { Schema } from "@ddooby-mart/api-client";

import { validTerms } from "@/lib/consumer/deals";
import { SOURCE_LABELS, UNIT_LABELS, unitPriceText } from "@/lib/consumer/offer-text";
import type { FeedResult } from "@/lib/consumer/price-feed";
import { hasSpec, isCount, isKeyOf, isObj, isPositive, isText, isTime, isUnitValue, isWon, type Obj } from "@/lib/consumer/response-check";
import { parseItem, type RegularPrice, type SearchProduct } from "@/lib/consumer/search";

type ApiPrice = Schema<"StorePrice">;
type PriceType = ApiPrice["price_type"];
/** value가 null이면 단위가격을 낼 수 없는 행사·조건부 가격이다(100g 기준 상품의 1망 등). 일반가와 지난 가격에는 항상 있다 */
export type StorePrice = Omit<ApiPrice, "price_type" | "representative" | "freshness">;
export type DealPrice = StorePrice & { price_type: Exclude<PriceType, "REGULAR"> };
export type Basis = Pick<Schema<"ProductPrices">, "base_quantity" | "base_unit">;
export type Differ = Schema<"RelatedProduct">["differs"][number];
export type RelatedItem = SearchProduct & { regular: RegularPrice; on_deal: boolean; value: string | null; differs: Differ[] };

/** incomplete: 믿을 수 없는 값이라 뺀 행이 있다. 비어 있어도 "없다"고 말하면 안 된다 */
export type Rows<T> = { items: T[]; incomplete: boolean };
/** received: 서버가 보낸 수. total보다 작으면 나머지는 볼 수 없다 */
export type Related = Rows<RelatedItem> & { total: number; received: number };
export type RegularGroup = Rows<StorePrice> & {
  store_count: number;
  /**
   * 2곳 이상이고 값이 온전할 때만. 최저와 평균은 항상 같은 기준이다.
   * sale: 판매가(규격이 같은 상품). unit: 단위가격(규격 없는 상품은 양이 달라 판매가를 견줄 수 없다)
   */
  stats: { by: "sale" | "unit"; lowest: string; average: string } | null;
  /** 가장 낮은 비교 값. 같은 값이면 모두 "최저"다. 1곳이면 null */
  lowest: string | null;
};
export type ProductPrices = {
  as_of: string;
  basis: Basis;
  regular: RegularGroup;
  promotions: Rows<DealPrice>;
  conditional: Rows<DealPrice>;
  past: Rows<StorePrice>;
  unit: Related;
  similar: Related;
};

// ───────────────────────────── 응답 검사 ─────────────────────────────

const DIFFERS: Record<Differ, string> = { brand: "브랜드", origin: "원산지", grade: "등급", variety: "품종", storage: "보관 방법" };
export const CONDITIONAL: Record<Exclude<PriceType, "REGULAR" | "PROMOTION">, true> = { MEMBER: true, CARD: true, BULK: true, MULTIBUY: true, CLEARANCE: true };

export const isTimeOrNull = (v: unknown) => v === null || isTime(v);

export function parsePrice(o: unknown, type: unknown): StorePrice | null {
  if (!isObj(o) || o.price_type !== type || !isText(o.price_id) || !isText(o.store_id) || !isText(o.store_name)) return null;
  if (!isUnitValue(o.value) && (o.value !== null || type === "REGULAR")) return null;
  if (!isWon(o.sale_price) || !hasSpec(o) || !isTime(o.observed_at) || !isKeyOf(SOURCE_LABELS, o.source_type)) return null;
  if (!isTimeOrNull(o.valid_from) || !isTimeOrNull(o.valid_until)) return null;
  if (o.valid_from !== null && o.valid_until !== null && Date.parse(o.valid_from as string) >= Date.parse(o.valid_until as string)) return null;
  // 조건을 다 읽지 못하면 누구나 사는 가격처럼 보일 수 있다
  if (type !== "REGULAR" && !validTerms(o)) return null;
  // 정상가 없이는 할인율도 보여 주지 않는다
  const regular_price = isWon(o.regular_price) ? (o.regular_price as string) : null;
  const discount_rate = regular_price !== null && isPositive(o.discount_rate) ? (o.discount_rate as string) : null;
  return { ...(o as ApiPrice), regular_price, discount_rate };
}

export function rowsOf<V, T>(values: readonly V[], parse: (value: V) => T | null): Rows<T> {
  const items = values.map(parse).filter((v) => v !== null);
  return { items, incomplete: items.length < values.length };
}

function parseRelatedItem(o: unknown): RelatedItem | null {
  const item = parseItem(o);
  if (!item || !item.regular || item.regular === "invalid") return null;
  const { value, comparable, differs } = o as Obj;
  if (comparable === true ? !isUnitValue(value) : comparable !== false || value !== null) return null;
  const known = Array.isArray(differs) ? differs.filter((d): d is Differ => isKeyOf(DIFFERS, d)) : [];
  return { ...item, regular: item.regular, value: value as string | null, differs: known };
}

function parseRelated(v: unknown): Related | null {
  if (!isObj(v) || !Array.isArray(v.items) || !isCount(v.total, v.items.length)) return null;
  return { ...rowsOf(v.items, parseRelatedItem), total: v.total as number, received: v.items.length };
}

function parseRegular(group: Obj | undefined): RegularGroup {
  if (!group) return { items: [], incomplete: false, store_count: 0, stats: null, lowest: null };
  const rows = rowsOf(group.prices as unknown[], (p) => parsePrice(p, "REGULAR"));
  const { store_count, average, average_sale_price: averageSale } = group;
  const count = isCount(store_count, 1) ? (store_count as number) : rows.items.length;
  const lowest = count > 1 && isUnitValue(group.lowest) ? (group.lowest as string) : null;
  const cheapest = rows.items.find((p) => p.value === lowest);
  let stats: RegularGroup["stats"] = null;
  if (lowest !== null && cheapest && isWon(averageSale)) stats = { by: "sale", lowest: cheapest.sale_price, average: averageSale as string };
  else if (lowest !== null && isUnitValue(average)) stats = { by: "unit", lowest, average: average as string };
  return { ...rows, store_count: count, stats, lowest };
}

/** 행 하나가 이상하면 그 행만 뺀다. 묶음의 뜻이나 표시 기한을 알 수 없는 응답은 전체를 실패로 본다. */
export function parseProductPrices(data: unknown): { page: ProductPrices; ttl: number } | null {
  if (!isObj(data) || !isTime(data.as_of) || !isTimeOrNull(data.refresh_at)) return null;
  if (!isPositive(data.base_quantity) || !isKeyOf(UNIT_LABELS, data.base_unit)) return null;
  if (!Array.isArray(data.groups) || !Array.isArray(data.past)) return null;
  const [unit, similar] = [parseRelated(data.unit), parseRelated(data.similar)];
  if (!unit || !similar) return null;

  const groups = new Map<unknown, Obj>();
  for (const g of data.groups as unknown[]) {
    if (!isObj(g) || !Array.isArray(g.prices) || groups.has(g.bucket)) return null;
    if (g.bucket !== "REGULAR" && g.bucket !== "PROMOTION" && !isKeyOf(CONDITIONAL, g.bucket)) return null;
    groups.set(g.bucket, g);
  }
  const deals = (buckets: unknown[]) =>
    rowsOf(
      buckets.flatMap((bucket) => (groups.get(bucket)!.prices as unknown[]).map((price) => ({ bucket, price }))),
      (v) => parsePrice(v.price, v.bucket) as DealPrice | null,
    );

  const { as_of, refresh_at } = data as { as_of: string; refresh_at: string | null };
  if (refresh_at === null && (groups.size > 0 || unit.received > 0 || similar.received > 0)) return null;
  const ttl = refresh_at === null ? Infinity : Date.parse(refresh_at) - Date.parse(as_of);
  if (ttl < 0) return null;
  const page: ProductPrices = {
    as_of,
    basis: { base_quantity: data.base_quantity as string, base_unit: data.base_unit as Basis["base_unit"] },
    regular: parseRegular(groups.get("REGULAR")),
    promotions: deals([...groups.keys()].filter((b) => b === "PROMOTION")),
    conditional: deals([...groups.keys()].filter((b) => isKeyOf(CONDITIONAL, b))),
    past: rowsOf(data.past, (p) => parsePrice(p, "REGULAR")),
    unit,
    similar,
  };
  return { page, ttl };
}

/** 상품은 화면을 열 때 이미 확인했다. 여기서 404면 지역이나 상품이 그사이 비활성이 된 것이라 화면을 다시 읽게 한다. */
export async function loadProductPrices(
  productId: string,
  regionCode: string,
  { signal, fetcher = fetch }: { signal?: AbortSignal; fetcher?: typeof fetch } = {},
): Promise<FeedResult<ProductPrices>> {
  const response = await fetcher(`/api/v1/products/${encodeURIComponent(productId)}/prices?${new URLSearchParams({ region: regionCode })}`, {
    cache: "no-store",
    credentials: "omit",
    headers: { accept: "application/json" },
    signal,
  });
  if (response.status === 404) return { kind: "region-gone" };
  const parsed = response.ok ? parseProductPrices(await response.json()) : null;
  return parsed ? { kind: "ok", ...parsed } : { kind: "error" };
}

// ───────────────────────────── 화면에 보일 것 ─────────────────────────────

export const TAB_IDS = ["regular", "deals", "others"] as const;
export type TabId = (typeof TAB_IDS)[number];
/** 가격 비교의 탭들과 가격 이력. 이력은 따로 조회한다(price-history.ts) */
export type ViewId = TabId | "history";

const some = (rows: Rows<unknown>) => rows.items.length > 0 || rows.incomplete;
const hasRegular = (p: ProductPrices) => some(p.regular) || some(p.past);
const hasDeals = (p: ProductPrices) => some(p.promotions) || some(p.conditional);
const hasOthers = (p: ProductPrices) => p.unit.total + p.similar.total > 0;

/** 처음 열 탭. 보여 줄 것이 있는 앞쪽 탭. 아무것도 없으면 null */
export function firstTab(p: ProductPrices): TabId | null {
  return hasRegular(p) ? "regular" : hasDeals(p) ? "deals" : hasOthers(p) ? "others" : null;
}

/** 탭에 붙이는 건수. 0이면 붙이지 않는다. */
export const tabCounts = (p: ProductPrices): Record<TabId, number> => ({
  regular: 0,
  deals: p.promotions.items.length + p.conditional.items.length,
  others: p.unit.total + p.similar.total,
});

/** 일반가가 없을 때 그 이유. 값을 못 읽은 것과 없는 것을 구분한다. 일반가가 있으면 null */
export function missingText(p: ProductPrices): { title: string; body: string } | null {
  if (p.regular.items.length > 0) return null;
  if (p.regular.incomplete) return { title: "일반가를 확인할 수 없어요", body: "잠시 후 다시 확인해 주세요." };
  if (p.promotions.items.length + p.conditional.items.length > 0) {
    return {
      title: p.conditional.items.length > 0 ? "지금은 행사·조건부 가격만 있어요" : "지금은 행사 가격만 있어요",
      body: "최근 7일 안에 확인한 일반가는 없어요.",
    };
  }
  if (p.past.items.length > 0) return { title: "최근에 확인한 가격이 없어요", body: "지난 가격은 지금과 다를 수 있으니 매장에서 확인해 주세요." };
  if (hasDeals(p) || p.past.incomplete) return { title: "가격을 확인할 수 없어요", body: "잠시 후 다시 확인해 주세요." };
  return { title: "아직 확인한 가격이 없어요", body: hasOthers(p) ? "다른 상품의 가격을 살펴보세요." : "이 지역 마트에서 가격이 확인되면 여기에 표시돼요." };
}

/** "100g당 1,800원" */
export const valueText = (value: string, basis: Basis) => unitPriceText({ value, ...basis });

/**
 * "최저"의 기준. 규격 없는 상품은 양이 달라 더 적은 금액이 있을 수 있으므로 "100g당 최저"라고 적는다(T22 리뷰 S2-1과 같은 문제).
 */
export function lowestText(product: { quantity: string | null }, basis: Basis): string {
  const per = product.quantity === null ? valueText("1.00", basis)?.split("당 ")[0] : undefined;
  return per ? `${per}당 최저` : "최저";
}

/** "브랜드·원산지가 달라요". 다른 점을 모르면 null */
export function differsText(differs: readonly Differ[]): string | null {
  if (differs.length === 0) return null;
  const last = differs.at(-1)!;
  return `${differs.map((d) => DIFFERS[d]).join("·")}${last === "brand" || last === "origin" ? "가" : "이"} 달라요`;
}
