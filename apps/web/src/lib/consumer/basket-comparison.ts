/**
 * 장바구니의 마트별 총액(contract 5.22). 브라우저에서 같은 출처 프록시로 읽고, 갱신 규칙은 price-feed.ts.
 * 여기서는 응답 검사와 문구를 맡는다. **소계·합계·차액은 서버 값을 그대로 쓰고**(PLAN 2절), 최저와 차액은 총액과 맞는지 대조만 한다.
 */
import type { Schema } from "@ddooby-mart/api-client";

import type { BasketItem } from "@/lib/consumer/basket";
import { validTerms } from "@/lib/consumer/deals";
import { SOURCE_LABELS, conditionText, openPeriodText } from "@/lib/consumer/offer-text";
import type { FeedResult } from "@/lib/consumer/price-feed";
import { calculationLimit, type RateLimit } from "@/lib/consumer/rate-limit";
import { isTimeOrNull } from "@/lib/consumer/product-prices";
import { hasSpec, isCount, isKeyOf, isObj, isText, isTextOrNull, isTime, isWon, type Obj } from "@/lib/consumer/response-check";
import { formatDateLabel } from "@/lib/date";
import { kstDateOf } from "@/lib/kst";
import { formatWon } from "@/lib/money";

/** 합계에 넣지 않은 가격. REGULAR는 수량 제한을 넘은 일반가, PROMOTION은 제한을 넘었거나 조건 설명이 붙은 행사가 */
export type LineOffer = Schema<"BasketOffer">;
export type Line = Schema<"BasketLine">;
export type Store = Schema<"BasketStore">;
export type Comparison = Schema<"BasketComparison">;
export type ItemStatus = Schema<"BasketItem">["status"];

export type Asked = Pick<BasketItem, "product_id" | "quantity">[];

/** 합계에 넣지 않은 가격의 종류. 순서는 응답과 같다 */
const EXCLUDED: Record<LineOffer["price_type"], string> = {
  REGULAR: "수량 제한 일반가", PROMOTION: "조건 있는 행사가", MEMBER: "회원가", CARD: "카드가", BULK: "묶음가", MULTIBUY: "N+M 행사", CLEARANCE: "마감 할인",
};

// ───────────────────────────── 응답 검사 ─────────────────────────────
// 하나라도 어긋나면 일부만 보여 주지 않고 전체를 실패로 돌린다. 한 줄이 빠진 합계는 틀린 합계다.

const STATUSES: Record<ItemStatus, true> = { OK: true, UNAVAILABLE: true, NO_QUANTITY: true };

function validItem(o: unknown, id: string): boolean {
  if (!isObj(o) || o.product_id !== id || !isKeyOf(STATUSES, o.status)) return false;
  const { product: p, status } = o;
  if (status === "UNAVAILABLE") return p === null;
  if (!isObj(p) || !isText(p.name) || !isTextOrNull(p.brand) || !isTextOrNull(p.origin) || !isText(p.category_code)) return false;
  return status === "OK" ? hasSpec(p) : p.quantity === null;
}

const validPrice = (o: unknown) =>
  isObj(o) && isText(o.price_id) && (o.price_type === "REGULAR" || o.price_type === "PROMOTION") &&
  isWon(o.sale_price) && isWon(o.subtotal) && isTime(o.observed_at) && isTimeOrNull(o.valid_until) && isKeyOf(SOURCE_LABELS, o.source_type);
const validPast = (o: unknown) => isObj(o) && isText(o.price_id) && isWon(o.sale_price) && isTime(o.observed_at);
const validLineOffer = (o: unknown) =>
  isObj(o) && isText(o.price_id) && isKeyOf(EXCLUDED, o.price_type) &&
  isWon(o.sale_price) && isTimeOrNull(o.valid_until) && validTerms(o);

function validLine(o: unknown, asked: Asked[number]): boolean {
  return (
    isObj(o) && o.product_id === asked.product_id && o.quantity === asked.quantity &&
    (o.price === null ? o.past === null || validPast(o.past) : validPrice(o.price) && o.past === null) &&
    Array.isArray(o.offers) && o.offers.every(validLineOffer)
  );
}

function validStore(o: unknown, asked: Asked): boolean {
  if (!isObj(o) || !isText(o.store_id) || !isText(o.store_name) || typeof o.lowest !== "boolean") return false;
  if (!Array.isArray(o.lines) || o.lines.length !== asked.length || !o.lines.every((line, n) => validLine(line, asked[n]!))) return false;
  const priced = (o.lines as Line[]).filter((line) => line.price !== null).length;
  if (o.priced_count !== priced || o.complete !== (priced === asked.length)) return false;
  return priced === 0 ? o.total === null && o.oldest_observed_at === null : isWon(o.total) && isTime(o.oldest_observed_at);
}

/**
 * "최저"와 차액은 모두 확인된 마트가 2곳 이상일 때만 있고, 가장 낮은 총액과 맞아야 한다.
 * 부분 합계에 붙어 오면 순위로 보이므로 거부한다.
 */
function validRanks(stores: Store[]): boolean {
  const totals = stores.filter((s) => s.complete).map((s) => BigInt(s.total!));
  if (totals.length < 2) return stores.every((s) => s.difference === null && !s.lowest);
  const least = totals.reduce((a, b) => (b < a ? b : a));
  return stores.every((s) => {
    if (!s.complete) return s.difference === null && !s.lowest;
    const difference = BigInt(s.total!) - least;
    return s.difference === String(difference) && s.lowest === (difference === 0n);
  });
}

/** 화면은 받은 순서대로 보여 준다. 이름과 id 순은 서버의 글자 정렬을 따라야 알 수 있어 보지 않는다. */
const validOrder = (stores: Store[]) =>
  stores.every((b, n) => {
    const a = stores[n - 1];
    if (!a) return true;
    if (a.complete !== b.complete) return a.complete;
    return a.complete ? BigInt(a.total!) <= BigInt(b.total!) : a.priced_count >= b.priced_count;
  });

export function parseComparison(data: unknown, asked: Asked): { page: Comparison; ttl: number } | null {
  if (!isObj(data) || !isTime(data.as_of) || !isTimeOrNull(data.refresh_at) || !isCount(data.stores_without_prices, 0)) return null;
  const { items, stores } = data as Obj;
  if (data.item_count !== asked.length || !Array.isArray(items) || items.length !== asked.length || !Array.isArray(stores)) return null;
  if (!items.every((o, n) => validItem(o, asked[n]!.product_id)) || !stores.every((s) => validStore(s, asked))) return null;
  const page = data as Comparison;
  if (!validRanks(page.stores) || !validOrder(page.stores)) return null;
  // 현재 가격이 있는데 언제까지 보여도 되는지 모르면 믿지 않는다
  if (page.refresh_at === null) {
    return page.stores.some((s) => s.lines.some((l) => l.price !== null || l.offers.length > 0)) ? null : { page, ttl: Infinity };
  }
  const ttl = Date.parse(page.refresh_at) - Date.parse(page.as_of);
  return ttl < 0 ? null : { page, ttl };
}

export async function loadComparison(
  regionCode: string,
  asked: Asked,
  { signal, fetcher = fetch, limit = calculationLimit }: { signal?: AbortSignal; fetcher?: typeof fetch; limit?: RateLimit } = {},
): Promise<FeedResult<Comparison>> {
  const items = asked.map(({ product_id, quantity }) => ({ product_id, quantity }));
  const wait = limit.current();
  if (wait) return { kind: "busy", wait };
  const response = await fetcher("/api/v1/basket-comparison", {
    method: "POST",
    cache: "no-store",
    credentials: "omit",
    headers: { accept: "application/json", "content-type": "application/json" },
    body: JSON.stringify({ region: regionCode, items } satisfies Schema<"BasketRequest">),
    signal,
  });
  if (response.status === 404) return { kind: "region-gone" };
  if (response.status === 422) return { kind: "rejected" };
  if (response.status === 429) return { kind: "busy", wait: limit.block(response) };
  const parsed = response.ok ? parseComparison(await response.json(), items) : null;
  return parsed ? { kind: "ok", ...parsed } : { kind: "error" };
}

/** 수량을 이어서 누르는 동안 기다린다. 그사이 또 바뀌면 `signal`이 끊겨 조회하지 않는다. */
export const SETTLE_MS = 400;
export const settle = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => {
      clearTimeout(timer);
      reject(new DOMException("aborted", "AbortError"));
    });
  });

// ───────────────────────────── 문구 ─────────────────────────────

const won = (value: string) => `${formatWon(value) ?? value}원`;

/** 제목과 덧붙일 말. 1곳이면 순위를 말하지 않는다. */
export function headline({ item_count: n, items, stores }: Pick<Comparison, "item_count" | "items" | "stores">): { title: string; note: string | null } {
  const complete = stores.filter((s) => s.complete).length;
  if (complete > 1) return { title: `${n}종${n > 1 ? " 모두" : ""} 비교 · ${complete}곳`, note: complete === 2 ? "확인된 두 곳만 비교했어요." : null };
  if (complete === 1) return { title: "전체 가격 확인 · 1곳", note: "한 곳만 확인돼 가격 순위를 매길 수 없어요." };
  const title = "전체 가격을 확인한 마트가 없어요";
  if (items.some((i) => i.status !== "OK")) return { title, note: "합계를 낼 수 없는 상품이 있어요. 담은 상품에서 빼야 전체 비교를 할 수 있어요." };
  return { title, note: stores.length === 0 ? "이 지역 마트에서 가격이 확인되면 합계를 보여 드려요." : null };
}

/** "8종 중 6종 합계 26,990원 · 2종 가격 없음". 부분 합계는 이 말과 떼어 놓지 않는다. */
export function partialText({ total, priced_count: k, lines }: Pick<Store, "total" | "priced_count" | "lines">): string {
  const n = lines.length;
  return total === null ? `${n}종${n > 1 ? " 모두" : ""} 지금 가격 없음` : `${n}종 중 ${k}종 합계 ${won(total)} · ${n - k}종 가격 없음`;
}

/** 합계에 넣지 않은 가격의 종류. 예: "회원가·카드가 제외". 없으면 null */
export function excludedText({ lines }: Pick<Store, "lines">): string | null {
  const types = new Set(lines.flatMap((l) => l.offers.map((o) => o.price_type)));
  const names = (Object.keys(EXCLUDED) as LineOffer["price_type"][]).filter((t) => types.has(t)).map((t) => EXCLUDED[t]);
  return names.length > 0 ? `${names.join("·")} 제외` : null;
}

const NAMES: Partial<typeof EXCLUDED> = { REGULAR: "일반가", PROMOTION: "행사", MEMBER: "회원가", CARD: "카드가", CLEARANCE: "마감 할인" };

/** 합계에 넣지 않은 가격 한 건. title은 유형과 금액, reason은 넣지 않은 까닭과 남은 조건(하나도 빠뜨리지 않는다) */
export function offerText(offer: LineOffer, quantity: number): { title: string; reason: string } {
  const { price_type: type, buy_count, free_count } = offer;
  const { description = null, card_issuer = null, bundle_quantity = null, purchase_limit = null } = offer.conditions;
  const conditions = { description, card_issuer, bundle_quantity, purchase_limit };
  // 일반가에 붙는 조건은 행사가와 같다(설명·수량 제한)
  const { label, details } = conditionText({ price_type: type === "REGULAR" ? "PROMOTION" : type, buy_count, free_count, conditions });
  const over = purchase_limit !== null && purchase_limit < quantity;
  const limit = `1회 최대 ${purchase_limit}개`;
  const until = openPeriodText(null, offer.valid_until);
  return {
    title: `${type === "CARD" && card_issuer ? `${card_issuer} ` : ""}${NAMES[type] ?? label} ${won(offer.sale_price)}`,
    reason: [
      over ? `${limit}라 합계에 넣지 않음` : "합계에 넣지 않음",
      ...details.filter((d) => !(over && d === limit)),
      ...(until ? [until] : []),
    ].join(" · "),
  };
}

/** 두 시각 사이의 날짜 수(KST) */
function daysBetween(from: string, to: string): number | null {
  const [a, b] = [kstDateOf(from), kstDateOf(to)];
  return a && b ? Math.max(0, Math.round((Date.parse(b) - Date.parse(a)) / 86_400_000)) : null;
}

/** "10일 전 가격 3,690원 · 재확인 필요" */
export function pastText(past: { sale_price: string; observed_at: string }, asOf: string): string {
  const days = daysBetween(past.observed_at, asOf);
  return `${days === null ? "지난" : `${days}일 전`} 가격 ${won(past.sale_price)} · 재확인 필요`;
}

/** "12.24". 기준일과 해가 다르면 "2025.12.24" */
export function shortDay(iso: string, asOf: string): string | null {
  const [day, today] = [kstDateOf(iso), kstDateOf(asOf)];
  const label = day && formatDateLabel(day);
  return label && today && label.slice(0, 4) === today.slice(0, 4) ? label.slice(5) : label;
}

export const PROBLEMS: Record<Exclude<ItemStatus, "OK">, string> = {
  NO_QUANTITY: "규격이 정해지지 않아 마트마다 양이 달라요. 합계를 낼 수 없어요.",
  UNAVAILABLE: "지금은 가격을 보여 주지 않는 상품이에요. 합계를 낼 수 없어요.",
};
