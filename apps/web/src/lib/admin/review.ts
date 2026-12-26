/**
 * 검수·공개 화면(T16·T17, contract 5.7·5.8·5.10·5.12·5.13)의 순수 규칙. 필드 이름은 API 그대로(snake_case).
 * 승인 가능 여부의 최종 판정은 서버(approval_errors·409)다. 여기서는 화면이 미리 막고 안내할 뿐이다.
 */
import type { Schema } from "@ddooby-mart/api-client";

import type { ApiErrorBody } from "@/lib/admin/api";
import { isUuid } from "@/lib/admin/catalog";
import { isValidDate, kstEndAfterLastDay, kstLocalToOffset } from "@/lib/admin/kst";
import { cleanWon } from "@/lib/admin/prices";
import { QUANTITY_UNITS, formatSpec, type Product, type QuantityUnit } from "@/lib/admin/products";

export type Extraction = Schema<"Extraction">;
export type ReviewItem = Schema<"ExtractedItem">;
export type ReviewError = Schema<"ReviewError">;
export type ItemMatch = Schema<"ItemMatch">;
export type MatchCandidate = Schema<"MatchCandidate">;
export type ProductRef = Schema<"MatchedProduct">;
export type ItemPatch = Schema<"ItemUpdate">;
export type ItemField = ReviewItem["uncertain_fields"][number];
export type FailureReason = NonNullable<Extraction["failure_reason"]>;

const isRecord = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);

// ───────────────────────────── 응답 파싱(모양 확인) ─────────────────────────────

export function parseItem(raw: unknown): ReviewItem | null {
  if (!isRecord(raw) || !isUuid(raw.id) || !Number.isInteger(raw.item_no) || !Number.isInteger(raw.version)) return null;
  if (!["PENDING_REVIEW", "HELD", "REJECTED", "APPROVED"].includes(raw.status as string)) return null;
  if (![raw.evidence_images, raw.uncertain_fields, raw.review_errors, raw.approval_errors].every(Array.isArray)) return null;
  if (raw.price_id !== null && !isUuid(raw.price_id)) return null;
  if (raw.matched_product !== null && !(isRecord(raw.matched_product) && isUuid(raw.matched_product.id))) return null;
  return raw as unknown as ReviewItem;
}

function parseItems(raw: unknown): ReviewItem[] | null {
  if (!Array.isArray(raw)) return null;
  const items = raw.map(parseItem);
  return items.includes(null) ? null : (items as ReviewItem[]);
}

export function parseExtraction(raw: unknown): Extraction | null {
  if (!isRecord(raw) || !isUuid(raw.collection_id) || typeof raw.status !== "string") return null;
  if (!Number.isInteger(raw.attempts_used) || !Number.isInteger(raw.attempts_limit)) return null;
  if (raw.current_attempt_id !== null && !isUuid(raw.current_attempt_id)) return null;
  return parseItems(raw.items) ? (raw as unknown as Extraction) : null;
}

export function parseItemList(raw: unknown): ReviewItem[] | null {
  return isRecord(raw) ? parseItems(raw.items) : null;
}

export type MatchMap = Readonly<Record<string, ItemMatch>>;

/** 품목 id → 매칭 추천 */
export function parseMatches(raw: unknown): MatchMap | null {
  if (!isRecord(raw) || !Array.isArray(raw.items)) return null;
  const out: Record<string, ItemMatch> = {};
  for (const entry of raw.items) {
    if (!isRecord(entry) || !isUuid(entry.item_id) || !Number.isInteger(entry.item_version) || !Array.isArray(entry.candidates) || !Array.isArray(entry.hold_reasons)) return null;
    out[entry.item_id] = entry as unknown as ItemMatch;
  }
  return out;
}

// ───────────────────────────── 문구 ─────────────────────────────

export const FIELD_LABELS: Record<ItemField, string> = {
  product_name: "상품명 원문",
  brand: "브랜드",
  quantity: "용량",
  quantity_unit: "단위",
  pack_count: "입수",
  barcode: "바코드",
  price_type: "가격 유형",
  sale_price: "판매가(원)",
  regular_price: "정상가(원)",
  buy_count: "사는 개수(N)",
  free_count: "더 주는 개수(M)",
  bundle_quantity: "묶음 수량",
  condition_description: "조건",
};
export const ITEM_FIELDS = Object.keys(FIELD_LABELS) as ItemField[];

const OTHER_LABELS: Record<string, string> = {
  matched_product_id: "확정 상품",
  store_name: "마트 이름",
  observed_at: "관측 일시",
  promotion_start: "행사 시작",
  promotion_end: "행사 끝",
};

const ERROR_TEXT: Record<string, string> = {
  missing: "값이 필요해요",
  out_of_range: "허용 범위를 벗어났어요",
  below_sale: "판매가보다 낮아요. 근거 이미지와 비교해 주세요",
  not_allowed: "이 가격 유형에는 쓰지 않는 값이에요",
  unknown_unit: "알 수 없는 단위예요",
  invalid_format: "형식을 읽을 수 없어요",
  range: "끝이 시작보다 빨라요",
  future: "아직 오지 않은 시각이에요",
  value_error: "바코드 형식이 아니에요",
  invalid_check_digit: "바코드 검사 숫자가 맞지 않아요",
  restricted_barcode: "매장 안에서만 쓰는 번호예요",
  inactive: "없거나 비활성이에요. 상품과 이 마트의 판매 상태를 확인해 주세요",
  version_mismatch: "그 사이 다른 곳에서 바뀌었어요. 값을 다시 확인해 주세요",
  invalid_transition: "지금 상태에서는 할 수 없어요",
  item_not_found: "이 수집에서 찾을 수 없어요",
  published: "이미 공개했어요",
  spec_mismatch: "확정한 상품의 규격과 달라요. 되돌린 뒤 규격이나 상품을 고쳐 주세요",
  incompatible_unit: "이 상품의 기준 단위와 맞지 않아요",
  ea_pack: "단위가 개일 때는 입수를 1로 적어 주세요",
  duplicate_price: "같은 날 같은 가격이 있어요. 기존 기록과 중복이면 승인을 되돌린 뒤 반려해 주세요",
  duplicate_in_batch: "이번에 함께 공개하려는 품목끼리 중복돼요. 중복된 쪽만 승인을 되돌린 뒤 반려해 주세요",
  idempotency_mismatch: "다른 가격 기록이 같은 키를 사용 중이에요. 기존 기록을 확인해 주세요",
  open_item: "아직 검수하지 않았어요",
  unpublished_item: "승인했지만 공개하지 않았어요",
};
/** 같은 type이라도 칸에 따라 뜻이 다른 것 */
const FIELD_ERROR_TEXT: Record<string, string> = {
  "matched_product_id:missing": "확정할 상품을 골라 주세요",
  "promotion_title:inactive": "이 수집에서 만든 같은 이름·기간의 행사가 비활성이에요. 행사 관리에서 다시 활성화하거나 이름과 기간을 확인해 주세요",
  "observed_at:range": "2020년 1월 1일 이후로 입력해 주세요",
  "quantity:value_error": "소수 셋째 자리까지만 쓸 수 있어요",
  "condition_description:value_error": "저장할 수 없는 글자가 있거나 200자를 넘어요",
};

export function errorText({ field, type }: ReviewError): string {
  if (field === "matched_product_id" && type === "missing") return FIELD_ERROR_TEXT["matched_product_id:missing"]!;
  const label = FIELD_LABELS[field as ItemField] ?? OTHER_LABELS[field];
  const text = FIELD_ERROR_TEXT[`${field}:${type}`] ?? ERROR_TEXT[type] ?? "값을 확인해 주세요";
  return label ? `${label}: ${text}` : text;
}

export const DECISION_LABELS: Record<ItemMatch["decision"], string> = { PRESELECTED: "미리 선택", CANDIDATES: "후보 있음", HOLD: "매칭 보류", NO_MATCH: "매칭 없음" };
export const HOLD_REASON_LABELS: Record<ItemMatch["hold_reasons"][number], string> = {
  barcode_conflict: "바코드로 찾은 상품이 이름이나 규격과 맞지 않아요",
  spec_mismatch_only: "규격이 다른 후보뿐이에요",
  inactive_only: "비활성 상품만 일치해요",
};
export const BARCODE_EXCLUDED_LABELS: Record<NonNullable<ItemMatch["barcode_excluded"]>, string> = {
  barcode_invalid: "바코드 제외: 형식이나 검사 숫자 오류",
  barcode_restricted: "바코드 제외: 매장 안에서만 쓰는 번호",
};
export const SIGNAL_LABELS: Record<MatchCandidate["signals"][number], string> = { barcode: "바코드", store_label: "마트 라벨", name: "이름", alias: "별칭", partial: "이름 일부" };
export const SPEC_LABELS: Record<MatchCandidate["spec"], string> = { MATCH: "규격 일치", MISMATCH: "규격 불일치", UNKNOWN: "규격 미확인" };

export function productSpec(product: Pick<ProductRef, "quantity" | "quantity_unit" | "pack_count">): string {
  return formatSpec({ quantity: product.quantity, quantityUnit: product.quantity_unit as QuantityUnit | null, packCount: product.pack_count }) ?? "규격 확인 불가";
}

export function refOfCandidate({ product_id: id, name, brand, quantity, quantity_unit, pack_count, active }: MatchCandidate): ProductRef {
  return { id, name, brand, quantity, quantity_unit, pack_count, active };
}
export function refOfProduct(product: Product): ProductRef {
  return { id: product.id, name: product.name, brand: product.brand, quantity: product.quantity, quantity_unit: product.quantityUnit, pack_count: product.packCount, active: product.active };
}

// ───────────────────────────── 품목 상태·필터 ─────────────────────────────

/** 아직 결정하지 않은 품목(검수 대기·보류). 승인·반려한 품목은 되돌린 뒤에만 바뀐다. */
export const isOpen = (item: ReviewItem) => item.status === "PENDING_REVIEW" || item.status === "HELD";

/**
 * 이 품목의 추천. 품목과 추천은 따로 조회하므로 계산한 version이 지금 품목과 같을 때만 쓴다
 * (다르면 옛 값으로 고른 상품을 새 값에 확정하게 된다).
 */
export function matchOf(item: ReviewItem, matches: MatchMap | null): ItemMatch | undefined {
  const match = matches?.[item.id];
  return match?.item_version === item.version ? match : undefined;
}

/** 남은 매칭 판정. 상품을 확정했거나 승인·반려한 품목은 할 일이 없으므로 null. */
export function openDecision(item: ReviewItem, match: ItemMatch | undefined): ItemMatch["decision"] | null {
  return isOpen(item) && item.matched_product === null ? (match?.decision ?? null) : null;
}

export const REVIEW_FILTERS = ["all", "preselected", "candidates", "held", "no_match", "error"] as const;
export type ReviewFilter = (typeof REVIEW_FILTERS)[number];
export const FILTER_LABELS: Record<ReviewFilter, string> = { all: "전체", preselected: "미리 선택", candidates: "후보", held: "보류", no_match: "매칭 없음", error: "검수 오류" };

/** 필터는 겹칠 수 있다(보류이면서 검수 오류). '보류' = 매칭 판정 보류 또는 관리자가 보류한 품목. */
export function inFilter(filter: ReviewFilter, item: ReviewItem, match: ItemMatch | undefined): boolean {
  const decision = openDecision(item, match);
  switch (filter) {
    case "all":
      return true;
    case "preselected":
      return decision === "PRESELECTED";
    case "candidates":
      return decision === "CANDIDATES";
    case "held":
      return item.status === "HELD" || decision === "HOLD";
    case "no_match":
      return decision === "NO_MATCH";
    case "error":
      return isOpen(item) && item.review_errors.length > 0;
  }
}

export function reviewCounts(items: ReviewItem[]) {
  const count = (status: ReviewItem["status"]) => items.filter((item) => item.status === status).length;
  return { open: items.filter(isOpen).length, held: count("HELD"), rejected: count("REJECTED"), approved: items.filter(canPublish).length, published: items.filter(isPublished).length };
}

// ───────────────────────────── 승인 ─────────────────────────────

/** 승인할 때 함께 확정할 '미리 선택' 상품. 이미 확정한 상품이 있으면 null. */
export function preselectedId(item: ReviewItem, match: ItemMatch | undefined): string | null {
  return openDecision(item, match) === "PRESELECTED" ? (match?.preselected_product_id ?? null) : null;
}

/** 승인을 막는 이유. 미리 선택 상품이 있으면 '확정 상품 없음'은 승인 때 풀리므로 뺀다. */
export function approvalBlockers(item: ReviewItem, match: ItemMatch | undefined): ReviewError[] {
  if (preselectedId(item, match) === null) return item.approval_errors;
  return item.approval_errors.filter((error) => !(error.field === "matched_product_id" && error.type === "missing"));
}

export function canApprove(item: ReviewItem, match: ItemMatch | undefined, dirty: boolean): boolean {
  return isOpen(item) && !dirty && approvalBlockers(item, match).length === 0;
}

/** 승인하면 확정될 상품: 이미 확정한 상품 또는 '미리 선택'. */
export function approvalProductId(item: ReviewItem, match: ItemMatch | undefined): string | null {
  return item.matched_product?.id ?? preselectedId(item, match);
}

/** '모두 선택'이 고르는 품목. 보류했거나 AI가 확신하지 못한 품목은 관리자가 하나씩 보고 체크한다. */
export function canBulkSelect(item: ReviewItem, match: ItemMatch | undefined, dirty: boolean): boolean {
  return item.status === "PENDING_REVIEW" && item.uncertain_fields.length === 0 && canApprove(item, match, dirty);
}

export type ApproveRef = Schema<"ApproveItem">;
/** 품목 id → 체크할 때 본 version·상품. 승인은 이 값을 그대로 보낸다. */
export type Checks = Readonly<Record<string, ApproveRef>>;

export function withCheck(checks: Checks, item: ReviewItem, match: ItemMatch | undefined, on: boolean): Checks {
  const next = { ...checks };
  delete next[item.id];
  const productId = approvalProductId(item, match);
  if (on && productId !== null) next[item.id] = { item_id: item.id, version: item.version, product_id: productId };
  return next;
}

/** 품목·추천이 바뀐 뒤: version이나 상품이 체크할 때와 다르면 체크를 푼다(필터로 가려진 품목도). */
export function keepChecks(checks: Checks, items: ReviewItem[], matches: MatchMap | null): Checks {
  const same = items.filter((item) => {
    const check = checks[item.id];
    return check && check.version === item.version && check.product_id === approvalProductId(item, matchOf(item, matches));
  });
  return Object.fromEntries(same.map((item) => [item.id, checks[item.id]!]));
}

// ───────────────────────────── 공개·검수 완료 ─────────────────────────────

/** 가격 기록이 생긴 품목. 되돌릴 수 없고 가격 정정·철회로만 고친다(BR-008). */
export const isPublished = (item: ReviewItem) => item.price_id !== null;
export const canPublish = (item: ReviewItem) => item.status === "APPROVED" && !isPublished(item);

export type ItemRef = Schema<"ItemRef">;
export const refsOf = (items: ReviewItem[]): ItemRef[] => items.map((item) => ({ item_id: item.id, version: item.version }));

/** 공개 확인을 열 때 본 품목 중 그대로인 것만. 그 사이 바뀐 품목은 빠진다(다시 열어 확인한다). */
export function publishTargets(items: ReviewItem[], refs: ItemRef[]): ReviewItem[] {
  const seen = new Map(refs.map((ref) => [ref.item_id, ref.version]));
  return items.filter((item) => canPublish(item) && seen.get(item.id) === item.version);
}

export const needsPromotion = (items: ReviewItem[]) => items.some((item) => item.price_type === "PROMOTION");
/** 정상가는 기간이 없다 */
export const needsPeriod = (items: ReviewItem[]) => items.some((item) => item.price_type !== "REGULAR");
/** 서버 compare_spec의 UNKNOWN 중 상품 규격으로 공개되는 경우. */
export function specUnread(item: ReviewItem): boolean {
  const product = item.matched_product;
  if (!product || product.quantity === null) return false;
  if (item.quantity === null || item.quantity_unit === null || item.pack_count === null || product.quantity_unit === null) return true;
  const counted = ["bunch", "net", "pack"];
  return item.quantity_unit !== product.quantity_unit && (counted.includes(item.quantity_unit) || counted.includes(product.quantity_unit));
}

export function specWarning(item: ReviewItem): string {
  const unit = item.quantity_unit ?? "단위 미확인";
  const pack = item.pack_count === null ? "입수 미확인" : `입수 ${item.pack_count}`;
  return `${item.item_no}번 품목 ${item.quantity ?? "수량 미확인"} ${unit} (${pack}) → 상품 ${item.matched_product && productSpec(item.matched_product)}`;
}

export function publishWarnings(items: ReviewItem[], form: PublishForm, now: number): string[] {
  const warnings: string[] = [];
  const observed = kstLocalToOffset(form.observed_at);
  if (observed && now - Date.parse(observed) > 7 * 86400000) warnings.push("관측한 지 7일이 넘었어요. 연도와 날짜를 확인해 주세요.");
  const targets = items.filter((item) => item.price_type !== "REGULAR");
  if (targets.length && (form.starts_on || form.ends_on)) {
    const end = kstEndAfterLastDay(form.ends_on);
    if (end && Date.parse(end) <= now) warnings.push("이미 끝난 기간이에요. 마지막 날을 확인해 주세요.");
    warnings.push(`정상가를 제외한 ${targets.length}개 품목(회원가·카드가 등 포함)에 같은 기간이 적용돼요. 기간이 다르면 "이 품목 공개"로 나눠 주세요.`);
  }
  return warnings;
}

export type PublishForm = { observed_at: string; starts_on: string; ends_on: string; promotion_title: string };

/** 문서에서 읽은 값으로 미리 채운다. 날짜만 있으면 그날 00:00, 읽을 수 없으면 비워 둔다(오늘로 추측하지 않는다). */
export function publishFormOf(document: Extraction["document"]): PublishForm {
  const day = (value: string | null | undefined) => (isValidDate(value) ? value : "");
  const observed = document?.observed_at ?? "";
  return {
    observed_at: isValidDate(observed) ? `${observed}T00:00` : kstLocalToOffset(observed) ? observed : "",
    starts_on: day(document?.promotion_start),
    ends_on: day(document?.promotion_end),
    promotion_title: "",
  };
}

export type PublishBody = Schema<"ItemsPublish">;
export type PublishResult = { ok: true; body: Omit<PublishBody, "idempotency_key"> } | { ok: false; fieldErrors: FieldMessages };

/** 쓰지 않는 칸(정상가만 있을 때의 기간 등)은 보내지 않는다. */
export function buildPublish(items: ReviewItem[], form: PublishForm): PublishResult {
  const fieldErrors: FieldMessages = {};
  const promotion = needsPromotion(items);
  const observed_at = kstLocalToOffset(form.observed_at);
  if (!observed_at) fieldErrors.observed_at = "관측 일시를 입력해 주세요";
  const starts_on = needsPeriod(items) ? form.starts_on || null : null;
  const ends_on = needsPeriod(items) ? form.ends_on || null : null;
  const promotion_title = promotion ? form.promotion_title.trim() || null : null;
  for (const [field, value] of Object.entries({ starts_on, ends_on })) {
    if (value ? !isValidDate(value) : promotion) fieldErrors[field] = "행사가 품목이 있어 날짜가 필요해요";
  }
  if (starts_on && ends_on && ends_on < starts_on) fieldErrors.ends_on = "첫날보다 빨라요";
  if (promotion && !promotion_title) fieldErrors.promotion_title = "행사가 품목이 있어 행사 이름이 필요해요";
  if (!observed_at || Object.keys(fieldErrors).length > 0) return { ok: false, fieldErrors };
  return { ok: true, body: { items: refsOf(items), observed_at, starts_on, ends_on, promotion_title } };
}

/** 같은 내용을 다시 보내면 같은 멱등 키(응답을 잃은 뒤 다시 눌러도 한 번만 공개), 내용이 바뀌면 새 키. */
export function createPublishKeys(next: () => string): (body: Omit<PublishBody, "idempotency_key">) => string {
  let last: { content: string; key: string } | null = null;
  return (body) => {
    const content = JSON.stringify(body);
    if (last?.content !== content) last = { content, key: next() };
    return last.key;
  };
}

/** 검수 완료를 막는 이유. 남은 품목은 완료와 함께 반려하므로 막지 않는다. */
export function completeBlocker(items: ReviewItem[]): string | null {
  const waiting = items.filter(canPublish).length;
  return waiting > 0 ? `승인하고 공개하지 않은 품목이 ${waiting}개 있어요` : null;
}

// ───────────────────────────── 수정 ─────────────────────────────

/** 아직 적용하지 않은 수정. confirmed: 값은 그대로지만 원본과 맞다고 확인한 불확실 필드. product null = 확정 해제 */
export type Draft = { values: Partial<Record<ItemField, string>>; confirmed: ItemField[]; product?: ProductRef | null };
export const EMPTY_DRAFT: Draft = { values: {}, confirmed: [] };

export const fieldText = (item: ReviewItem, field: ItemField): string => String(item[field] ?? "");
export const draftText = (item: ReviewItem, draft: Draft, field: ItemField): string => draft.values[field] ?? fieldText(item, field);

/** 가격 유형에 쓰는 칸인지(contract 5.3). 쓰지 않는 칸은 비어 있을 때만 잠근다(잘못 읽은 값은 지울 수 있어야 한다). */
export function fieldApplies(field: ItemField, priceType: string): boolean {
  if (field === "buy_count" || field === "free_count") return priceType === "MULTIBUY";
  if (field === "bundle_quantity") return priceType === "BULK";
  if (field === "condition_description") return priceType !== "REGULAR";
  return true;
}

const INTEGER_FIELDS: readonly ItemField[] = ["pack_count", "buy_count", "free_count", "bundle_quantity"];

/** 초안이 지금 저장된 값과 다른 칸인지. */
export const fieldChanged = (item: ReviewItem, draft: Draft, field: ItemField): boolean => draftText(item, draft, field).trim() !== fieldText(item, field).trim();

/** 확인 표시는 아직 불확실한 칸에만 뜻이 있다(다른 관리자가 이미 고쳤으면 못 본 값을 확인한 것이 된다). */
function changedFields(item: ReviewItem, draft: Draft): ItemField[] {
  return ITEM_FIELDS.filter((field) => (draft.confirmed.includes(field) && item.uncertain_fields.includes(field)) || fieldChanged(item, draft, field));
}

export function isDirty(item: ReviewItem, draft: Draft | undefined): boolean {
  if (!draft) return false;
  return changedFields(item, draft).length > 0 || (draft.product !== undefined && (draft.product?.id ?? null) !== (item.matched_product?.id ?? null));
}

export type FieldMessages = Partial<Record<string, string>>;
export type PatchResult = { ok: true; body: ItemPatch } | { ok: false; fieldErrors: FieldMessages };

/** PATCH 본문: 바꾼 필드와 확인한 필드만. 보내지 않은 필드는 서버가 그대로 둔다. 빈 칸은 null(비움). */
export function buildPatch(item: ReviewItem, draft: Draft): PatchResult {
  const body: Record<string, unknown> = { version: item.version };
  const fieldErrors: FieldMessages = {};
  for (const field of changedFields(item, draft)) {
    const text = draftText(item, draft, field).trim();
    if (text === "") body[field] = null;
    else if (INTEGER_FIELDS.includes(field)) {
      if (/^[0-9]{1,3}$/.test(text)) body[field] = Number(text);
      else fieldErrors[field] = "숫자만 입력해 주세요";
    } else if (field === "sale_price" || field === "regular_price") {
      const won = cleanWon(text);
      if (won.ok) body[field] = won.value;
      else fieldErrors[field] = "1원부터 99,999,999원까지 숫자로 입력해 주세요";
    } else if (field === "quantity_unit" && !(QUANTITY_UNITS as readonly string[]).includes(text)) fieldErrors[field] = "단위를 골라 주세요";
    else body[field] = text;
  }
  if (draft.product !== undefined) body.matched_product_id = draft.product?.id ?? null;
  return Object.keys(fieldErrors).length > 0 ? { ok: false, fieldErrors } : { ok: true, body: body as ItemPatch };
}

// ───────────────────────────── 요청 실패 → 화면 ─────────────────────────────

/** reload: items = 품목을 다시 받는다, page = 수집 상태가 바뀌어 화면을 다시 그린다, login = 로그인으로 */
export type ReviewFailure = { message: string; reload: "items" | "page" | "login" | null; fieldErrors: FieldMessages; itemErrors: { itemId: string; text: string }[] };

export const BLOCKED = {
  approve: "승인하지 못한 품목이 있어 하나도 승인하지 않았어요.",
  publish: "공개하지 못한 품목이 있어 하나도 공개하지 않았어요.",
  complete: "처리하지 않은 품목이 있어 검수를 완료하지 않았어요.",
  rejectCollection: "공개한 품목이 있어 수집을 반려할 수 없어요.",
} as const;

export function mapReviewFailure(result: { status: number | null; error: ApiErrorBody | null }, blocked: string = BLOCKED.approve): ReviewFailure {
  const failure = (message: string, reload: ReviewFailure["reload"], extra: Partial<ReviewFailure> = {}): ReviewFailure => ({ message, reload, fieldErrors: {}, itemErrors: [], ...extra });
  const details = result.error?.details ?? [];
  const types = new Set(details.map((detail) => detail.type));
  switch (result.status) {
    case 401:
      return failure("로그인이 만료됐어요.", "login");
    case 403:
      return failure("이 계정에는 관리자 권한이 없어요.", null);
    case 404:
      return failure("품목이나 수집을 찾을 수 없어요. 최신 상태로 다시 불러왔어요.", "items");
    case 409: {
      if (types.has("not_reviewable")) return failure("이 수집은 더 이상 검수 대기가 아니에요.", "page");
      const itemErrors = details.flatMap((detail) => (detail.itemId ? [{ itemId: detail.itemId, text: errorText({ field: String(detail.loc[3] ?? ""), type: detail.type }) }] : []));
      if (itemErrors.length > 0) return failure(`${blocked} 최신 값으로 다시 불러왔어요.`, "items", { itemErrors });
      if (types.has("published")) return failure("이미 공개한 품목이에요. 고치려면 가격 기록에서 정정하거나 철회해 주세요.", "items");
      if (types.has("version_mismatch")) return failure("그 사이 다른 곳에서 이 품목을 바꿨어요. 최신 값으로 다시 불러왔어요. 고치던 내용은 남아 있으니 비교한 뒤 다시 적용해 주세요.", "items");
      if (types.has("invalid_transition")) return failure("지금 품목 상태에서는 할 수 없어요. 최신 상태로 다시 불러왔어요.", "items");
      return failure("다른 요청과 겹쳐 저장하지 못했어요. 잠시 후 다시 시도해 주세요.", "items");
    }
    case 422: {
      const fieldErrors: FieldMessages = {};
      for (const detail of details) {
        const field = String(detail.loc[1] ?? "");
        if (field) fieldErrors[field] = FIELD_ERROR_TEXT[`${field}:${detail.type}`] ?? ERROR_TEXT[detail.type] ?? "입력할 수 없는 값이에요. 형식과 범위를 확인해 주세요";
      }
      return failure("저장하지 못했어요. 표시한 칸을 확인해 주세요.", null, { fieldErrors });
    }
    default:
      return failure("처리 결과를 확인하지 못했어요. 최신 상태로 다시 불러왔으니 확인한 뒤 다시 시도해 주세요.", "items");
  }
}

// ───────────────────────────── 추출 실패 화면 ─────────────────────────────

export type FailureAction = "retry" | "revert" | "list";

/** 사유별 다음 동작(contract 5.8.1 표). 사유가 늘면 타입 검사가 여기서 실패한다. */
const FAILURES: Record<FailureReason, { action: FailureAction; text: string }> = {
  timeout: { action: "retry", text: "AI 응답이 제시간에 오지 않았어요." },
  rate_limit: { action: "retry", text: "AI 서비스가 요청을 잠시 제한했어요." },
  upstream_error: { action: "retry", text: "AI 서비스에 오류가 있었어요." },
  network_error: { action: "retry", text: "AI 서비스에 연결하지 못했어요." },
  auth_error: { action: "retry", text: "AI 서비스 인증에 실패했어요. 서버의 키를 바꾼 뒤에만 다시 추출할 수 있어요." },
  invalid_structure: { action: "retry", text: "AI가 정해진 형식으로 답하지 않았어요." },
  no_items: { action: "retry", text: "사진에서 품목을 찾지 못했어요." },
  save_failed: { action: "retry", text: "추출 결과를 저장하지 못했어요." },
  expired: { action: "retry", text: "처리 시간이 10분을 넘어 중단했어요." },
  refusal: { action: "list", text: "AI가 이 사진의 처리를 거절했어요." },
  incomplete: { action: "list", text: "AI 답변이 끝까지 오지 않았어요." },
  empty_response: { action: "list", text: "AI가 빈 답을 보냈어요." },
  collection_not_found: { action: "revert", text: "보낼 수집을 찾지 못했어요." },
  collection_not_ready: { action: "revert", text: "수집이 보낼 준비가 되지 않았어요." },
  image_not_ready: { action: "revert", text: "확인이 끝나지 않은 사진이 있어요." },
  redaction_required: { action: "revert", text: "개인정보 가림을 마치지 않은 사진이 있어요." },
  unexpected_path: { action: "revert", text: "사진 저장 위치가 예상과 달라요." },
  storage_unavailable: { action: "revert", text: "사진 저장소에 연결하지 못했어요." },
  object_missing: { action: "revert", text: "보낼 사진 파일이 없어요." },
  hash_mismatch: { action: "revert", text: "사진이 확인한 내용과 달라요." },
  not_jpeg: { action: "revert", text: "보낼 사진의 형식이 맞지 않아요." },
  metadata_present: { action: "revert", text: "사진에 지워야 할 정보가 남아 있어요." },
  undecodable: { action: "revert", text: "사진을 읽을 수 없어요." },
  decoder_busy: { action: "revert", text: "사진 처리가 밀려 확인하지 못했어요." },
  changed_during_load: { action: "revert", text: "확인하는 동안 사진이 바뀌었어요." },
  too_large: { action: "revert", text: "보낼 사진이 너무 커요." },
};

/** 실패 사유 문구. 없거나 모르는 값이면 확인할 수 없다고 알린다. */
export function failureReasonText(reason: string | null): string {
  return reason !== null && Object.hasOwn(FAILURES, reason) ? FAILURES[reason as FailureReason].text : "실패 이유를 확인할 수 없어요.";
}

export type FailureView = { action: FailureAction; title: string; reason: string; remaining: number };

/** 실패 화면은 해당하는 하나만. 횟수를 다 썼으면 되돌려도 다시 시작할 수 없으므로 목록만 보인다. */
export function failureView(extraction: Pick<Extraction, "failure_reason" | "attempts_used" | "attempts_limit">): FailureView {
  const known = extraction.failure_reason ? FAILURES[extraction.failure_reason] : undefined;
  const reason = failureReasonText(extraction.failure_reason);
  const remaining = Math.max(0, extraction.attempts_limit - extraction.attempts_used);
  if (remaining === 0) return { action: "list", title: `추출 ${extraction.attempts_limit}번을 모두 썼어요`, reason, remaining };
  const action = known?.action ?? "list";
  const title = action === "retry" ? "추출하지 못했어요" : action === "revert" ? "사진을 AI로 보내지 않았어요" : "이 사진은 다시 추출할 수 없어요";
  return { action, title, reason, remaining };
}

/** '추출 시작'을 보일 상태. 가림·횟수·한도는 서버가 판정하고 거절 이유를 돌려준다(화면에서 다시 판정하지 않는다). */
export const canStartExtraction = (status: Extraction["status"]): boolean => status === "UPLOADED";

const EXTRACTION_ERROR_TEXT: Record<string, string> = {
  not_ai_ready: "가림을 마치지 않은 영수증처럼 AI로 보낼 수 없는 사진이 있어요. 사진을 확인한 뒤 다시 시작해 주세요.",
  not_extractable: "지금은 추출을 시작할 수 없는 상태예요. 최신 상태로 다시 불러왔어요.",
  attempt_mismatch: "그 사이 다른 시도가 있었어요. 최신 상태로 다시 불러왔어요.",
  key_unchanged: "서버의 AI 키가 그대로라 다시 시도할 수 없어요. 키를 바꾼 뒤 눌러 주세요.",
  budget_exceeded: "이번 달 AI 사용 한도를 넘어 추출할 수 없어요.",
  attempts_exhausted: "추출 횟수를 모두 썼어요.",
  revert_required: "가림 수정으로 되돌린 뒤 다시 시작해야 해요.",
  not_retryable: "지금은 다시 추출할 수 없는 상태예요.",
  not_revertible: "지금은 되돌릴 수 없는 상태예요.",
};

/** 시작·재시도·되돌리기 실패 문구. 추출은 프록시 대기 시간(15초)보다 길 수 있어, 끊겨도 실패로 단정하지 않는다. */
export function extractionFailureText(result: { status: number | null; error: ApiErrorBody | null }): string {
  if (result.status === 403) return "이 계정에는 관리자 권한이 없어요.";
  if (result.status === 404) return "수집을 찾을 수 없어요.";
  if (result.error?.code === "AI_UNAVAILABLE") return "서버에 AI 추출 설정이 없어 지금은 추출할 수 없어요.";
  const type = result.error?.details[0]?.type;
  if (type && EXTRACTION_ERROR_TEXT[type]) return EXTRACTION_ERROR_TEXT[type];
  return "처리 결과를 확인하지 못했어요. 이미 진행 중일 수 있으니 새로고침으로 상태를 확인해 주세요.";
}

// ───────────────────────────── 키보드 ─────────────────────────────

/** ↑↓ 품목 이동, Enter 펼치기. editing: 글자 입력·선택 칸(편집 키 우선), control: 버튼·링크·체크박스 포함(Enter는 그 컨트롤 몫). */
export function rowKeyAction(key: string, focus: { editing: boolean; control: boolean }): "next" | "previous" | "toggle" | null {
  if (key === "ArrowDown" && !focus.editing) return "next";
  if (key === "ArrowUp" && !focus.editing) return "previous";
  if (key === "Enter" && !focus.control) return "toggle";
  return null;
}
