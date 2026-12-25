/**
 * 상품의 가격 이력(contract 5.20). 브라우저에서 같은 출처 프록시로 읽고, 갱신 규칙은 price-feed.ts.
 * 여기서는 응답 검사와 문구를 맡는다. 비교 값과 그래프에 넣을 기록은 서버가 정한 대로 쓴다(PLAN 2절).
 */
import type { Schema } from "@ddooby-mart/api-client";

import { isValidDate, kstDateOf, kstEndAfterLastDay } from "@/lib/admin/kst";
import { validTerms } from "@/lib/consumer/deals";
import { SOURCE_LABELS, UNIT_LABELS, conditionText, openPeriodText, specText, unitPriceText } from "@/lib/consumer/offer-text";
import type { FeedResult, FeedState } from "@/lib/consumer/price-feed";
import { CONDITIONAL, isTimeOrNull, rowsOf } from "@/lib/consumer/product-prices";
import { hasSpec, isKeyOf, isObj, isPositive, isText, isTime, isUnitValue, isWon } from "@/lib/consumer/response-check";
import { formatDateLabel } from "@/lib/date";

type ApiHistory = Schema<"ProductHistory">;
type ApiRecord = Schema<"HistoryRecord">;
export type Period = ApiHistory["period"];
/** 일반가인데 그래프에 없는 까닭. other: 그날 그래프에 넣은 기록을 이 응답에서 볼 수 없다 */
export type OffChart = "lower" | "same" | "other" | "no-value";
export type HistoryRecord = ApiRecord & { off_chart: OffChart | null };
export type HistoryStore = { id: string; name: string };
export type PriceHistory = Pick<ApiHistory, "as_of" | "period" | "from" | "to" | "mode" | "truncated" | "latest_before"> & {
  /** 단위가격의 기준. 판매가로 비교하는 상품이면 null */
  basis: { base_quantity: string; base_unit: NonNullable<ApiHistory["base_unit"]> } | null;
  records: HistoryRecord[];
  /** 믿을 수 없는 값이라 뺀 행이 있다 */
  incomplete: boolean;
  /** 서버가 보낸 수 */
  received: number;
  /** 최근에 확인한 순. 1년으로 넓혀도 3개월에 있던 마트가 앞에 그대로 있어 색과 모양이 바뀌지 않는다 */
  stores: HistoryStore[];
};

export const PERIOD_LABELS: Record<Period, string> = { "3m": "최근 3개월", "1y": "1년" };

// ───────────────────────────── 응답 검사 ─────────────────────────────

function parseRecord(o: unknown, page: Pick<ApiHistory, "from" | "to" | "mode">): ApiRecord | null {
  if (!isObj(o) || !isText(o.price_id) || !isText(o.store_id) || !isText(o.store_name)) return null;
  const regular = o.price_type === "REGULAR";
  if (!regular && o.price_type !== "PROMOTION" && !isKeyOf(CONDITIONAL, o.price_type)) return null;
  // 일반가가 아닌 값이 그래프에 섞이면 안 된다
  if (o.value !== null && !(regular && (page.mode === "AMOUNT" ? isWon(o.value) : isUnitValue(o.value)))) return null;
  if (typeof o.on_chart !== "boolean" || (o.on_chart && o.value === null)) return null;
  if (!isWon(o.sale_price) || !hasSpec(o) || !isKeyOf(SOURCE_LABELS, o.source_type)) return null;
  if (!isTime(o.observed_at) || !isValidDate(o.observed_on) || o.observed_on < page.from || o.observed_on > page.to) return null;
  // 행사와 기록의 기간이 겹치지 않으면 시작이 종료보다 늦을 수 있다. 이력으로는 옳은 기록이라 빼지 않고 문구에서 다룬다
  if (!isTimeOrNull(o.valid_from) || !isTimeOrNull(o.valid_until)) return null;
  // 조건을 다 읽지 못하면 누구나 사는 가격처럼 보일 수 있다
  if (!regular && !validTerms(o)) return null;
  return o as ApiRecord;
}

const dayKey = (r: ApiRecord) => `${r.store_id} ${r.observed_on}`;

function withReasons(records: ApiRecord[]): HistoryRecord[] {
  const shown = new Map(records.filter((r) => r.on_chart).map((r) => [dayKey(r), r.value]));
  const reason = (r: ApiRecord): OffChart | null => {
    if (r.price_type !== "REGULAR" || r.on_chart) return null;
    if (r.value === null) return "no-value";
    const picked = shown.get(dayKey(r));
    return picked === undefined ? "other" : picked === r.value ? "same" : "lower";
  };
  return records.map((r) => ({ ...r, off_chart: reason(r) }));
}

/** 자정이 지나면 기간이, 가격의 적용이 끝나면 끝났다는 표시가 달라진다. 그 가운데 이른 때까지만 보여 준다. */
function ttlOf(asOf: string, to: string, records: ApiRecord[]): number {
  const now = Date.parse(asOf);
  const ends = records.flatMap((r) => (r.valid_until ? [Date.parse(r.valid_until)] : [])).filter((t) => t > now);
  return Math.min(Date.parse(kstEndAfterLastDay(to)!), ...ends) - now;
}

/** 행 하나가 이상하면 그 행만 뺀다. 기간이나 값의 뜻을 알 수 없는 응답은 전체를 실패로 본다. */
export function parsePriceHistory(data: unknown, period: Period): { page: PriceHistory; ttl: number } | null {
  if (!isObj(data) || !isTime(data.as_of) || data.period !== period) return null;
  if (!isValidDate(data.from) || !isValidDate(data.to) || data.from >= data.to) return null;
  if (data.mode !== "AMOUNT" && data.mode !== "UNIT_PRICE") return null;
  if (data.mode === "UNIT_PRICE" && !(isPositive(data.base_quantity) && isKeyOf(UNIT_LABELS, data.base_unit))) return null;
  if (!Array.isArray(data.records) || typeof data.truncated !== "boolean") return null;
  if (data.latest_before !== null && !isValidDate(data.latest_before)) return null;
  const { as_of, from, to, mode, truncated, latest_before, base_quantity, base_unit } = data as ApiHistory;
  const { items, incomplete } = rowsOf(data.records as unknown[], (r) => parseRecord(r, { from, to, mode }));
  const ttl = ttlOf(as_of, to, items);
  if (ttl <= 0) return null;
  const page: PriceHistory = {
    as_of, period, from, to, mode, truncated, latest_before, incomplete,
    basis: mode === "UNIT_PRICE" ? { base_quantity: base_quantity!, base_unit: base_unit! } : null,
    records: withReasons(items),
    received: data.records.length,
    stores: [...new Map(items.map((r) => [r.store_id, { id: r.store_id, name: r.store_name }])).values()],
  };
  return { page, ttl };
}

/** 404면 지역이나 상품이 그사이 비활성이 된 것이라 화면을 다시 읽게 한다(product-prices.ts와 같다). */
export async function loadPriceHistory(
  productId: string,
  regionCode: string,
  period: Period,
  { signal, fetcher = fetch }: { signal?: AbortSignal; fetcher?: typeof fetch } = {},
): Promise<FeedResult<PriceHistory>> {
  const response = await fetcher(`/api/v1/products/${encodeURIComponent(productId)}/history?${new URLSearchParams({ region: regionCode, period })}`, {
    cache: "no-store",
    credentials: "omit",
    headers: { accept: "application/json" },
    signal,
  });
  if (response.status === 404) return { kind: "region-gone" };
  const parsed = response.ok ? parsePriceHistory(await response.json(), period) : null;
  return parsed ? { kind: "ok", ...parsed } : { kind: "error" };
}

// ───────────────────────────── 화면에 보일 것 ─────────────────────────────

/**
 * 지금 보일 이력. 지난 사실이라 다시 읽는 동안에는 앞 응답을 그대로 두어 보던 자리를 지킨다(현재 가격은 숨긴다, price-feed.ts).
 * 다시 읽지 못하면 옛 자료를 최신처럼 두지 않는다. feed의 outline에 앞 응답을 통째로 넣어 쓴다.
 */
export const shownHistory = (state: FeedState<PriceHistory, PriceHistory>): PriceHistory | null =>
  state.kind === "ok" ? state.page : state.kind === "loading" ? state.outline : null;

/** 고른 마트의 기록. 이 기간에 없는 마트면(1년에서 고르고 3개월로 바꾼 때) 전체를 보여 준다. */
export function narrow(page: PriceHistory, storeId: string | null): { store: HistoryStore | null; records: HistoryRecord[] } {
  const store = page.stores.find((s) => s.id === storeId) ?? null;
  return { store, records: store ? page.records.filter((r) => r.store_id === store.id) : page.records };
}

/** to에서 1년 전 같은 날의 다음 날. 서버의 1년 조회가 시작하는 날과 같다(2월 29일의 1년 전은 2월 28일). */
export function yearStart(to: string): string {
  const [y, m, d] = to.split("-").map(Number) as [number, number, number];
  const day = m === 2 && d === 29 ? 28 : d;
  return new Date(Date.UTC(y - 1, m - 1, day + 1)).toISOString().slice(0, 10);
}

export type HistoryNotice = { title: string; body: string; /** "1년 보기" 단추를 둔다 */ widen: boolean };

/** 그래프 자리에 대신 보일 안내. 그래프에 넣을 점이 있으면 null */
export function historyNotice(page: PriceHistory): HistoryNotice | null {
  const { records, incomplete, period, latest_before: before, to } = page;
  if (records.some((r) => r.on_chart)) return null;
  if (records.some((r) => r.price_type === "REGULAR")) {
    return { title: "그래프로 비교할 일반가가 없어요", body: "아래 기록에서 가격과 이유를 확인해 주세요.", widen: false };
  }
  if (incomplete) {
    return { title: "일반가를 확인할 수 없어요", body: records.length > 0 ? "읽을 수 있는 기록만 아래에 보여요." : "잠시 후 다시 확인해 주세요.", widen: false };
  }
  if (records.length > 0) return { title: "일반가 기록이 없어요", body: "아래에서 행사·조건부 가격을 확인해 주세요.", widen: false };
  if (before === null) return { title: "아직 가격 기록이 없어요", body: "이 지역 마트에서 가격을 확인하면 여기에 표시돼요.", widen: false };
  return {
    title: `${period === "3m" ? "최근 3개월" : "최근 1년"} 동안 기록이 없어요`,
    body: `마지막 확인일 ${formatDateLabel(before)}`,
    widen: period === "3m" && before >= yearStart(to),
  };
}

/** "100g당 298원"에서 기준과 금액을 나눈다. 판매가로 비교하는 상품이거나 값이 없으면 null */
export function unitValue(value: string | null, basis: PriceHistory["basis"]): { per: string; amount: string } | null {
  const [per, amount] = (value !== null && basis && unitPriceText({ value, ...basis })?.split("당 ")) || [];
  return per && amount ? { per, amount } : null;
}

export const OFF_CHART_TEXT: Record<OffChart, string> = {
  lower: "그날 더 낮은 가격이 있어 그래프에는 없어요",
  same: "그날 같은 가격이 또 있어 그래프에는 한 번만 표시했어요",
  other: "그날 다른 일반가가 있어 그래프에는 없어요",
  "no-value": "비교 단위로 환산할 수 없어 그래프에는 없어요",
};

const TYPE_LABELS = { REGULAR: "일반가", PROMOTION: "행사가", MEMBER: "회원가", CARD: "카드가", CLEARANCE: "마감 할인" } as const;

/** 행사·조건부 가격의 기간. 해마다 되풀이되는 행사를 구분하게 연도를 늘 적는다. 모르면 null */
function dealPeriod(from: string | null, until: string | null): string | null {
  if (from && until && Date.parse(from) >= Date.parse(until)) return null;
  const text = openPeriodText(from, until);
  if (!text || !from || !until) return text;
  return /^\d{4}\./.test(text) ? text : `${kstDateOf(from)!.slice(0, 4)}.${text}`;
}

export type RecordText = {
  label: string;
  /** 일반가가 아닌 가격의 조건 */
  details: string[];
  /** 가격의 기간. 확인한 날과 다르다. 일반가는 끝난 때만 적는다: 오늘 점이 현재 일반가와 다를 수 있는 까닭이다 */
  period: string | null;
  /** 이미 끝난 행사·조건부 가격의 표시 */
  ended: string | null;
  /** 그래프에 없는 일반가의 이유 */
  reason: string | null;
};

export function recordText(record: HistoryRecord, asOf: string): RecordText {
  const { price_type: type, valid_from: from, valid_until: until, off_chart } = record;
  const over = until !== null && Date.parse(until) <= Date.parse(asOf);
  if (type === "REGULAR") {
    const period = over ? `${openPeriodText(null, until)} 적용된 가격이에요` : null;
    return { label: TYPE_LABELS.REGULAR, details: [], period, ended: null, reason: off_chart && OFF_CHART_TEXT[off_chart] };
  }
  const condition = conditionText({ ...record, price_type: type });
  const details = type === "CARD" && record.conditions.card_issuer ? [condition.label, ...condition.details] : condition.details;
  const label = type === "BULK" || type === "MULTIBUY" ? condition.label : TYPE_LABELS[type];
  const known = dealPeriod(from, until);
  const period = `${type === "PROMOTION" ? "행사 기간" : "적용 기간"} ${known ?? "확인 안 됨"}${known && !until ? " · 종료일 확인 안 됨" : ""}`;
  return { label, details, period, ended: over ? (type === "PROMOTION" ? "끝난 행사" : "적용 끝남") : null, reason: null };
}

/** 금액 옆에 적을 양. 양이 저마다 다른 상품과 환산하지 못한 일반가에만 쓴다. */
export function recordSpec(record: HistoryRecord, page: Pick<PriceHistory, "mode">): string | null {
  return page.mode === "UNIT_PRICE" || record.off_chart === "no-value" ? specText(record) : null;
}
