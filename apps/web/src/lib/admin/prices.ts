/**
 * 가격·행사·출처(T08) 관리자 화면 공용 규칙. 브라우저·서버 액션이 같이 쓴다.
 *
 * - 금액은 Won 문자열 그대로 다룬다(표시는 formatWon). 합계·차액·단위가격 같은 산술은 하지 않는다(T09·서버)
 * - 웹은 형식만 미리 확인한다. 중복·규격·정상가 ≥ 판매가·기간 순서·실효 활성 판정은 API 한 곳에서 하고,
 *   웹은 409/422를 필드 옆 문구로 바꾼다(T08 지시 9)
 * - 시각은 lib/admin/kst.ts로 KST 경계 시각을 만들어 보낸다
 */
import type { AdminApiResult, ApiErrorDetail } from "@/lib/admin/api";
import {
  FORM_MESSAGES,
  QUANTITY_PATTERN,
  WS,
  charLength,
  hasInvisibleChars,
  isUuid,
  isValidCursor,
  mapFailure,
  normalizeText,
  type FieldErrors,
  type FormFailure,
  type Page,
  type Validated,
} from "@/lib/admin/catalog";
import { formatKstDateTime, formatPeriod, isValidDate, kstEndAfterLastDay, kstLocalToOffset, kstStartOf } from "@/lib/admin/kst";
import { QUANTITY_UNITS, formatSpec, type QuantityUnit } from "@/lib/admin/products";
import { formatWon, type Won } from "@/lib/money";

// ───────────────────────────── 유형 ─────────────────────────────

export const PRICE_TYPES = ["REGULAR", "PROMOTION", "MEMBER", "CARD", "BULK", "MULTIBUY", "CLEARANCE"] as const;
export type PriceType = (typeof PRICE_TYPES)[number];

export const PRICE_TYPE_LABELS: Record<PriceType, string> = {
  REGULAR: "일반가",
  PROMOTION: "행사가",
  MEMBER: "회원가",
  CARD: "카드 할인가",
  BULK: "묶음 구매가",
  MULTIBUY: "N+M 증정",
  CLEARANCE: "마감 할인",
};

export const PRICE_TYPE_HINTS: Record<PriceType, string> = {
  REGULAR: "조건 없이 누구나 사는 가격이에요.",
  PROMOTION: "전단지·매장 행사 가격이에요. 행사를 고르면 기간은 행사 기간을 따라요.",
  MEMBER: "회원만 받는 가격이에요. 어떤 회원인지 적어 주세요.",
  CARD: "특정 카드로 결제할 때 가격이에요. 조건을 적어 주세요.",
  BULK: "여러 개를 함께 살 때 묶음 총액이에요. 판매가는 묶음 전체 금액이에요.",
  MULTIBUY: "1+1·2+1처럼 사면 더 주는 행사예요. 판매가는 사는 개수만큼의 금액이에요.",
  CLEARANCE: "마감·유통기한 임박 할인 가격이에요.",
};

export const SOURCE_TYPES = ["MANUAL", "BULK_IMPORT", "FLYER", "RECEIPT", "PRICE_TAG"] as const;
export type SourceType = (typeof SOURCE_TYPES)[number];
export const SOURCE_TYPE_LABELS: Record<SourceType, string> = {
  MANUAL: "직접 확인",
  BULK_IMPORT: "일괄 등록",
  FLYER: "전단지",
  RECEIPT: "영수증",
  PRICE_TAG: "가격표",
};
/** 웹에서 새로 만들 수 있는 출처 유형(일괄 등록은 수집 기능 몫). */
export const CREATABLE_SOURCE_TYPES = ["MANUAL", "FLYER", "RECEIPT", "PRICE_TAG"] as const satisfies readonly SourceType[];
/** 특정 마트의 문서라 마트가 필수인 유형(T04 CHECK). */
export const STORE_REQUIRED_SOURCE_TYPES: readonly SourceType[] = ["FLYER", "RECEIPT", "PRICE_TAG"];

export const PRICE_STATES = ["CURRENT", "SUPERSEDED", "REVOKED"] as const;
export type PriceState = (typeof PRICE_STATES)[number];
export const PRICE_STATE_LABELS: Record<PriceState, string> = { CURRENT: "현재", SUPERSEDED: "정정됨", REVOKED: "철회됨" };

export type StateFilter = "current" | "all";
export function parseStateFilter(value: unknown): StateFilter {
  return value === "all" ? "all" : "current";
}

export const WON_MAX_DIGITS = 8; // 99,999,999원
export const COUNT_MAX = 99;
export const PACK_MAX = 999;
export const LABEL_MAX = 200;
export const DESCRIPTION_MAX = 200;
export const CARD_ISSUER_MAX = 50;
export const REASON_MAX = 500;
export const PROMOTION_TITLE_MAX = 200;
export const PROMOTION_DESCRIPTION_MAX = 1000;

// ───────────────────────────── 유형별 칸 ─────────────────────────────

export type Need = "required" | "optional" | "none";
export type PriceFields = {
  /** 행사 선택(PROMOTION만, 필수). PROMOTION이면 기간은 행사 값을 따른다 */
  promotion: boolean;
  /** 기간 입력(PROMOTION 외) */
  period: boolean;
  /** 사는 개수·더 주는 개수(MULTIBUY만, 필수) */
  buyFree: boolean;
  /** 묶음 수량(BULK만, 필수) */
  bundle: boolean;
  /** 조건 설명: MEMBER·CARD 필수, REGULAR 금지, 나머지 선택(계약 보완 1) */
  description: Need;
  /** 카드사(CARD만, 선택) */
  cardIssuer: boolean;
  /** 1회 구매 한도(모든 유형 선택) */
  purchaseLimit: true;
};

export function fieldsFor(type: PriceType): PriceFields {
  return {
    promotion: type === "PROMOTION",
    period: type !== "PROMOTION",
    buyFree: type === "MULTIBUY",
    bundle: type === "BULK",
    description: type === "MEMBER" || type === "CARD" ? "required" : type === "REGULAR" ? "none" : "optional",
    cardIssuer: type === "CARD",
    purchaseLimit: true,
  };
}

/** 판매가·정상가 칸 이름(유형마다 뜻이 달라 레이블을 바꾼다). */
export function priceLabels(type: PriceType, buyCount?: string, bundle?: string): { sale: string; regular: string } {
  if (type === "MULTIBUY") {
    const n = /^[0-9]{1,2}$/.test(buyCount ?? "") ? `${buyCount}개` : "사는 개수";
    return { sale: `판매가(${n} 값)`, regular: `정상가(${n} 값)` };
  }
  if (type === "BULK") {
    const n = /^[0-9]{1,2}$/.test(bundle ?? "") ? `${bundle}개` : "묶음";
    return { sale: `판매가(${n} 묶음 총액)`, regular: `정상가(${n} 값)` };
  }
  return { sale: "판매가", regular: "정상가" };
}

// ───────────────────────────── 금액 입력 ─────────────────────────────

const WON_STRIP = new RegExp(`[,${WS}]|원$`, "g");

/**
 * 금액 입력 정리: 쉼표·공백·끝의 "원"을 빼고 숫자만 남긴다. 앞의 0은 지운다.
 * 숫자가 아니면 format, 0이면 zero, 99,999,999원 초과(9자리 이상)면 tooLarge. 산술 없이 문자열로만 판단한다.
 */
export function cleanWon(raw: string): { ok: true; value: Won } | { ok: false; reason: "empty" | "format" | "zero" | "tooLarge" } {
  const stripped = raw.trim().replace(WON_STRIP, "");
  if (!stripped) return { ok: false, reason: "empty" };
  if (!/^[0-9]+$/.test(stripped)) return { ok: false, reason: "format" };
  const value = stripped.replace(/^0+/, "");
  if (!value) return { ok: false, reason: "zero" };
  if (value.length > WON_MAX_DIGITS) return { ok: false, reason: "tooLarge" };
  return { ok: true, value };
}

// ───────────────────────────── 멱등 키 ─────────────────────────────

export const IDEMPOTENCY_KEY_PATTERN = /^[A-Za-z0-9._:-]{8,128}$/;

/** 제출 하나를 가리키는 키(T04 형식). 폼을 열 때 만들고, 재전송에는 같은 키, 성공 뒤 새 키. */
export function newIdempotencyKey(random: () => string = () => crypto.randomUUID()): string {
  return `web-${random()}`;
}

// ───────────────────────────── 응답 파싱 ─────────────────────────────

export type PriceConditions = { description?: string; card_issuer?: string; bundle_quantity?: number; purchase_limit?: number };

export type PriceRecord = {
  id: string;
  storeId: string;
  storeName: string;
  storeProductId: string;
  productId: string;
  productName: string;
  priceType: PriceType;
  salePrice: Won;
  regularPrice: Won | null;
  promotionId: string | null;
  promotionTitle: string | null;
  sourceId: string;
  sourceType: SourceType;
  sourceLabel: string;
  buyCount: number | null;
  freeCount: number | null;
  conditions: PriceConditions;
  quantity: string;
  quantityUnit: QuantityUnit;
  packCount: number;
  observedAt: string;
  validFrom: string | null;
  validUntil: string | null;
  publishedAt: string;
  supersedesId: string | null;
  supersededAt: string | null;
  revokedAt: string | null;
  revokeReason: string | null;
  createdByName: string | null;
  state: PriceState;
};

export type PriceDetail = { record: PriceRecord; chain: PriceRecord[] };

export type Promotion = {
  id: string;
  storeId: string;
  storeName: string;
  sourceId: string;
  sourceType: SourceType;
  sourceLabel: string;
  title: string;
  description: string | null;
  validFrom: string | null;
  validUntil: string | null;
  active: boolean;
  currentPriceCount: number;
  replacesId: string | null;
  replacedById: string | null;
  createdAt: string;
  updatedAt: string;
};

export type PriceSource = {
  id: string;
  sourceType: SourceType;
  label: string;
  storeId: string | null;
  storeName: string | null;
  createdByName: string | null;
  createdAt: string;
};

type Raw = Record<string, unknown>;
const isRaw = (value: unknown): value is Raw => typeof value === "object" && value !== null && !Array.isArray(value);
const isOneOf = <T extends string>(list: readonly T[], value: unknown): value is T => typeof value === "string" && (list as readonly string[]).includes(value);
const WON = /^[0-9]{1,8}$/;
const isWon = (value: unknown): value is Won => typeof value === "string" && WON.test(value);
const isTime = (value: unknown): value is string => typeof value === "string" && value.length <= 40 && !Number.isNaN(Date.parse(value));
const optTime = (value: unknown): value is string | null | undefined => value === null || value === undefined || isTime(value);
const optUuid = (value: unknown): value is string | null | undefined => value === null || value === undefined || isUuid(value);
const optStr = (value: unknown): value is string | null | undefined => value === null || value === undefined || typeof value === "string";
const isCount = (value: unknown, max: number): value is number => typeof value === "number" && Number.isInteger(value) && value >= 1 && value <= max;
const optCount = (value: unknown, max: number) => value === null || value === undefined || isCount(value, max);

function parseConditions(raw: unknown): PriceConditions | null {
  if (!isRaw(raw)) return null;
  const out: PriceConditions = {};
  for (const [key, value] of Object.entries(raw)) {
    if ((key === "description" || key === "card_issuer") && typeof value === "string") out[key] = value;
    else if ((key === "bundle_quantity" || key === "purchase_limit") && isCount(value, COUNT_MAX)) out[key] = value;
    else return null;
  }
  return out;
}

export function parsePriceRecord(raw: unknown): PriceRecord | null {
  if (!isRaw(raw)) return null;
  const r = raw;
  if (![r.id, r.store_id, r.store_product_id, r.product_id, r.source_id].every(isUuid)) return null;
  if (typeof r.store_name !== "string" || typeof r.product_name !== "string" || typeof r.source_label !== "string") return null;
  if (!isOneOf(PRICE_TYPES, r.price_type) || !isOneOf(SOURCE_TYPES, r.source_type) || !isOneOf(PRICE_STATES, r.state)) return null;
  if (!isWon(r.sale_price) || !(r.regular_price === null || r.regular_price === undefined || isWon(r.regular_price))) return null;
  if (!optUuid(r.promotion_id) || !optStr(r.promotion_title) || !optUuid(r.supersedes_id)) return null;
  if (!optCount(r.buy_count, COUNT_MAX) || !optCount(r.free_count, COUNT_MAX)) return null;
  if (typeof r.quantity !== "string" || !QUANTITY_PATTERN.test(r.quantity) || !isOneOf(QUANTITY_UNITS, r.quantity_unit)) return null;
  if (!isCount(r.pack_count, PACK_MAX)) return null;
  if (!isTime(r.observed_at) || !isTime(r.published_at) || !optTime(r.valid_from) || !optTime(r.valid_until)) return null;
  if (!optTime(r.superseded_at) || !optTime(r.revoked_at) || !optStr(r.revoke_reason) || !optStr(r.created_by_name)) return null;
  const conditions = parseConditions(r.conditions ?? {});
  if (!conditions) return null;
  return {
    id: r.id as string,
    storeId: r.store_id as string,
    storeName: r.store_name,
    storeProductId: r.store_product_id as string,
    productId: r.product_id as string,
    productName: r.product_name,
    priceType: r.price_type,
    salePrice: r.sale_price,
    regularPrice: (r.regular_price as Won | null | undefined) ?? null,
    promotionId: r.promotion_id ?? null,
    promotionTitle: r.promotion_title ?? null,
    sourceId: r.source_id as string,
    sourceType: r.source_type,
    sourceLabel: r.source_label,
    buyCount: (r.buy_count as number | null | undefined) ?? null,
    freeCount: (r.free_count as number | null | undefined) ?? null,
    conditions,
    quantity: r.quantity,
    quantityUnit: r.quantity_unit,
    packCount: r.pack_count,
    observedAt: r.observed_at,
    validFrom: r.valid_from ?? null,
    validUntil: r.valid_until ?? null,
    publishedAt: r.published_at,
    supersedesId: r.supersedes_id ?? null,
    supersededAt: r.superseded_at ?? null,
    revokedAt: r.revoked_at ?? null,
    revokeReason: r.revoke_reason ?? null,
    createdByName: r.created_by_name ?? null,
    state: r.state,
  };
}

function parseList<T>(raw: unknown, parse: (entry: unknown) => T | null): T[] | null {
  if (!Array.isArray(raw)) return null;
  const out: T[] = [];
  for (const entry of raw) {
    const parsed = parse(entry);
    if (!parsed) return null;
    out.push(parsed);
  }
  return out;
}

/** 상세: 기록 필드 + chain(같은 정정 체인 전체, 오래된 순, 목록 항목과 같은 형식). */
export function parsePriceDetail(raw: unknown): PriceDetail | null {
  if (!isRaw(raw)) return null;
  const record = parsePriceRecord(raw);
  const chain = parseList(raw.chain, parsePriceRecord);
  if (!record || !chain) return null;
  return { record, chain };
}

export function parsePromotion(raw: unknown): Promotion | null {
  if (!isRaw(raw)) return null;
  const r = raw;
  if (!isUuid(r.id) || !isUuid(r.store_id) || !isUuid(r.source_id)) return null;
  if (typeof r.store_name !== "string" || typeof r.source_label !== "string" || !isOneOf(SOURCE_TYPES, r.source_type)) return null;
  if (typeof r.title !== "string" || !optStr(r.description) || typeof r.active !== "boolean") return null;
  if (!optTime(r.valid_from) || !optTime(r.valid_until) || !isTime(r.created_at) || !isTime(r.updated_at)) return null;
  if (typeof r.current_price_count !== "number" || !Number.isInteger(r.current_price_count) || r.current_price_count < 0) return null;
  if (!optUuid(r.replaces_id) || !optUuid(r.replaced_by_id)) return null;
  return {
    id: r.id,
    storeId: r.store_id,
    storeName: r.store_name,
    sourceId: r.source_id,
    sourceType: r.source_type,
    sourceLabel: r.source_label,
    title: r.title,
    description: r.description ?? null,
    validFrom: r.valid_from ?? null,
    validUntil: r.valid_until ?? null,
    active: r.active,
    currentPriceCount: r.current_price_count,
    replacesId: r.replaces_id ?? null,
    replacedById: r.replaced_by_id ?? null,
    createdAt: r.created_at,
    updatedAt: r.updated_at,
  };
}

export function parsePriceSource(raw: unknown): PriceSource | null {
  if (!isRaw(raw)) return null;
  const r = raw;
  if (!isUuid(r.id) || !isOneOf(SOURCE_TYPES, r.source_type) || typeof r.label !== "string") return null;
  if (!optUuid(r.store_id) || !optStr(r.store_name) || !optStr(r.created_by_name) || !isTime(r.created_at)) return null;
  return {
    id: r.id,
    sourceType: r.source_type,
    label: r.label,
    storeId: r.store_id ?? null,
    storeName: r.store_name ?? null,
    createdByName: r.created_by_name ?? null,
    createdAt: r.created_at,
  };
}

/** 기간 확정 응답 {promotion, corrected_count}. */
export function parseConfirmPeriod(raw: unknown): { promotion: Promotion; correctedCount: number } | null {
  if (!isRaw(raw)) return null;
  const promotion = parsePromotion(raw.promotion);
  const count = raw.corrected_count;
  if (!promotion || typeof count !== "number" || !Number.isInteger(count) || count < 0) return null;
  return { promotion, correctedCount: count };
}

export function parsePage<T>(raw: unknown, parse: (entry: unknown) => T | null): Page<T> | null {
  if (!isRaw(raw)) return null;
  const nextCursor = raw.next_cursor;
  if (nextCursor !== null && !isValidCursor(nextCursor)) return null;
  const items = parseList(raw.items, parse);
  return items ? { items, nextCursor: nextCursor ?? null } : null;
}

// ───────────────────────────── 표시 ─────────────────────────────

/** 조건 요약: "OO멤버십 · OO카드 · 3개 묶음 · 1인 2개 한도". 없으면 null. */
export function formatConditions(record: Pick<PriceRecord, "priceType" | "conditions" | "buyCount" | "freeCount">): string | null {
  const parts: string[] = [];
  if (record.priceType === "MULTIBUY" && record.buyCount && record.freeCount) parts.push(`${record.buyCount}+${record.freeCount}`);
  const { description, card_issuer: cardIssuer, bundle_quantity: bundle, purchase_limit: limit } = record.conditions;
  if (description) parts.push(description);
  if (cardIssuer) parts.push(cardIssuer);
  if (bundle) parts.push(`${bundle}개 묶음`);
  if (limit) parts.push(`1회 ${limit}개 한도`);
  return parts.length ? parts.join(" · ") : null;
}

// ───────────────────────────── 입력 검증 ─────────────────────────────

export const PRICE_MESSAGES = {
  storeRequired: "마트를 골라 주세요.",
  storeProductRequired: "상품을 골라 주세요.",
  typeRequired: "가격 유형을 골라 주세요.",
  saleRequired: "판매가를 입력해 주세요.",
  wonFormat: "숫자로 입력해 주세요. 쉼표(,)는 넣어도 돼요.",
  wonZero: "0원은 입력할 수 없어요.",
  wonTooLarge: "99,999,999원 이하로 입력해 주세요.",
  promotionRequired: "행사를 골라 주세요. 없으면 행사 관리에서 먼저 등록해 주세요.",
  sourceRequired: "출처를 골라 주세요. 없으면 새 출처를 만들어 주세요.",
  buyCount: `사는 개수를 1~${COUNT_MAX} 사이로 입력해 주세요.`,
  freeCount: `더 주는 개수를 1~${COUNT_MAX} 사이로 입력해 주세요.`,
  bundle: `묶음 수량을 2~${COUNT_MAX} 사이로 입력해 주세요.`,
  purchaseLimit: `1회 구매 한도는 1~${COUNT_MAX} 사이로 입력하거나 비워 두세요.`,
  descriptionRequired: "조건을 입력해 주세요. 예: OO멤버십, OO카드 결제",
  descriptionTooLong: `조건은 ${DESCRIPTION_MAX}자 이하로 입력해 주세요.`,
  cardIssuerTooLong: `카드사는 ${CARD_ISSUER_MAX}자 이하로 입력해 주세요.`,
  observedRequired: "확인한 날짜와 시각을 입력해 주세요.",
  dateFormat: "날짜를 확인해 주세요.",
  quantityFormat: "용량은 0보다 큰 숫자로, 소수점 아래 3자리까지 입력해 주세요.",
  unitRequired: "단위를 골라 주세요.",
  packCount: `입수는 1~${PACK_MAX} 사이로 입력해 주세요.`,
  invisibleChars: "보이지 않는 문자(제어 문자·폭 없는 공백 등)는 쓸 수 없어요. 지우고 다시 입력해 주세요.",
  reasonRequired: "철회 사유를 입력해 주세요.",
  reasonTooLong: `철회 사유는 ${REASON_MAX}자 이하로 입력해 주세요.`,
  labelRequired: "출처 이름을 입력해 주세요. 예: 12월 2주 전단지",
  labelTooLong: `출처 이름은 ${LABEL_MAX}자 이하로 입력해 주세요.`,
  sourceTypeRequired: "출처 유형을 골라 주세요.",
  sourceStoreRequired: "전단지·영수증·가격표 출처는 마트가 필요해요.",
  titleRequired: "행사 이름을 입력해 주세요.",
  titleTooLong: `행사 이름은 ${PROMOTION_TITLE_MAX}자 이하로 입력해 주세요.`,
  promotionDescriptionTooLong: `설명은 ${PROMOTION_DESCRIPTION_MAX}자 이하로 입력해 주세요.`,
  periodBothRequired: "시작일과 마지막 날을 모두 입력해 주세요.",
  noChanges: "바뀐 내용이 없어요.",
} as const;

type Input = Record<string, unknown>;
function str(input: Input, key: string): string {
  const value = input[key];
  return typeof value === "string" ? value : "";
}
function done<T>(errors: FieldErrors, value: T): Validated<T> {
  return Object.keys(errors).length ? { ok: false, fieldErrors: errors } : { ok: true, value };
}
function text(raw: string, field: string, max: number, messages: { required?: string; tooLong: string }, errors: FieldErrors): string | null {
  const value = normalizeText(raw);
  if (!value) {
    if (messages.required) errors[field] = messages.required;
    return null;
  }
  if (hasInvisibleChars(value)) errors[field] = PRICE_MESSAGES.invisibleChars;
  else if (charLength(value) > max) errors[field] = messages.tooLong;
  return value;
}
function count(raw: string, field: string, min: number, max: number, message: string, errors: FieldErrors, required: boolean): number | null {
  const value = raw.trim();
  if (!value) {
    if (required) errors[field] = message;
    return null;
  }
  if (!/^[0-9]{1,3}$/.test(value) || Number(value) < min || Number(value) > max) {
    errors[field] = message;
    return null;
  }
  return Number(value);
}
function won(raw: string, field: string, required: boolean, errors: FieldErrors): Won | null {
  const cleaned = cleanWon(raw);
  if (cleaned.ok) return cleaned.value;
  if (cleaned.reason === "empty") {
    if (required) errors[field] = PRICE_MESSAGES.saleRequired;
    return null;
  }
  errors[field] = cleaned.reason === "zero" ? PRICE_MESSAGES.wonZero : cleaned.reason === "tooLarge" ? PRICE_MESSAGES.wonTooLarge : PRICE_MESSAGES.wonFormat;
  return null;
}

/** 원본 시각(RFC3339, 오프셋 필수). 정정에서 손대지 않은 값을 바이트 그대로 돌려보낼 때만 받는다. */
// 오프셋은 시 00~23·분 00~59만(API 규칙과 같게, 리뷰 1차 S2-R1)
const RFC3339_OFFSET = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/;
const isExactTime = (value: string) => RFC3339_OFFSET.test(value) && !Number.isNaN(Date.parse(value));

/**
 * 기간 날짜 입력 → KST 경계 시각. 비면 null. 시작 > 끝 판정은 API(422 valid_until range).
 * keepExact: 가격 정정에서 사용자가 기간을 건드리지 않았으면 폼이 원본 RFC3339 문자열을 넣어 보내고, 그 값은 그대로 둔다
 * (자정이 아닌 시각·초·소수초·한쪽만 있는 기간이 날짜로 바뀌거나 지워지지 않게, T08 리뷰 S1-2).
 */
function period(input: Input, errors: FieldErrors, both: boolean, keepExact = false): { valid_from: string | null; valid_until: string | null } {
  const side = (key: "valid_from" | "valid_until", toIso: (day: string) => string | null): string | null => {
    const raw = str(input, key).trim();
    if (!raw) {
      if (both) errors[key] = PRICE_MESSAGES.periodBothRequired;
      return null;
    }
    if (keepExact && isExactTime(raw)) return raw;
    if (!isValidDate(raw)) {
      errors[key] = PRICE_MESSAGES.dateFormat;
      return null;
    }
    return toIso(raw);
  };
  return { valid_from: side("valid_from", kstStartOf), valid_until: side("valid_until", kstEndAfterLastDay) };
}

export type PriceBody = {
  store_product_id?: string;
  price_type: PriceType;
  sale_price: Won;
  regular_price: Won | null;
  promotion_id: string | null;
  source_id: string;
  buy_count?: number;
  free_count?: number;
  conditions: PriceConditions;
  observed_at: string;
  valid_from?: string | null;
  valid_until?: string | null;
  quantity?: string;
  quantity_unit?: QuantityUnit;
  pack_count?: number;
  idempotency_key: string;
};

/**
 * 가격 입력(생성·정정 공용). input은 폼 input 값 그대로(문자열). 형식만 확인한다.
 * - mode "create"면 store_product_id 필수, "correct"면 보내지 않는다(원본과 같은 매핑)
 * - needsQuantity: 상품 규격이 없는 신선 상품이면 용량·단위·입수를 보낸다(규격 있는 상품은 서버가 복사)
 * - PROMOTION은 기간을 보내지 않는다(서버가 행사 기간을 복사, 계약 D)
 */
export function validatePriceInput(input: Input, options: { mode: "create" | "correct"; needsQuantity: boolean }): Validated<PriceBody> {
  const errors: FieldErrors = {};
  const storeProductId = str(input, "store_product_id");
  if (options.mode === "create" && !isUuid(storeProductId)) errors.store_product_id = PRICE_MESSAGES.storeProductRequired;

  const typeRaw = str(input, "price_type");
  if (!isOneOf(PRICE_TYPES, typeRaw)) {
    errors.price_type = PRICE_MESSAGES.typeRequired;
    return { ok: false, fieldErrors: errors };
  }
  const type = typeRaw;
  const fields = fieldsFor(type);

  const sale = won(str(input, "sale_price"), "sale_price", true, errors);
  const regular = won(str(input, "regular_price"), "regular_price", false, errors);

  const promotionId = str(input, "promotion_id");
  if (fields.promotion && !isUuid(promotionId)) errors.promotion_id = PRICE_MESSAGES.promotionRequired;
  const sourceId = str(input, "source_id");
  if (!isUuid(sourceId)) errors.source_id = PRICE_MESSAGES.sourceRequired;

  const buyCount = fields.buyFree ? count(str(input, "buy_count"), "buy_count", 1, COUNT_MAX, PRICE_MESSAGES.buyCount, errors, true) : null;
  const freeCount = fields.buyFree ? count(str(input, "free_count"), "free_count", 1, COUNT_MAX, PRICE_MESSAGES.freeCount, errors, true) : null;

  const conditions: PriceConditions = {};
  if (fields.description !== "none") {
    const description = text(
      str(input, "description"),
      "description",
      DESCRIPTION_MAX,
      { required: fields.description === "required" ? PRICE_MESSAGES.descriptionRequired : undefined, tooLong: PRICE_MESSAGES.descriptionTooLong },
      errors,
    );
    if (description) conditions.description = description;
  }
  if (fields.cardIssuer) {
    const issuer = text(str(input, "card_issuer"), "card_issuer", CARD_ISSUER_MAX, { tooLong: PRICE_MESSAGES.cardIssuerTooLong }, errors);
    if (issuer) conditions.card_issuer = issuer;
  }
  if (fields.bundle) {
    const bundle = count(str(input, "bundle_quantity"), "bundle_quantity", 2, COUNT_MAX, PRICE_MESSAGES.bundle, errors, true);
    if (bundle !== null) conditions.bundle_quantity = bundle;
  }
  const limit = count(str(input, "purchase_limit"), "purchase_limit", 1, COUNT_MAX, PRICE_MESSAGES.purchaseLimit, errors, false);
  if (limit !== null) conditions.purchase_limit = limit;

  const observedRaw = str(input, "observed_at").trim();
  // 정정에서 손대지 않은 관측 시각은 원본(RFC3339) 그대로 보낸다(초 단위까지 같아야 no_change, 계약 보완 2)
  const observedAt = observedRaw ? (isExactTime(observedRaw) ? observedRaw : kstLocalToOffset(observedRaw)) : null;
  if (!observedRaw) errors.observed_at = PRICE_MESSAGES.observedRequired;
  else if (!observedAt) errors.observed_at = PRICE_MESSAGES.dateFormat;

  const range = fields.period ? period(input, errors, false, options.mode === "correct") : null;

  let spec: Pick<PriceBody, "quantity" | "quantity_unit" | "pack_count"> = {};
  if (options.needsQuantity) {
    const quantity = str(input, "quantity").trim();
    const unit = str(input, "quantity_unit");
    if (!QUANTITY_PATTERN.test(quantity) || !/[1-9]/.test(quantity)) errors.quantity = PRICE_MESSAGES.quantityFormat;
    if (!isOneOf(QUANTITY_UNITS, unit)) errors.quantity_unit = PRICE_MESSAGES.unitRequired;
    const packRaw = str(input, "pack_count").trim();
    const pack = packRaw ? count(packRaw, "pack_count", 1, PACK_MAX, PRICE_MESSAGES.packCount, errors, true) : 1;
    if (isOneOf(QUANTITY_UNITS, unit) && pack !== null) spec = { quantity, quantity_unit: unit, pack_count: pack };
  }

  const key = str(input, "idempotency_key");
  if (!IDEMPOTENCY_KEY_PATTERN.test(key)) errors._form = "요청을 처리할 수 없어요. 화면을 새로 고친 뒤 다시 시도해 주세요.";

  return done(errors, {
    ...(options.mode === "create" ? { store_product_id: storeProductId } : {}),
    price_type: type,
    sale_price: sale ?? "",
    regular_price: regular,
    promotion_id: fields.promotion ? promotionId : null,
    source_id: sourceId,
    ...(fields.buyFree ? { buy_count: buyCount ?? 0, free_count: freeCount ?? 0 } : {}),
    conditions,
    observed_at: observedAt ?? "",
    ...(range ? range : {}),
    ...spec,
    idempotency_key: key,
  });
}

export type SummaryRow = { label: string; value: string };

/**
 * 확인 단계 요약. 검증이 끝난 **실제 제출 본문**에서 만든다(T08 리뷰 S2-3): 화면 입력값이 아니라 보낼 값만 보여 준다.
 * 행사가의 기간은 서버가 행사에서 복사하므로 고른 행사의 기간을 보여 준다.
 */
export function priceSummary(
  body: PriceBody,
  context: { promotion?: Pick<Promotion, "title" | "validFrom" | "validUntil"> | null; source?: Pick<PriceSource, "sourceType" | "label"> | null },
): SummaryRow[] {
  const won = (value: Won) => {
    const formatted = formatWon(value);
    return formatted === null ? "확인 불가" : `${formatted}원`;
  };
  const c = body.conditions;
  const labels = priceLabels(body.price_type, body.buy_count ? String(body.buy_count) : undefined, c.bundle_quantity ? String(c.bundle_quantity) : undefined);
  const rows: SummaryRow[] = [];
  const multibuy = body.buy_count && body.free_count ? ` ${body.buy_count}+${body.free_count}` : "";
  rows.push({ label: "유형", value: `${PRICE_TYPE_LABELS[body.price_type]}${multibuy}` });
  if (c.bundle_quantity) rows.push({ label: "묶음 수량", value: `${c.bundle_quantity}개` });
  rows.push({ label: labels.sale, value: won(body.sale_price) });
  rows.push({ label: labels.regular, value: body.regular_price ? won(body.regular_price) : "모름" });
  if (c.description) rows.push({ label: "조건", value: c.description });
  if (c.card_issuer) rows.push({ label: "카드사", value: c.card_issuer });
  if (c.purchase_limit) rows.push({ label: "1회 구매 한도", value: `${c.purchase_limit}개` });
  if (body.price_type === "PROMOTION") {
    const promotion = context.promotion;
    rows.push({ label: "기간", value: promotion ? `${promotion.title} · ${formatPeriod(promotion.validFrom, promotion.validUntil)}` : "행사 기간" });
  } else {
    const from = body.valid_from ?? null;
    const until = body.valid_until ?? null;
    rows.push({ label: "기간", value: from || until ? formatPeriod(from, until) : "정하지 않음" });
  }
  if (body.quantity && body.quantity_unit) {
    rows.push({ label: "규격", value: formatSpec({ quantity: body.quantity, quantityUnit: body.quantity_unit, packCount: body.pack_count ?? 1 }) ?? "확인 불가" });
  }
  rows.push({ label: "출처", value: context.source ? `${SOURCE_TYPE_LABELS[context.source.sourceType]} · ${context.source.label}` : "—" });
  rows.push({ label: "확인 시각", value: formatKstDateTime(body.observed_at) ?? body.observed_at });
  return rows;
}

export function validateRevoke(input: Input): Validated<{ reason: string }> {
  const errors: FieldErrors = {};
  const reason = text(str(input, "reason"), "reason", REASON_MAX, { required: PRICE_MESSAGES.reasonRequired, tooLong: PRICE_MESSAGES.reasonTooLong }, errors);
  return done(errors, { reason: reason ?? "" });
}

export type SourceBody = { source_type: SourceType; label: string; store_id: string | null };

export function validateSourceCreate(input: Input): Validated<SourceBody> {
  const errors: FieldErrors = {};
  const type = str(input, "source_type");
  if (!isOneOf(CREATABLE_SOURCE_TYPES, type)) errors.source_type = PRICE_MESSAGES.sourceTypeRequired;
  const label = text(str(input, "label"), "label", LABEL_MAX, { required: PRICE_MESSAGES.labelRequired, tooLong: PRICE_MESSAGES.labelTooLong }, errors);
  const storeId = str(input, "store_id");
  const shared = input.shared === "true";
  if (isOneOf(STORE_REQUIRED_SOURCE_TYPES, type) && (shared || !isUuid(storeId))) errors.store_id = PRICE_MESSAGES.sourceStoreRequired;
  return done(errors, { source_type: type as SourceType, label: label ?? "", store_id: !shared && isUuid(storeId) ? storeId : null });
}

export type PromotionCreateBody = {
  store_id: string;
  source_id: string;
  title: string;
  description: string | null;
  valid_from: string | null;
  valid_until: string | null;
};

/** 행사 등록. period_unknown === "true"면 기간 둘 다 null(기간 모름). 한쪽만 입력도 허용(계약 보완 1). */
export function validatePromotionCreate(input: Input): Validated<PromotionCreateBody> {
  const errors: FieldErrors = {};
  const storeId = str(input, "store_id");
  if (!isUuid(storeId)) errors.store_id = PRICE_MESSAGES.storeRequired;
  const sourceId = str(input, "source_id");
  if (!isUuid(sourceId)) errors.source_id = PRICE_MESSAGES.sourceRequired;
  const title = text(str(input, "title"), "title", PROMOTION_TITLE_MAX, { required: PRICE_MESSAGES.titleRequired, tooLong: PRICE_MESSAGES.titleTooLong }, errors);
  const description = text(str(input, "description"), "description", PROMOTION_DESCRIPTION_MAX, { tooLong: PRICE_MESSAGES.promotionDescriptionTooLong }, errors);
  const unknown = input.period_unknown === "true";
  const range = unknown ? { valid_from: null, valid_until: null } : period(input, errors, false);
  return done(errors, { store_id: storeId, source_id: sourceId, title: title ?? "", description, ...range });
}

export type PromotionPatch = { title?: string; description?: string | null; active?: boolean };

export function validatePromotionPatch(input: unknown): Validated<PromotionPatch> {
  const invalid: Validated<PromotionPatch> = { ok: false, fieldErrors: { _form: FORM_MESSAGES.validation } };
  if (!isRaw(input)) return invalid;
  const errors: FieldErrors = {};
  const body: PromotionPatch = {};
  for (const [key, value] of Object.entries(input)) {
    if (key === "title" && typeof value === "string") {
      body.title = text(value, "title", PROMOTION_TITLE_MAX, { required: PRICE_MESSAGES.titleRequired, tooLong: PRICE_MESSAGES.titleTooLong }, errors) ?? "";
    } else if (key === "description" && (typeof value === "string" || value === null)) {
      body.description = value === null ? null : text(value, "description", PROMOTION_DESCRIPTION_MAX, { tooLong: PRICE_MESSAGES.promotionDescriptionTooLong }, errors);
    } else if (key === "active" && typeof value === "boolean") {
      body.active = value;
    } else {
      return invalid;
    }
  }
  if (Object.keys(errors).length) return { ok: false, fieldErrors: errors };
  if (Object.keys(body).length === 0) return { ok: false, fieldErrors: { _form: PRICE_MESSAGES.noChanges } };
  return { ok: true, value: body };
}

export function validateConfirmPeriod(input: Input): Validated<{ valid_from: string; valid_until: string; idempotency_key: string }> {
  const errors: FieldErrors = {};
  const range = period(input, errors, true);
  const key = str(input, "idempotency_key");
  if (!IDEMPOTENCY_KEY_PATTERN.test(key)) errors._form = "요청을 처리할 수 없어요. 화면을 새로 고친 뒤 다시 시도해 주세요.";
  return done(errors, { valid_from: range.valid_from ?? "", valid_until: range.valid_until ?? "", idempotency_key: key });
}

// ───────────────────────────── 오류 매핑 ─────────────────────────────

type Failed = Extract<AdminApiResult, { ok: false }>;

export type PriceFailure = FormFailure & {
  /** 409 duplicate_price: 같은 날 같은 내용의 현재 기록 */
  existingPriceId?: string;
  /** 409 superseded: 최신 정정본 */
  latestPriceId?: string;
  /** 409 idempotency_mismatch: 다음 제출은 새 키로 */
  renewKey?: boolean;
  /** 409 already_confirmed: 이미 기간 확정으로 만든 새 행사 */
  newPromotionId?: string;
  /** 422 inactive(기간 확정): 실효 비활성 매핑의 가격들 */
  inactivePriceIds?: string[];
};

export const PRICE_CONFLICT = {
  duplicate: "같은 날 같은 내용의 가격이 이미 있어요(출처가 달라도 같은 관측으로 봐요).",
  retry: "다른 요청과 겹쳐 저장하지 못했어요. 잠시 후 다시 시도해 주세요.",
  mismatch: "이 제출은 이미 다른 내용으로 처리됐어요. 내용을 다시 확인한 뒤 등록하면 새 요청으로 보내요.",
  noChange: "원본과 바뀐 내용이 없어요. 고칠 값을 바꿔 주세요.",
  revoked: "철회된 가격은 정정할 수 없어요. 다시 올리려면 새 가격으로 등록해 주세요.",
  superseded: "이미 정정된 가격이에요. 최신 정정본에서 다시 해 주세요.",
  alreadyRevoked: "이미 철회된 가격이에요.",
  alreadyConfirmed: "이미 기간을 확정한 행사예요.",
} as const;

const PRICE_VALIDATION: FieldErrors = {
  store_product_id: "이 상품에는 지금 가격을 입력할 수 없어요. 마트별 상품·상품·상품군·카테고리·마트·지역 중 비활성이 있는지 확인해 주세요.",
  price_type: "가격 유형을 확인해 주세요.",
  sale_price: "판매가를 확인해 주세요. 0원보다 크고 99,999,999원 이하여야 해요.",
  regular_price: "정상가를 확인해 주세요. 판매가 이상, 99,999,999원 이하여야 해요. 모르면 비워 두세요.",
  promotion_id: "행사를 확인해 주세요. 같은 마트의 활성 행사만 고를 수 있어요.",
  source_id: "출처를 확인해 주세요. 이 마트의 출처나 공유 출처만 고를 수 있어요.",
  buy_count: PRICE_MESSAGES.buyCount,
  free_count: PRICE_MESSAGES.freeCount,
  description: "조건을 확인해 주세요.",
  card_issuer: PRICE_MESSAGES.cardIssuerTooLong,
  bundle_quantity: PRICE_MESSAGES.bundle,
  purchase_limit: PRICE_MESSAGES.purchaseLimit,
  conditions: "조건을 확인해 주세요. 이 유형에 쓸 수 없는 조건이 있어요.",
  observed_at: "확인 시각을 확인해 주세요. 미래이거나 2020년 이전 시각은 입력할 수 없어요.",
  valid_from: "시작일을 확인해 주세요.",
  valid_until: "마지막 날은 시작일과 같거나 뒤여야 해요.",
  quantity: "가격 규격이 상품 규격과 달라요. 다른 규격이면 다른 상품이에요 — 상품을 따로 등록해 주세요.",
  quantity_unit: "단위를 확인해 주세요. 상품 기준 단위(g·mL·개)와 같은 계열이어야 해요.",
  pack_count: PRICE_MESSAGES.packCount,
  idempotency_key: PRICE_CONFLICT.mismatch,
};

export const PROMOTION_ACTIVE_RANGE = "기간이 허용 범위(2000~2100년)를 벗어난 행사는 다시 활성화할 수 없어요. 새 행사로 등록해 주세요.";

/** 422 source_store_mismatch(T04 출처-마트 일치 제약, 계약 보완 3) */
export const SOURCE_STORE_MISMATCH = "이 마트의 출처나 공유 출처만 쓸 수 있어요.";

/** 422 type별 문구(contract.md 5.3 오류 표). 필드 공통 문구보다 먼저 쓴다. 모르는 type이면 undefined → 필드 공통 문구. */
export function messageByType(field: string, type: string): string | undefined {
  switch (type) {
    case "inactive":
      return INACTIVE_BY_FIELD[field];
    case "source_store_mismatch":
      return SOURCE_STORE_MISMATCH;
    case "missing":
      return MISSING_BY_FIELD[field];
    case "not_allowed":
      return "이 가격 유형에는 쓸 수 없는 값이에요. 비워 주세요.";
    case "other_store":
      return "같은 마트의 행사만 고를 수 있어요.";
    case "range":
      if (field === "observed_at") return "2020년 1월 1일 이후, 지금까지의 시각만 입력할 수 있어요.";
      if (field === "valid_from") return "시작일을 확인해 주세요. 2000~2100년 사이 날짜만 쓸 수 있어요.";
      if (field === "valid_until") return "마지막 날을 확인해 주세요. 시작일과 같거나 뒤, 2100년 이전이어야 해요.";
      return undefined;
    case "timestamp_format":
      // 시각 필드 형식(문자열 RFC3339 + 오프셋). 웹은 이 형식으로만 보내므로 요청이 바뀌었거나 원본 값이 이상할 때만 온다
      if (field === "observed_at") return "확인한 시각 형식이 맞지 않아요. 날짜와 시각을 다시 골라 주세요.";
      if (field === "valid_from") return "시작일 형식이 맞지 않아요. 날짜를 다시 골라 주세요.";
      if (field === "valid_until") return "마지막 날 형식이 맞지 않아요. 날짜를 다시 골라 주세요.";
      return undefined;
    case "future":
      return "미래 시각은 입력할 수 없어요. 확인한 시각을 넣어 주세요.";
    case "below_sale":
      return "정상가는 판매가와 같거나 커야 해요.";
    case "promotion_period":
      return "행사가의 기간은 고른 행사의 기간을 따라요.";
    case "spec_mismatch":
      return PRICE_VALIDATION.quantity;
    case "incompatible_unit":
      return "상품 기준 단위와 맞지 않아요. g·kg, mL·L, 개 중 같은 계열이나 단·망·팩을 골라 주세요.";
    default:
      return undefined;
  }
}

const MISSING_BY_FIELD: FieldErrors = {
  promotion_id: "행사를 찾을 수 없어요. 다시 골라 주세요.",
  source_id: "출처를 찾을 수 없어요. 다시 골라 주세요.",
  store_id: PRICE_MESSAGES.sourceStoreRequired,
  description: PRICE_MESSAGES.descriptionRequired,
  bundle_quantity: PRICE_MESSAGES.bundle,
  buy_count: PRICE_MESSAGES.buyCount,
  free_count: PRICE_MESSAGES.freeCount,
  quantity: PRICE_MESSAGES.quantityFormat,
  quantity_unit: PRICE_MESSAGES.unitRequired,
};

/** ["path","id"] 등 필드가 아닌 위치의 422(폼 위 문구). */
const PATH_422: Record<string, string> = {
  inactive: "이 가격의 마트별 상품(또는 상품·마트·지역)이 비활성이라 정정할 수 없어요. 철회는 할 수 있어요.",
  has_period: "이미 기간이 있는 행사예요. 기간 확정은 기간 모름 행사만 할 수 있어요 — 새 행사로 등록해 주세요.",
  replaced: "기간 확정으로 대체된 행사는 다시 활성화할 수 없어요. 새 행사를 확인해 주세요.",
};

const INACTIVE_BY_FIELD: FieldErrors = {
  store_product_id: PRICE_VALIDATION.store_product_id,
  promotion_id: "비활성 행사예요. 활성 행사를 골라 주세요.",
  source_id: "출처의 마트가 비활성이에요. 다른 출처를 골라 주세요.",
  store_id: "비활성 마트예요(마트나 지역이 비활성). 다른 마트를 골라 주세요.",
};

/** 오류 위치 → 폼 필드. ["body","conditions","description"]은 description처럼 조건 키로. */
function priceField(detail: ApiErrorDetail): string | null {
  if (detail.loc[0] !== "body") return null;
  const [, first, second] = detail.loc;
  if (first === "conditions" && typeof second === "string") return second in PRICE_VALIDATION ? second : "conditions";
  return typeof first === "string" ? first : null;
}

/** 가격 생성·정정·철회 공통 매핑. 409는 type으로, 422는 필드·type으로 문구를 고른다. */
export function mapPriceFailure(result: Failed): PriceFailure {
  const details = result.error?.details ?? [];
  if (result.status === 409) {
    const first = details[0];
    switch (first?.type) {
      case "duplicate_price":
        return { kind: "conflict", formError: null, fieldErrors: { sale_price: PRICE_CONFLICT.duplicate }, existingPriceId: first.existingPriceId };
      case "retry":
        return { kind: "conflict", formError: PRICE_CONFLICT.retry, fieldErrors: {} };
      case "idempotency_mismatch":
        return { kind: "conflict", formError: PRICE_CONFLICT.mismatch, fieldErrors: {}, renewKey: true };
      case "no_change":
        return { kind: "conflict", formError: PRICE_CONFLICT.noChange, fieldErrors: {} };
      case "revoked":
        return { kind: "conflict", formError: PRICE_CONFLICT.revoked, fieldErrors: {} };
      case "superseded":
        return { kind: "conflict", formError: PRICE_CONFLICT.superseded, fieldErrors: {}, latestPriceId: first.latestPriceId };
      case "already_revoked":
        return { kind: "conflict", formError: PRICE_CONFLICT.alreadyRevoked, fieldErrors: {} };
      default:
        return { kind: "conflict", formError: FORM_MESSAGES.conflict, fieldErrors: {} };
    }
  }
  if (result.status === 422) {
    const pathDetail = details.find((detail) => detail.loc[0] === "path");
    if (pathDetail) return { kind: "validation", formError: PATH_422[pathDetail.type] ?? FORM_MESSAGES.validation, fieldErrors: {} };
    const fieldErrors: FieldErrors = {};
    for (const detail of details) {
      const field = priceField(detail);
      if (!field || fieldErrors[field]) continue;
      const message = messageByType(field, detail.type) ?? PRICE_VALIDATION[field];
      if (message) fieldErrors[field] = message;
    }
    const hasField = Object.keys(fieldErrors).length > 0;
    return { kind: "validation", formError: hasField ? null : FORM_MESSAGES.validation, fieldErrors };
  }
  return mapFailure(result, { conflict: {}, validation: {}, notFound: "가격 기록을 찾을 수 없어요. 목록을 새로 고친 뒤 다시 시도해 주세요." });
}

export function mapSourceFailure(result: Failed): FormFailure {
  return mapFailure(result, {
    conflict: {},
    validation: {
      source_type: PRICE_MESSAGES.sourceTypeRequired,
      label: PRICE_MESSAGES.labelRequired,
      store_id: PRICE_MESSAGES.sourceStoreRequired,
    },
    validationByType: messageByType,
  });
}

export function mapPromotionFailure(result: Failed): PriceFailure {
  const details = result.error?.details ?? [];
  const first = details[0];
  if (result.status === 409 && first?.type === "idempotency_mismatch") {
    return { kind: "conflict", formError: PRICE_CONFLICT.mismatch, fieldErrors: {}, renewKey: true };
  }
  if (result.status === 409 && first?.type === "already_confirmed") {
    return { kind: "conflict", formError: PRICE_CONFLICT.alreadyConfirmed, fieldErrors: {}, newPromotionId: first.newPromotionId };
  }
  if (result.status === 409 && first?.type === "retry") return { kind: "conflict", formError: PRICE_CONFLICT.retry, fieldErrors: {} };
  if (result.status === 422 && first?.type === "inactive" && first.loc.length === 1) {
    // 기간 확정 중 실효 비활성 매핑의 가격(계약 보완 2 Q3): 전체 롤백, 해당 가격 목록을 보여 준다
    const ids = first.priceIds ?? [];
    return {
      kind: "validation",
      formError: "비활성 마트별 상품에 연결된 가격이 있어 기간을 확정하지 못했어요. 매핑을 정리하거나 해당 가격을 철회한 뒤 다시 확정해 주세요.",
      fieldErrors: {},
      inactivePriceIds: ids,
    };
  }
  if (result.status === 422 && first) {
    // 기간 확정 대상 문제(["path","id"]: has_period·inactive)와 재활성화 거부(["body","active"] replaced)는 폼 위에
    if (first.loc[0] === "path") {
      const message = first.type === "inactive" ? "비활성 행사나 비활성 마트라 기간을 확정할 수 없어요." : (PATH_422[first.type] ?? FORM_MESSAGES.validation);
      return { kind: "validation", formError: message, fieldErrors: {} };
    }
    if (first.type === "replaced") return { kind: "validation", formError: PATH_422.replaced ?? "", fieldErrors: {} };
    // 기간이 허용 범위(2000~2100년) 밖인 비활성 행사를 다시 활성화(["body","active"] range)
    if (first.type === "range" && first.loc[0] === "body" && first.loc[1] === "active") {
      return { kind: "validation", formError: PROMOTION_ACTIVE_RANGE, fieldErrors: {} };
    }
  }
  return mapFailure(result, {
    conflict: {},
    validation: {
      store_id: INACTIVE_BY_FIELD.store_id ?? "",
      source_id: "출처를 확인해 주세요. 같은 마트의 출처나 공유 출처만 고를 수 있어요.",
      title: PRICE_MESSAGES.titleRequired,
      description: PRICE_MESSAGES.promotionDescriptionTooLong,
      valid_from: "시작일을 확인해 주세요.",
      valid_until: "마지막 날은 시작일과 같거나 뒤여야 해요.",
    },
    validationByType: messageByType,
    notFound: "행사를 찾을 수 없어요. 목록을 새로 고친 뒤 다시 시도해 주세요.",
  });
}
