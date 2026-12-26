/**
 * 오프라인 화면이 보여 줄 가격 사본(T29): 만들기, 다시 검사하기, 언제까지 보일지. 저장소는 store.ts.
 * 온라인 화면은 이 사본을 읽지 않는다. 순위·평균은 담지 않는다(행이 빠지면 틀린 값이 되고, 비교는 온라인에서만 한다).
 *
 * 기한은 서버가 준 시각만 쓴다. 저장할 때 "요청한 때 + (기한 − 서버 기준 시각)"으로 이 기기의 시각으로 바꿔 두므로
 * 기기 시계가 서버와 달라도 늦게 숨기지 않는다.
 */
import { validOffer, type Offer, type OfferPage } from "@/lib/consumer/deals";
import { parseProduct, type Product } from "@/lib/consumer/product";
import { parsePrice, type Basis, type DealPrice, type ProductPrices, type StorePrice } from "@/lib/consumer/product-prices";
import { REGION_PARAM, requestedRegion, type Region } from "@/lib/consumer/region";
import { UNIT_LABELS } from "@/lib/consumer/offer-text";
import { isKeyOf, isObj, isPositive, isText, isTime } from "@/lib/consumer/response-check";

export const SAVED_PRODUCTS = 20;
export const KEEP_MS = 7 * 24 * 60 * 60 * 1000;
/** 일반가는 관측 168시간까지 현재 가격이다(정각 포함). 그 뒤는 온라인의 `past`처럼 지난 가격이다(contract 5.4·5.17) */
const FRESH_MS = 168 * 60 * 60 * 1000;

/** hide_at: 이 기기의 시각(ms)으로 이때부터 보이지 않는다. null이면 사본의 7일만 따른다 */
export type SavedRow<T> = { price: T; hide_at: number | null };
type Common = { key: string; /** 이 기기에서 조회를 시작한 때(ms) */ saved_at: number; /** 서버가 확인한 때 */ as_of: string; region: Region };
export type SavedProduct = Common & { kind: "product"; product: Product; basis: Basis; /** 지난 가격도 함께 둔다. 어느 쪽인지는 보일 때 visibleAt이 가른다 */ regular: SavedRow<StorePrice>[]; deals: SavedRow<DealPrice>[] };
export type SavedHome = Common & { kind: "home"; deals: SavedRow<Offer>[] };
export type Saved = SavedProduct | SavedHome;

export const productKey = (id: string) => `product:${id}`;

// ───────────────────────────── 만들기 ─────────────────────────────

export function savedHome(region: Region, { as_of, items }: OfferPage, askedAt: number): SavedHome {
  const deals = items.map((price) => ({ price, hide_at: askedAt + Date.parse(price.display_until) - Date.parse(as_of) }));
  return { kind: "home", key: "home", saved_at: askedAt, as_of, region, deals };
}

/**
 * 상품 가격에는 행마다의 표시 기한이 없다(contract 5.17). 종료 시각은 모두 지키고, 행사가(PROMOTION)가 아닌 할인은
 * 종료 전에도 표시할 수 없게 될 수 있어(5.14) 응답 전체의 기한(refresh_at → `ttl`)도 함께 지킨다.
 */
export function savedProduct(product: Product, region: Region, { page, ttl }: { page: ProductPrices; ttl: number }, askedAt: number): SavedProduct {
  const { as_of, basis } = page;
  const row = <T extends StorePrice>(price: T, limit: number): SavedRow<T> => {
    const left = Math.min(limit, price.valid_until === null ? Infinity : Date.parse(price.valid_until) - Date.parse(as_of));
    return { price, hide_at: left === Infinity ? null : askedAt + left };
  };
  return {
    kind: "product",
    key: productKey(product.id),
    saved_at: askedAt,
    as_of,
    region,
    product,
    basis,
    regular: [...page.regular.items, ...page.past.items].map((price) => row(price, Infinity)),
    deals: [...page.promotions.items, ...page.conditional.items].map((price) => row(price, price.price_type === "PROMOTION" ? Infinity : ttl)),
  };
}

// ───────────────────────────── 다시 검사하기 ─────────────────────────────

function parseRows<T>(rows: unknown, parse: (price: unknown) => T | null): SavedRow<T>[] | null {
  if (!Array.isArray(rows)) return null;
  const parsed = rows.map((row) => {
    if (!isObj(row) || !(row.hide_at === null || Number.isFinite(row.hide_at))) return null;
    const price = parse(row.price);
    return price && { price, hide_at: row.hide_at as number | null };
  });
  return parsed.every((row) => row !== null) ? parsed : null;
}

/** 저장소에서 꺼낸 값. 앱이 바뀌어 모양이 달라졌거나 손상됐으면 null */
export function parseSaved(v: unknown): Saved | null {
  if (!isObj(v) || !Number.isFinite(v.saved_at) || !isTime(v.as_of)) return null;
  const { region } = v;
  if (!isObj(region) || !isText(region.code) || !isText(region.name)) return null;
  const common = { saved_at: v.saved_at as number, as_of: v.as_of, region: { code: region.code, name: region.name } };
  if (v.kind === "home" && v.key === "home") {
    const asOf = Date.parse(v.as_of);
    const deals = parseRows(v.deals, (o) => (validOffer(o, asOf) ? o : null));
    return deals && { kind: "home", key: "home", ...common, deals };
  }
  const product = v.kind === "product" ? parseProduct(v.product) : null;
  const basis = v.basis;
  if (!product || v.key !== productKey(product.id) || !isObj(basis) || !isPositive(basis.base_quantity) || !isKeyOf(UNIT_LABELS, basis.base_unit)) return null;
  const regular = parseRows(v.regular, (o) => parsePrice(o, "REGULAR"));
  const deals = parseRows(v.deals, (o) => (isObj(o) && o.price_type !== "REGULAR" ? (parsePrice(o, o.price_type) as DealPrice | null) : null));
  return regular && deals && { kind: "product", key: productKey(product.id), ...common, product, basis: basis as Basis, regular, deals };
}

// ───────────────────────────── 언제까지 보일지 ─────────────────────────────

const isOld = (s: Pick<Saved, "saved_at">, now: number) => now - s.saved_at >= KEEP_MS;
/** 저장한 때보다 앞선 시각이면 시계를 되돌린 것이라 얼마나 지났는지 알 수 없다 */
const isAhead = (s: Pick<Saved, "saved_at">, now: number) => s.saved_at > now;

const newestFirst = (a: Saved, b: Saved) => b.saved_at - a.saved_at || a.key.localeCompare(b.key);

/** 저장한 값 중 지울 것의 key. 새로 저장할 때(`saving`)는 넘친 것과, 자리를 계속 차지할 앞선 시각의 것도 지운다. */
export function staleKeys(values: readonly unknown[], now: number, saving: boolean): string[] {
  const keyOf = (v: unknown) => (isObj(v) && typeof v.key === "string" ? [v.key] : []);
  const kept = values.map(parseSaved).filter((s) => s !== null && !isOld(s, now) && !(saving && isAhead(s, now))) as Saved[];
  const extra: Saved[] = saving ? kept.filter((s) => s.kind === "product").sort(newestFirst).slice(SAVED_PRODUCTS) : [];
  const keep = new Set(kept.filter((s) => !extra.includes(s)).map((s) => s.key));
  return values.flatMap(keyOf).filter((key) => !keep.has(key));
}

/** 같은 것을 더 나중에 물어 받은 사본이 이미 있다. 앞선 시각의 것은 시계를 되돌린 흔적이라 새 값으로 바꾼다 */
export function isSuperseded(saved: Saved, stored: readonly unknown[], now: number): boolean {
  return stored.map(parseSaved).some((s) => s?.key === saved.key && s.saved_at > saved.saved_at && !isAhead(s, now));
}

/** past: 관측이 최근인 순서 */
export type VisibleProduct = SavedProduct & { past: SavedRow<StorePrice>[] };
export type Visible = {
  home: SavedHome | null;
  /** 최근에 확인한 순서 */
  products: VisibleProduct[];
  /** 기한이 지나 뺀 행이 있는 사본 */
  trimmed: ReadonlySet<string>;
  /** 다음에 무언가를 숨기거나 지난 가격으로 옮겨야 하는 때. 없으면 Infinity */
  nextAt: number;
};

/** 지금 보여도 되는 것만 남긴다. */
export function visibleAt(saved: readonly Saved[], now: number): Visible {
  const trimmed = new Set<string>();
  let nextAt = Infinity;
  const live = <T>(key: string, rows: SavedRow<T>[]) =>
    rows.filter(({ hide_at }) => {
      const show = hide_at === null || now < hide_at;
      if (!show) trimmed.add(key);
      else if (hide_at !== null) nextAt = Math.min(nextAt, hide_at);
      return show;
    });
  let home: SavedHome | null = null;
  const products: VisibleProduct[] = [];
  const byAge = (s: SavedProduct) => {
    const [regular, past]: SavedRow<StorePrice>[][] = [[], []];
    for (const row of live(s.key, s.regular)) {
      const lastFresh = s.saved_at + Date.parse(row.price.observed_at) + FRESH_MS - Date.parse(s.as_of);
      if (now > lastFresh) past!.push(row);
      else {
        regular!.push(row);
        nextAt = Math.min(nextAt, lastFresh + 1);
      }
    }
    past!.sort((a, b) => Date.parse(b.price.observed_at) - Date.parse(a.price.observed_at));
    return { regular: regular!, past: past! };
  };
  for (const s of [...saved].sort(newestFirst)) {
    if (isOld(s, now) || isAhead(s, now)) continue;
    nextAt = Math.min(nextAt, s.saved_at + KEEP_MS);
    if (s.kind === "home") home = { ...s, deals: live(s.key, s.deals) };
    else products.push({ ...s, ...byAge(s), deals: live(s.key, s.deals) });
  }
  return { home, products, trimmed, nextAt };
}

// ───────────────────────────── 주소 ─────────────────────────────

/** 주소가 가리키는 상품과 지역. 상품 상세가 아니면 null */
export function askedProduct({ pathname, search }: { pathname: string; search: string }): { id: string; regionCode: string } | null {
  const id = /^\/products\/([^/]+)\/?$/.exec(pathname)?.[1];
  return id ? { id: id.toLowerCase(), regionCode: requestedRegion(new URLSearchParams(search).get(REGION_PARAM)) } : null;
}
