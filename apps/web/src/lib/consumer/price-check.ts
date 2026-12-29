/**
 * 가격 체크(contract 5.18). 매장에서 본 가격을 서버에 보내 판단을 받는다. 갱신 규칙은 price-feed.ts.
 * 여기서는 입력 검사, 응답 검사, 문구를 맡는다. 판단·차액·비율은 서버 값을 그대로 쓰고 계산하지 않는다(PLAN 2절).
 * 입력한 가격은 요청 본문에만 싣는다. 주소·저장소·로그에 남기지 않는다.
 */
import type { Schema } from "@ddooby-mart/api-client";

import { UNIT_LABELS } from "@/lib/consumer/offer-text";
import type { FeedResult } from "@/lib/consumer/price-feed";
import type { Product } from "@/lib/consumer/product";
import { CONDITIONAL, isTimeOrNull, parsePrice, rowsOf, type Basis, type DealPrice, type Rows, type StorePrice } from "@/lib/consumer/product-prices";
import { calculationLimit, type RateLimit } from "@/lib/consumer/rate-limit";
import { isCount, isKeyOf, isObj, isPositive, isTime, isUnitValue, isWon, type Obj } from "@/lib/consumer/response-check";
import { formatDecimal, formatWon } from "@/lib/money";

// ───────────────────────────── 입력 ─────────────────────────────

type Request = Schema<"PriceCheckRequest">;
export type CheckUnit = NonNullable<Request["quantity_unit"]>;
/** 입력칸의 글자 그대로. amount는 쉼표를 뺀 값 */
export type CheckDraft = { amount: string; quantity: string; unit: CheckUnit };
export type CheckInput = Omit<Request, "region" | "product_id">;
export type CheckErrors = { amount?: string; quantity?: string };

type BaseUnit = NonNullable<Product["basis"]>["base_unit"];
/** 규격 없는 상품이 함께 받는 양. 기준 단위와 같은 종류만 고를 수 있다 */
export const MEASURES: Record<BaseUnit, { label: string; missing: string; units: readonly [CheckUnit, ...CheckUnit[]] }> = {
  g: { label: "무게", missing: "무게를 입력해 주세요.", units: ["kg", "g"] },
  mL: { label: "용량", missing: "용량을 입력해 주세요.", units: ["L", "mL"] },
  ea: { label: "개수", missing: "개수를 입력해 주세요.", units: ["ea"] },
};

const AMOUNT_MAX_DIGITS = 8; // 99,999,999원
/** 서버와 같은 자릿수 */
const QUANTITY = /^\d{1,9}(\.\d{1,3})?$/;

/** 붙여 넣은 "3,080원"은 읽고, "-500"·"12.5"처럼 뜻이 달라질 글자는 지우지 않고 그대로 둬 오류로 알린다. */
export function cleanAmount(text: string): string {
  const plain = text.normalize("NFKC").replace(/[,\s원]/g, "");
  return /^\d+$/.test(plain) ? plain.replace(/^0+(?=\d)/, "") : plain;
}

/** 입력칸에 보일 글자. 숫자가 아니면 입력한 그대로 */
export const amountText = (amount: string) => formatWon(amount) ?? amount;

/** 쉼표가 바뀌어도 커서가 같은 숫자 뒤에 있게 한다. `before`는 커서 앞의 쉼표 아닌 글자 수. */
export function caretAfter(text: string, before: number): number {
  let at = 0;
  for (let left = before; at < text.length && left > 0; at++) if (text[at] !== ",") left--;
  return at;
}

export function readDraft(draft: CheckDraft, measure: { missing: string } | null): { input: CheckInput } | { errors: CheckErrors } {
  const errors: CheckErrors = {};
  const { amount } = draft;
  if (amount === "") errors.amount = "가격표 금액을 입력해 주세요.";
  else if (!/^-?\d+$/.test(amount)) errors.amount = "금액은 숫자로만 입력해 주세요.";
  else if (!isWon(amount) || amount.length > AMOUNT_MAX_DIGITS) errors.amount = "1원부터 99,999,999원까지 입력해 주세요.";

  const quantity = draft.quantity.normalize("NFKC").trim();
  if (measure && quantity === "") errors.quantity = measure.missing;
  else if (measure && !(QUANTITY.test(quantity) && isPositive(quantity))) errors.quantity = "0보다 큰 숫자로, 소수점 아래 3자리까지 입력해 주세요.";

  if (errors.amount || errors.quantity) return { errors };
  return { input: measure ? { amount, quantity, quantity_unit: draft.unit } : { amount } };
}

// ───────────────────────────── 응답 검사 ─────────────────────────────

type ApiCheck = Schema<"PriceCheck">;
export type Judgement = NonNullable<ApiCheck["judgement"]>;
/** 2곳부터 있는 값 */
export type CheckStats = { lowest: string; highest: string; average: string; ratio: string; judgement: Judgement };
export type PriceCheck = {
  /** AMOUNT는 원끼리, UNIT_PRICE는 기준량당 가격끼리 */
  mode: ApiCheck["mode"];
  basis: Basis;
  input: string;
  store_count: number;
  /** 입력 − 최저(1곳이면 입력 − 그 가격). 0곳이면 null */
  difference: string | null;
  /** 1곳일 때 그 마트의 값 */
  single: string | null;
  stats: CheckStats | null;
  prices: Rows<StorePrice>;
  deals: Rows<DealPrice>;
};

/** 판단마다 최저가 차액과 평균 비율의 부호. 반올림하면 0이 될 수 있어 0도 받는다 */
const SIGNS: Record<Judgement, { difference: 1 | -1; ratio: 1 | -1 | 0 }> = {
  LOWEST: { difference: -1, ratio: -1 },
  BELOW_AVERAGE: { difference: 1, ratio: -1 },
  AVERAGE: { difference: 1, ratio: 0 },
  ABOVE_AVERAGE: { difference: 1, ratio: 1 },
  HIGHEST: { difference: 1, ratio: 1 },
};
const signOf = (value: string) => (!/[1-9]/.test(value) ? 0 : value.startsWith("-") ? -1 : 1);
const fits = (value: string, expected: number) => signOf(value) === 0 || signOf(value) === expected;

const isText40 = (v: unknown, pattern: RegExp): v is string => typeof v === "string" && v.length <= 40 && pattern.test(v);
const FORMS = {
  AMOUNT: { value: (v: unknown): v is string => isWon(v), difference: /^-?\d+$/ },
  UNIT_PRICE: { value: (v: unknown): v is string => isUnitValue(v), difference: /^-?\d+\.\d{2}$/ },
};

/** 비교한 값. 원끼리면 판매가, 아니면 기준량당 가격 */
export const comparedValue = (mode: PriceCheck["mode"], price: StorePrice) => (mode === "AMOUNT" ? price.sale_price : price.value!);

function parseStats(d: Obj, mode: PriceCheck["mode"]): CheckStats | null {
  const { lowest, highest, average, ratio_percent: ratio, judgement, difference } = d;
  const { value } = FORMS[mode];
  if (!value(lowest) || !value(highest) || !isUnitValue(average) || !isText40(ratio, /^-?\d+\.\d$/) || !isKeyOf(SIGNS, judgement)) return null;
  // 크기 비교만 한다. 금액은 1억 원 미만이라 Number로 충분하다
  if (Number(lowest) > Number(average) || Number(average) > Number(highest)) return null;
  const signs = SIGNS[judgement as Judgement];
  if (!fits(difference as string, signs.difference) || !fits(ratio, signs.ratio)) return null;
  // 원끼리의 차액은 반올림이 없다. 최저가와 같으면 판단은 LOWEST뿐이다
  if (mode === "AMOUNT" && judgement !== "LOWEST" && signOf(difference as string) === 0) return null;
  return { lowest, highest, average: average as string, ratio, judgement: judgement as Judgement };
}

const SAMPLES: readonly ApiCheck["sample"][] = ["NONE", "SINGLE", "LOW_SAMPLE", "OK"];
const isDeal = (v: unknown) => v === "PROMOTION" || isKeyOf(CONDITIONAL, v);

/** 판단이나 통계를 믿을 수 없으면 전체를 실패로 본다. 목록의 한 행만 이상하면 그 행만 뺀다. */
export function parsePriceCheck(data: unknown, request: CheckInput): { page: PriceCheck; ttl: number } | null {
  if (!isObj(data) || !isTime(data.as_of) || !isTimeOrNull(data.refresh_at)) return null;
  const mode = request.quantity === undefined ? "AMOUNT" : "UNIT_PRICE";
  const { value, difference: differenceForm } = FORMS[mode];
  if (data.mode !== mode || !isPositive(data.base_quantity) || !isKeyOf(UNIT_LABELS, data.base_unit)) return null;
  if (!value(data.input) || (mode === "AMOUNT" && data.input !== request.amount)) return null;
  if (!Array.isArray(data.prices) || !Array.isArray(data.deals)) return null;
  const count = data.store_count as number;
  if (!isCount(count, 0) || data.prices.length !== count || data.sample !== SAMPLES[Math.min(count, 3)]) return null;

  // 마트 수에 맞는 값만 있어야 한다
  const absent = (...keys: string[]) => keys.every((key) => data[key] === null);
  if (count === 0 ? !absent("difference") : !isText40(data.difference, differenceForm)) return null;
  if (count === 1 ? !value(data.value) : !absent("value")) return null;
  const stats = count >= 2 ? parseStats(data, mode) : null;
  if (count >= 2 ? !stats : !absent("lowest", "highest", "average", "ratio_percent", "judgement")) return null;

  const prices = rowsOf(data.prices as unknown[], (p) => parsePrice(p, "REGULAR"));
  const deals = rowsOf(data.deals as unknown[], (p) => (isObj(p) && isDeal(p.price_type) ? (parsePrice(p, p.price_type) as DealPrice | null) : null));
  if (!prices.incomplete && count > 0) {
    const [first, last] = [prices.items[0]!, prices.items.at(-1)!].map((p) => comparedValue(mode, p));
    if (first !== (stats ? stats.lowest : data.value) || last !== (stats ? stats.highest : data.value)) return null;
  }

  const { as_of, refresh_at } = data as { as_of: string; refresh_at: string | null };
  if (refresh_at === null && count + data.deals.length > 0) return null;
  const ttl = refresh_at === null ? Infinity : Date.parse(refresh_at) - Date.parse(as_of);
  if (ttl < 0) return null;
  const page: PriceCheck = {
    mode,
    basis: { base_quantity: data.base_quantity as string, base_unit: data.base_unit as Basis["base_unit"] },
    input: data.input,
    store_count: count,
    difference: data.difference as string | null,
    single: data.value as string | null,
    stats,
    prices,
    deals,
  };
  return { page, ttl };
}

/** 상품과 지역은 화면을 열 때 이미 확인했다. 404면 그사이 비활성이 된 것이라 화면을 다시 읽게 한다. */
export async function loadPriceCheck(
  productId: string,
  regionCode: string,
  input: CheckInput,
  { signal, fetcher = fetch, limit = calculationLimit }: { signal?: AbortSignal; fetcher?: typeof fetch; limit?: RateLimit } = {},
): Promise<FeedResult<PriceCheck>> {
  const wait = limit.current();
  if (wait) return { kind: "busy", wait };
  const response = await fetcher("/api/v1/price-check", {
    method: "POST",
    cache: "no-store",
    credentials: "omit",
    headers: { accept: "application/json", "content-type": "application/json" },
    body: JSON.stringify({ region: regionCode, product_id: productId, ...input } satisfies Request),
    signal,
  });
  if (response.status === 404) return { kind: "region-gone" };
  if (response.status === 422) return { kind: "rejected" };
  if (response.status === 429) return { kind: "busy", wait: limit.block(response) };
  const parsed = response.ok ? parsePriceCheck(await response.json(), input) : null;
  return parsed ? { kind: "ok", ...parsed } : { kind: "error" };
}

// ───────────────────────────── 문구 ─────────────────────────────
// 사실만 말하고 구매를 권하지 않는다(사용자 결정, contract 5.18 표)

const TITLES: Record<Exclude<Judgement, "LOWEST">, string> = {
  BELOW_AVERAGE: "평균보다 싸요",
  AVERAGE: "평균과 같아요",
  ABOVE_AVERAGE: "평균보다 비싸요",
  HIGHEST: "최고가보다 비싸요",
};

export function checkTitle({ store_count, stats, difference }: PriceCheck): string {
  if (store_count === 0) return "비교할 일반가가 없어요";
  if (!stats) return "한 곳만 확인됐어요";
  if (stats.judgement !== "LOWEST") return TITLES[stats.judgement];
  return signOf(difference!) < 0 ? "최저가보다 싸요" : "최저가와 같아요";
}

/** "2,980원", "3,180.50원". 0.00은 반올림된 양수라 "0.01원 미만" */
export function wonText(value: string): string {
  const text = formatDecimal(value.replace(/\.0+$/, ""));
  if (text === null) return "확인할 수 없음";
  return text === "0" ? "0.01원 미만" : `${text}원`;
}

/** "100원 비싸요" · "같아요". 단위가격은 반올림해 0이어도 판단이 다르다고 하면 같다고 하지 않는다. */
export function differenceText({ difference, stats }: PriceCheck): string {
  const sign = signOf(difference!);
  if (sign === 0 && (!stats || stats.judgement === "LOWEST")) return "같아요";
  return `${wonText(difference!.replace("-", ""))} ${sign < 0 ? "싸요" : "비싸요"}`;
}

/** "3.1% 싸요" · "0.1% 미만 비싸요" · "같아요" */
export function ratioText({ stats, input }: PriceCheck): string {
  const { ratio, judgement, lowest, highest } = stats!;
  // 모든 마트의 가격이 같고 입력도 같으면 판단은 LOWEST지만 평균과도 같다.
  // 반올림해서 같아 보이는 값도 있어 판단과 비율까지 맞을 때만 쓴다(contract 5.18)
  const allSame = judgement === "LOWEST" && signOf(ratio) === 0 && lowest === highest && input === lowest;
  if (judgement === "AVERAGE" || allSame) return "같아요";
  const size = signOf(ratio) === 0 ? "0.1% 미만" : `${formatDecimal(ratio.replace("-", "").replace(/\.0$/, ""))}%`;
  return `${size} ${SIGNS[judgement].ratio < 0 ? "싸요" : "비싸요"}`;
}
