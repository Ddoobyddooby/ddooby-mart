/**
 * 공개 상품 검색(contract 5.16). 조건은 URL이 유일한 기준이고, 가격은 브라우저에서 같은 출처 프록시로 읽는다.
 * 갱신 규칙은 price-feed.ts. 여기서는 조건 ↔ 주소, 응답 검사, 여러 쪽 합치기를 맡는다.
 */
import type { Schema } from "@ddooby-mart/api-client";

import { SOURCE_LABELS, specText } from "@/lib/consumer/offer-text";
import { stopwatch, type FeedResult } from "@/lib/consumer/price-feed";
import { withRegion } from "@/lib/consumer/region";
import { hasSpec, isCount, isKeyOf, isObj, isText, isTextOrNull, isTime, isUnitPrice, isWon, type Obj } from "@/lib/consumer/response-check";
import { upcAFromInput } from "@/lib/scan/barcode";

// ───────────────────────────── 조건 ─────────────────────────────

/** 빈 문자열은 조건 없음 */
export type SearchConditions = { q: string; category: string; group: string };

export const NO_CONDITIONS: SearchConditions = { q: "", category: "", group: "" };
export const QUERY_MAX = 100;
export const SEARCH_INPUT_ID = "product-search";

/** 상품군은 카테고리 안에서만 고를 수 있다. 카테고리 없이 적힌 group은 화면에 보이지 않는 조건이 되므로 버린다. */
export function readConditions(params: { get(name: string): string | null }): SearchConditions {
  const category = params.get("category") ?? "";
  return { q: (params.get("q") ?? "").trim(), category, group: category ? (params.get("group") ?? "") : "" };
}

export function searchHref({ q, category, group }: SearchConditions, regionCode: string): string {
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (category) params.set("category", category);
  if (category && group) params.set("group", group);
  return withRegion(params.size > 0 ? `/search?${params}` : "/search", regionCode);
}

export const hasConditions = (c: SearchConditions) => c.q !== "" || c.category !== "";

/** 서버와 같이 글자(코드 포인트) 수로 센다. */
export const isTooLong = (q: string) => [...q.trim()].length > QUERY_MAX;

// ───────────────────────────── 응답 검사 ─────────────────────────────

type ApiItem = Schema<"ProductSearchItem">;
type Spec = Pick<ApiItem, "quantity" | "quantity_unit" | "pack_count">;
/** 규격 세 필드는 상품이 아니라 그 가격 기록의 값이고 항상 있다. */
export type RegularPrice = Omit<Schema<"RegularSummary">, "unit_price"> & { unit_price: Schema<"RegularUnitPrice"> | null };
/** 가격을 뺀 상품 정보. 다시 읽는 동안에도 보여 줄 수 있다. */
export type SearchProduct = Omit<ApiItem, "regular" | "on_deal" | "group_id" | "group_name">;
export type SearchItem = SearchProduct & {
  /** null: 최근 일반가 없음. invalid: 가격이 왔지만 믿을 수 없는 값(없다고 말하면 안 된다) */
  regular: RegularPrice | null | "invalid";
  on_deal: boolean;
};
export type SearchPage = Pick<Schema<"ProductSearchPage">, "as_of" | "query_kind" | "barcode_issue"> & {
  items: SearchItem[];
  next_cursor: string | null;
  /** 상품을 알아볼 수 없어 뺀 행이 있다 */
  incomplete: boolean;
};

const NO_SPEC: Spec = { quantity: null, quantity_unit: null, pack_count: 1 };

/** 규격 없는 상품은 가격마다 양이 다르다. 그 양을 읽을 수 없으면 금액만 보여 줄 수 없다. */
function parseRegular(v: unknown, product: Spec): SearchItem["regular"] {
  if (v === null) return null;
  if (!isObj(v) || !isWon(v.sale_price) || !isCount(v.store_count, 1) || !isTime(v.observed_at) || !isKeyOf(SOURCE_LABELS, v.source_type)) {
    return "invalid";
  }
  if (product.quantity === null && !hasSpec(v)) return "invalid";
  // 단위가격만 이상하면 그 줄만 뺀다
  return { ...(v as RegularPrice), unit_price: isUnitPrice(v.unit_price) ? (v.unit_price as RegularPrice["unit_price"]) : null };
}

export function parseItem(o: unknown): SearchItem | null {
  if (!isObj(o) || !isText(o.id) || !isText(o.name) || !isText(o.category_code) || typeof o.on_deal !== "boolean") return null;
  const { quantity, quantity_unit, pack_count } = o as ApiItem;
  const spec = hasSpec(o) ? { quantity, quantity_unit, pack_count } : NO_SPEC;
  return {
    id: o.id,
    name: o.name,
    brand: isTextOrNull(o.brand) ? (o.brand as string | null) : null,
    origin: isTextOrNull(o.origin) ? (o.origin as string | null) : null,
    category_code: o.category_code,
    ...spec,
    regular: parseRegular(o.regular, spec),
    on_deal: o.on_deal,
  };
}

/** 서버 판정 시각부터 가격을 보여 줄 수 있는 시간(ms). 가격이 있는데 언제까지인지 모르면 믿지 않는다(null). */
export function priceTtl(asOf: string, refreshAt: string | null, items: readonly Pick<SearchItem, "regular" | "on_deal">[]): number | null {
  if (refreshAt === null) return items.some((i) => i.regular !== null || i.on_deal) ? null : Infinity;
  const ttl = Date.parse(refreshAt) - Date.parse(asOf);
  return ttl < 0 ? null : ttl;
}

/**
 * 행 하나가 이상하면 그 행만 낮춰 보여 준다. 언제까지 보여 줄지 알 수 없는 응답은 전체를 실패로 본다.
 * `ttl`은 서버 판정 시각부터 가격을 보여 줄 수 있는 시간(ms).
 */
export function parseSearchPage(data: unknown): { page: SearchPage; ttl: number } | null {
  if (!isObj(data) || !isTime(data.as_of) || !Array.isArray(data.items)) return null;
  const { as_of, refresh_at, query_kind: kind, barcode_issue: issue, next_cursor: next = null } = data as Obj & { as_of: string };
  if (!(refresh_at === null || isTime(refresh_at)) || !(next === null || isText(next))) return null;
  if ((kind !== "text" && kind !== "barcode") || (issue !== null && issue !== "invalid" && issue !== "restricted")) return null;

  const items = data.items.map(parseItem).filter((item) => item !== null);
  if (items.length === 0 && data.items.length > 0) return null;
  const ttl = priceTtl(as_of, refresh_at, items);
  if (ttl === null) return null;
  const incomplete = items.length < data.items.length;
  return { page: { as_of, query_kind: kind, barcode_issue: issue, items, next_cursor: next, incomplete }, ttl };
}

// ───────────────────────────── 읽기 ─────────────────────────────

export const PAGE_SIZE = 20;
const LIMIT_MAX = 100;

type Options = { signal?: AbortSignal; fetcher?: typeof fetch };

const getPublic = (path: string, { signal, fetcher = fetch }: Options) =>
  fetcher(`/api/v1${path}`, { cache: "no-store", credentials: "omit", headers: { accept: "application/json" }, signal });

/** 쪽 사이에 순서가 바뀌면 같은 상품이 다시 올 수 있다. 자리는 그대로 두고 나중에 받은 값으로 바꾼다. */
function merge(before: readonly SearchItem[], after: readonly SearchItem[]): SearchItem[] {
  const byId = new Map(before.map((item) => [item.id, item]));
  for (const item of after) byId.set(item.id, item);
  return [...byId.values()];
}

/**
 * `count`개가 찰 때까지 이어 읽는다. `after`가 있으면 그 뒤를 읽어 합친 목록 전체를 돌려준다.
 * 다시 읽을 때 보던 만큼 한 번에 채워, 더 보기로 연 상품이 접히지 않게 한다.
 */
export async function loadSearch(
  conditions: SearchConditions,
  regionCode: string,
  { after = null, count = PAGE_SIZE, ...options }: Options & { after?: SearchPage | null; count?: number } = {},
): Promise<FeedResult<SearchPage>> {
  const elapsed = stopwatch();
  // 서버는 8자리를 EAN-8로만 읽는다(contract 5.16). UPC-E는 스캔과 같이 펼쳐 보내고, 화면과 주소의 검색어는 그대로 둔다
  const sent = { ...conditions, q: upcAFromInput(conditions.q) ?? conditions.q };
  let page = after;
  let ttl = Infinity;
  for (let got = 0; ; ) {
    const query = new URLSearchParams({ region: regionCode, limit: String(Math.min(LIMIT_MAX, count - got)) });
    for (const key of ["q", "category", "group"] as const) if (sent[key]) query.set(key, sent[key]);
    if (page?.next_cursor) query.set("cursor", page.next_cursor);

    const startedAt = elapsed();
    const response = await getPublic(`/products?${query}`, options);
    if (response.status === 404) return { kind: "region-gone" };
    if (response.status === 422) return { kind: "rejected" };
    if (response.status === 400 && after) return { kind: "restart" };
    const parsed = response.ok ? parseSearchPage(await response.json()) : null;
    if (!parsed) return { kind: "error" };

    ttl = Math.min(ttl, startedAt + parsed.ttl);
    const next = parsed.page;
    page = page ? { ...next, items: merge(page.items, next.items), incomplete: page.incomplete || next.incomplete } : next;
    got += next.items.length;
    if (!next.next_cursor || got >= count || next.items.length === 0) return { kind: "ok", page, ttl };
  }
}

export type ProductGroup = { id: string; name: string };

/** 카테고리의 상품군. 읽지 못하면 null(빈 목록과 구분한다). */
export async function fetchGroups(category: string, options: Options = {}): Promise<ProductGroup[] | null> {
  try {
    const response = await getPublic(`/product-groups?${new URLSearchParams({ category })}`, options);
    const items = response.ok ? ((await response.json()) as { items?: unknown } | null)?.items : null;
    if (!Array.isArray(items)) return null;
    return items.filter((i): i is ProductGroup => isObj(i) && isText(i.id) && isText(i.name)).map(({ id, name }) => ({ id, name }));
  } catch {
    return null;
  }
}

// ───────────────────────────── 문구 ─────────────────────────────

export type PriceText = {
  /** 금액 앞에 적는 양. 상품에 규격이 있으면 이름 아래에 이미 있어 비운다 */
  amount: string;
  suffix: "" | "부터";
  stores: string;
};

/**
 * 일반가를 읽는 법(contract 5.16, 리뷰 S2-1). 서버는 단위가격이 가장 낮은 기록을 준다.
 * - 규격이 정해진 상품: 마트마다 같은 양이라 판매가도 가장 낮다. 여러 곳이면 "부터"
 * - 규격 없는 상품: 양이 달라 더 적은 금액이 있을 수 있다. "500g 9,502원"처럼 양을 적고 "부터"를 쓰지 않는다
 */
export function priceText(product: Pick<Spec, "quantity">, regular: Pick<RegularPrice, "store_count" | "quantity" | "quantity_unit" | "pack_count">): PriceText {
  const count = regular.store_count;
  if (product.quantity === null) {
    return { amount: specText(regular), suffix: "", stores: count > 1 ? `마트 ${count}곳 중 단위가격이 가장 낮아요` : "마트 1곳" };
  }
  return { amount: "", suffix: count > 1 ? "부터" : "", stores: `마트 ${count}곳` };
}

/** 결과가 없을 때의 안내. `clear`면 조건을 지우는 길을, 아니면 다시 검색하는 길을 먼저 권한다. */
export function emptyText(page: Pick<SearchPage, "query_kind" | "barcode_issue">, c: SearchConditions): { title: string; body: string } {
  if (page.barcode_issue === "restricted") {
    return { title: "매장 안에서만 쓰는 바코드예요", body: "저울 라벨이나 쿠폰 번호로는 상품을 찾을 수 없어요. 상품 이름으로 검색해 주세요." };
  }
  if (page.barcode_issue === "invalid") {
    return { title: "바코드 번호가 맞지 않아요", body: "숫자를 다시 확인하거나 상품 이름으로 검색해 주세요." };
  }
  if (page.query_kind === "barcode") {
    return c.category
      ? { title: "고른 카테고리에 이 바코드의 상품이 없어요", body: "카테고리를 지우거나 상품 이름으로 검색해 주세요." }
      : { title: "아직 등록되지 않은 바코드예요", body: "상품 이름으로 검색해 주세요." };
  }
  if (c.q) {
    return {
      title: "검색 결과가 없어요",
      body: c.category ? "카테고리를 지우거나 다른 검색어로 찾아 보세요." : "낱말을 줄이거나 다른 이름으로 찾아 보세요.",
    };
  }
  return c.category
    ? { title: "이 조건에 맞는 상품이 없어요", body: "다른 카테고리를 고르거나 상품 이름으로 검색해 주세요." }
    : { title: "등록된 상품이 없어요", body: "상품이 등록되면 여기에 표시돼요." };
}
