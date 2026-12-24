/**
 * 여러 쪽으로 오는 가격 목록 읽기(contract 5.14·5.19): 할인, 행사 하나, 한 마트의 할인과 일반가.
 * 브라우저에서 같은 출처 프록시로 읽는다. 갱신 규칙은 price-feed.ts, 뒤로 온 자리는 list-place.ts.
 */
import type { Schema } from "@ddooby-mart/api-client";

import { isPricedProduct, validOffer, type Offer } from "@/lib/consumer/deals";
import type { ListPlaceStore } from "@/lib/consumer/list-place";
import { SOURCE_LABELS } from "@/lib/consumer/offer-text";
import { createPriceFeed, stopwatch, type FeedOptions, type FeedResult, type FeedState } from "@/lib/consumer/price-feed";
import { isKeyOf, isObj, isText, isTime, isUnitPrice, isWon } from "@/lib/consumer/response-check";

export type StoreRegularPrice = Schema<"StoreRegularPrice">;
export type EventHead = Schema<"PublicPromotion">;

type Row = { price_id: string; display_until: string; product: Offer["product"] };
/** head: 목록 전체에 딸린 정보(행사 제목·기간). 없으면 null */
export type PricePage<T, H = null> = { as_of: string; head: H; items: T[]; next_cursor: string | null };
/** 가격을 다시 확인하는 동안 자리를 지키는 행. 가격·기간·행사 이름은 담지 않는다 */
export type PendingRow = Pick<Row, "price_id" | "product">;
export type PriceListState<T, H = null> = FeedState<PricePage<T, H>, PendingRow[]>;

type Parsed<T, H> = { page: PricePage<T, H>; ttl: number };
export type PriceList<T, H = null> = {
  /** "/promotions" 등 /api/v1 아래 경로 */
  path: string;
  params: Record<string, string>;
  parse: (data: unknown) => Parsed<T, H> | null;
  /** 404의 뜻. 지역·마트가 없어짐(화면을 다시 읽는다) 또는 이 목록 자체가 없음 */
  on404: "region-gone" | "rejected";
  /** 처음 보일 개수. 생략하면 PAGE_SIZE. 더 보기는 항상 PAGE_SIZE씩 */
  first?: number;
  /** 같은 거래면 같은 값. 목록에는 거래마다 1건이라, 다른 price_id로 또 오면 그사이 가격이 바뀐 것이다 */
  dealKey?: (item: T) => string;
};

// ───────────────────────────── 응답 검사 ─────────────────────────────
// 하나라도 어긋나면 일부만 보여 주지 않고 목록 실패로 돌린다(T21 리뷰 S2-4와 같은 기준).

function parseList<T extends Row, H>(data: unknown, valid: (o: unknown, asOf: number) => o is T, head: H, headUntil?: string): Parsed<T, H> | null {
  if (!isObj(data) || !isTime(data.as_of) || !Array.isArray(data.items)) return null;
  const { as_of, items, next_cursor: next = null } = data;
  const asOf = Date.parse(as_of);
  if (!(next === null || isText(next)) || !items.every((o) => valid(o, asOf))) return null;
  // 어느 행이 가장 먼저 만료되는지 순서로는 알 수 없어 모두 본다
  const until = (items as T[]).map((o) => o.display_until).concat(headUntil ?? []);
  return { page: { as_of, head, items: items as T[], next_cursor: next }, ttl: Math.min(...until.map((t) => Date.parse(t) - asOf)) };
}

/** 행사 이름은 없거나(행사가가 아님) 상세로 갈 수 있게 온전해야 한다. */
const validListed = (o: unknown, asOf: number): o is Offer => {
  if (!validOffer(o, asOf)) return false;
  const { promotion } = o;
  return promotion === null || (isObj(promotion) && isText(promotion.id) && isText(promotion.title));
};

export const parseOffers = (data: unknown) => parseList(data, validListed, null);

export function parseEvent(data: unknown): Parsed<Offer, EventHead> | null {
  const head = isObj(data) ? data.promotion : null;
  if (!isObj(data) || !isTime(data.as_of) || !isObj(head) || !isObj(head.store)) return null;
  if (!isText(head.id) || !isText(head.title) || !isText(head.store.id) || !isText(head.store.name)) return null;
  if (!isTime(head.valid_from) || !isTime(head.valid_until) || Date.parse(head.valid_from) >= Date.parse(head.valid_until)) return null;
  // 끝난 행사를 진행 중이라고 준 응답은 믿지 않는다(같은 밀리초는 허용)
  if (Date.parse(head.valid_until) < Date.parse(data.as_of)) return null;
  return parseList(data, validListed, head as EventHead, head.valid_until);
}

function validRegular(o: unknown, asOf: number): o is StoreRegularPrice {
  return (
    isObj(o) && isText(o.price_id) && isWon(o.sale_price) && isUnitPrice(o.unit_price) && isTime(o.observed_at) &&
    isTime(o.display_until) && Date.parse(o.display_until) >= asOf && isKeyOf(SOURCE_LABELS, o.source_type) && isPricedProduct(o.product)
  );
}
export const parseStorePrices = (data: unknown) => parseList(data, validRegular, null);

// ───────────────────────────── 목록 네 가지 ─────────────────────────────

const TERMS_MATTER: ReadonlySet<string> = new Set<Offer["price_type"]>(["MEMBER", "CARD", "BULK", "MULTIBUY"]);

/** 5.14의 "되풀이된 관측" 기준. 카드사처럼 조건이 다르면 다른 거래다. */
export function dealKey({ store, product, price_type, conditions: c, buy_count, free_count }: Offer): string {
  const terms = [c.description, c.card_issuer, c.bundle_quantity, c.purchase_limit, buy_count, free_count];
  const spec = [product.quantity, product.quantity_unit, product.pack_count];
  return JSON.stringify([store.id, product.id, price_type, ...spec, ...(TERMS_MATTER.has(price_type) ? terms : [])]);
}

/** store가 빈 문자열이면 지역 전체 */
export const offerList = (region: string, store = ""): PriceList<Offer> => ({
  path: "/promotions",
  params: { region, ...(store ? { store } : null) },
  parse: parseOffers,
  dealKey,
  on404: "region-gone",
});
export const eventList = (id: string, region: string): PriceList<Offer, EventHead> => ({
  path: `/promotions/${encodeURIComponent(id)}`,
  params: { region },
  parse: parseEvent,
  dealKey,
  on404: "rejected",
});
export const storePriceList = (id: string): PriceList<StoreRegularPrice> => ({
  path: `/stores/${encodeURIComponent(id)}/prices`,
  params: {},
  parse: parseStorePrices,
  on404: "region-gone",
});

// ───────────────────────────── 읽기 ─────────────────────────────

export const PAGE_SIZE = 20;
const LIMIT_MAX = 100;

/** 쪽 사이에 가격이 바뀌면 같은 가격이 다시 올 수 있다. 자리는 그대로 두고 나중에 받은 값으로 바꾼다. */
function merge<T extends Row>(before: readonly T[], after: readonly T[]): T[] {
  const byId = new Map(before.map((item) => [item.price_id, item]));
  for (const item of after) byId.set(item.price_id, item);
  return [...byId.values()];
}

/** `count`개가 찰 때까지 이어 읽는다. `after`가 있으면 그 뒤를 읽어 합친 목록 전체를 돌려준다. */
export async function loadPriceList<T extends Row, H>(
  list: PriceList<T, H>,
  { after = null, count = PAGE_SIZE, signal, fetcher = fetch }: { after?: PricePage<T, H> | null; count?: number; signal?: AbortSignal; fetcher?: typeof fetch } = {},
): Promise<FeedResult<PricePage<T, H>>> {
  const { path, params, parse, on404, dealKey: keyOf } = list;
  const elapsed = stopwatch();
  let page = after;
  let ttl = Infinity;
  for (let got = 0; ; ) {
    const query = new URLSearchParams({ ...params, limit: String(Math.min(LIMIT_MAX, count - got)) });
    if (page?.next_cursor) query.set("cursor", page.next_cursor);
    const startedAt = elapsed();
    const response = await fetcher(`/api/v1${path}?${query}`, {
      cache: "no-store",
      credentials: "omit",
      headers: { accept: "application/json" },
      signal,
    });
    // 이어 읽다가 목록이 없어졌거나 커서가 맞지 않으면, 앞에 보인 가격도 믿을 수 없어 처음부터 다시 읽는다
    if (after && (response.status === 404 || response.status === 400)) return { kind: "restart" };
    if (response.status === 404) return { kind: on404 };
    if (response.status === 422) return { kind: "rejected" };
    const parsed = response.ok ? parse(await response.json()) : null;
    if (!parsed) return { kind: "error" };

    ttl = Math.min(ttl, startedAt + parsed.ttl);
    const next = parsed.page;
    if (after && keyOf) {
      const shown = new Map(after.items.map((item) => [keyOf(item), item.price_id]));
      const changed = next.items.some((item) => (shown.get(keyOf(item)) ?? item.price_id) !== item.price_id);
      // 옛 가격과 새 가격을 함께 보이지 않게 처음부터 다시 읽는다. 누른 만큼 더 보이도록 다음 쪽까지 읽는다
      if (changed) return loadPriceList(list, { signal, fetcher, count: after.items.length + count });
    }
    page = page ? { ...next, items: merge(page.items, next.items) } : next;
    got += next.items.length;
    if (!next.next_cursor || got >= count || next.items.length === 0) return { kind: "ok", page, ttl };
  }
}

/** 다시 읽을 때는 보던 만큼, 뒤로 왔을 때는 방문 기록에 저장한 만큼 한 번에 채운다. */
export function createPriceListFeed<T extends Row, H>(
  list: PriceList<T, H>,
  place: ListPlaceStore,
  key: string,
  on: Pick<FeedOptions<PricePage<T, H>, PendingRow[]>, "onState" | "onRegionGone">,
) {
  return createPriceFeed<PricePage<T, H>, PendingRow[]>({
    ...on,
    outlineOf: (page) => page.items.map(({ price_id, product }) => ({ price_id, product })),
    load: (signal, outline) => loadPriceList(list, { signal, count: Math.max(list.first ?? PAGE_SIZE, outline?.length ?? place.read(key)?.count ?? 0) }),
    loadMore: (signal, after) => loadPriceList(list, { signal, after }),
  });
}
