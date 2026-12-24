/**
 * 오늘 특가 읽기와 갱신. 브라우저에서 같은 출처 프록시로 부른다(캐시·토큰 없음).
 * 언제까지 보여 줄지는 서버가 정한다(`display_until`, contract 5.14). 여기서는 그 시각을 지키기만 한다.
 */
import type { Schema } from "@ddooby-mart/api-client";

import { SOURCE_LABELS } from "@/lib/consumer/offer-text";
import { createPriceFeed, type FeedOptions, type FeedState } from "@/lib/consumer/price-feed";
import { hasSpec, isCount, isKeyOf, isObj, isText, isTextOrNull, isTime, isUnitPrice, isWon, type Obj } from "@/lib/consumer/response-check";

export type Offer = Schema<"Offer">;
export type OfferPage = Schema<"OfferPage">;

export const HOME_DEAL_LIMIT = 3;

// ───────────────────────────── 응답 검사 ─────────────────────────────
// 하나라도 어긋나면 일부만 보여 주지 않고 섹션 실패로 돌린다(리뷰 S2-4). 화면 코드는 검사를 통과한 값만 받는다.

const TYPES: Record<Offer["price_type"], true> = { PROMOTION: true, MEMBER: true, CARD: true, BULK: true, MULTIBUY: true, CLEARANCE: true };

/** 유형별 필수 조건(contract 5.3). 다른 유형에 붙은 조건도 화면에서 빠지게 되므로 거부한다. */
export function validTerms(o: Obj): boolean {
  const c = o.conditions;
  if (!isObj(c)) return false;
  const type = o.price_type;
  return (
    isTextOrNull(c.description) &&
    ((type !== "MEMBER" && type !== "CARD") || c.description !== null) &&
    (type === "CARD" ? isTextOrNull(c.card_issuer) : c.card_issuer === null) &&
    (type === "BULK" ? isCount(c.bundle_quantity, 2) : c.bundle_quantity === null) &&
    (type === "MULTIBUY" ? isCount(o.buy_count, 1) && isCount(o.free_count, 1) : o.buy_count === null && o.free_count === null) &&
    (c.purchase_limit === null || isCount(c.purchase_limit, 1))
  );
}

/** 가격 기록에 딸린 상품. 규격은 그 기록의 값이라 항상 있다. */
export const isPricedProduct = (p: unknown): p is Offer["product"] =>
  isObj(p) && isText(p.id) && isText(p.name) && isTextOrNull(p.brand) && isTextOrNull(p.origin) && isText(p.category_code) && hasSpec(p);

export function validOffer(o: unknown, asOf: number): o is Offer {
  if (!isObj(o)) return false;
  const { unit_price: unit, store } = o;
  return (
    isText(o.price_id) && isKeyOf(TYPES, o.price_type) && isWon(o.sale_price) && validTerms(o) &&
    (unit === null || isUnitPrice(unit)) &&
    isTime(o.valid_from) && isTime(o.valid_until) && isTime(o.display_until) && isTime(o.observed_at) &&
    Date.parse(o.valid_from) < Date.parse(o.valid_until) &&
    // 이미 지난 가격을 유효하다고 준 응답은 믿지 않는다(같은 밀리초는 허용)
    Date.parse(o.display_until) >= asOf && Date.parse(o.display_until) <= Date.parse(o.valid_until) &&
    isKeyOf(SOURCE_LABELS, o.source_type) &&
    isObj(store) && isText(store.name) &&
    isPricedProduct(o.product)
  );
}

export function parseOfferPage(data: unknown): OfferPage | null {
  if (!isObj(data) || !isTime(data.as_of) || !Array.isArray(data.items)) return null;
  const asOf = Date.parse(data.as_of);
  return data.items.every((o) => validOffer(o, asOf)) ? (data as OfferPage) : null;
}

export type DealsResult = { kind: "ok"; page: OfferPage } | { kind: "error" } | { kind: "region-gone" };

/** 연결 실패·중단은 예외로 던진다(부르는 쪽인 feed가 실패로 바꾼다). */
export async function fetchHomeDeals(regionCode: string, options: { signal?: AbortSignal; fetcher?: typeof fetch } = {}): Promise<DealsResult> {
  const query = new URLSearchParams({ region: regionCode, limit: String(HOME_DEAL_LIMIT) });
  const response = await (options.fetcher ?? fetch)(`/api/v1/promotions?${query}`, {
    cache: "no-store",
    credentials: "omit",
    headers: { accept: "application/json" },
    signal: options.signal,
  });
  if (response.status === 404) return { kind: "region-gone" };
  const page = response.ok ? parseOfferPage(await response.json()) : null;
  return page ? { kind: "ok", page } : { kind: "error" };
}

// ───────────────────────────── 갱신 ─────────────────────────────

export type DealsState = FeedState<OfferPage>;

/** 특가 상태. 갱신 규칙은 price-feed.ts, 여기서는 행마다의 표시 기한만 넘긴다. */
export function createDealsFeed({
  load,
  ...on
}: { load: (signal: AbortSignal) => Promise<DealsResult> } & Pick<FeedOptions<OfferPage>, "onState" | "onRegionGone">) {
  return createPriceFeed<OfferPage>({
    ...on,
    load: async (signal) => {
      const result = await load(signal);
      if (result.kind !== "ok") return result;
      const { items, as_of } = result.page;
      // 목록은 행사 종료순이라 첫 행이 가장 먼저 만료된다는 보장이 없다. 모든 행을 본다
      return { ...result, ttl: Math.min(...items.map((o) => Date.parse(o.display_until) - Date.parse(as_of))) };
    },
  });
}
