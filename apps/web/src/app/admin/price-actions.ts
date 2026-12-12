"use server";

import { redirect } from "next/navigation";

import { isUuid, isValidCursor, type FieldErrors, type FormFailure, type Page } from "@/lib/admin/catalog";
import { adminApi } from "@/lib/admin/catalog-server";
import {
  PRICE_TYPES,
  mapPriceFailure,
  mapPromotionFailure,
  mapSourceFailure,
  parseConfirmPeriod,
  parsePriceRecord,
  parsePriceSource,
  parsePromotion,
  validateConfirmPeriod,
  validatePriceInput,
  validatePromotionCreate,
  validatePromotionPatch,
  validateRevoke,
  validateSourceCreate,
  type PriceFailure,
  type PriceRecord,
  type PriceSource,
  type PriceType,
  type Promotion,
  type StateFilter,
} from "@/lib/admin/prices";
import { listActiveStoreProducts, listAllPromotions, listPrices, listPromotions, listSourcesForStore } from "@/lib/admin/prices-server";
import { getProduct } from "@/lib/admin/products-server";
import type { Product, StoreProduct } from "@/lib/admin/products";
import { adminLoginHref } from "@/lib/admin/redirect";

/**
 * 가격·행사·출처(T08) 서버 액션. 방식·보안은 T06·T07 액션과 같다.
 * - 서버 액션 → 서버에서 FastAPI 호출(관리자 경로만 토큰, 최소 헤더, no-store)
 * - 액션은 공개 엔드포인트라 인자를 모두 다시 검증한다(형식만). 판정(중복·규격·활성)은 API
 * - 401이면 로그인 화면으로
 */

export type Result<T, F = FormFailure> = { ok: true; value: T } | { ok: false; failure: F };

const INVALID: PriceFailure = {
  kind: "validation",
  formError: "요청을 처리할 수 없어요. 화면을 새로 고친 뒤 다시 시도해 주세요.",
  fieldErrors: {},
};
const UNAVAILABLE: PriceFailure = {
  kind: "unavailable",
  formError: "지금은 저장할 수 없어요. 연결을 확인하고 잠시 후 다시 시도해 주세요.",
  fieldErrors: {},
};

function toStringRecord(input: unknown): Record<string, string> | null {
  if (typeof input !== "object" || input === null || Array.isArray(input)) return null;
  const out: Record<string, string> = {};
  for (const [key, value] of Object.entries(input)) if (typeof value === "string") out[key] = value;
  return out;
}

function invalidFields(fieldErrors: FieldErrors): PriceFailure {
  const { _form: formError, ...rest } = fieldErrors;
  return { kind: "validation", formError: formError ?? null, fieldErrors: rest };
}

async function send<T, F extends FormFailure>(
  request: Parameters<typeof adminApi>[0],
  parse: (data: unknown) => T | null,
  mapFailureFn: (result: Extract<Awaited<ReturnType<typeof adminApi>>, { ok: false }>) => F,
  next: string,
): Promise<Result<T, F>> {
  const result = await adminApi(request);
  if (!result.ok) {
    const failure = mapFailureFn(result);
    if (failure.kind === "unauthenticated") redirect(adminLoginHref(next));
    return { ok: false, failure };
  }
  const value = parse(result.data);
  return value === null ? { ok: false, failure: UNAVAILABLE as F } : { ok: true, value };
}

// ───────────────────────────── 가격 ─────────────────────────────

/** 생성: 201 새 기록, 같은 키·같은 내용 재요청은 200 기존 기록(멱등). 둘 다 성공으로 본다. */
export async function createPriceAction(input: unknown, needsQuantity: boolean): Promise<Result<PriceRecord, PriceFailure>> {
  const record = toStringRecord(input);
  if (!record || typeof needsQuantity !== "boolean") return { ok: false, failure: INVALID };
  const validated = validatePriceInput(record, { mode: "create", needsQuantity });
  if (!validated.ok) return { ok: false, failure: invalidFields(validated.fieldErrors) };
  return send({ method: "POST", path: "/api/v1/admin/prices", body: validated.value }, parsePriceRecord, mapPriceFailure, "/admin/prices/new");
}

export async function correctPriceAction(id: string, input: unknown, needsQuantity: boolean): Promise<Result<PriceRecord, PriceFailure>> {
  const record = toStringRecord(input);
  if (!isUuid(id) || !record || typeof needsQuantity !== "boolean") return { ok: false, failure: INVALID };
  const validated = validatePriceInput(record, { mode: "correct", needsQuantity });
  if (!validated.ok) return { ok: false, failure: invalidFields(validated.fieldErrors) };
  return send({ method: "POST", path: `/api/v1/admin/prices/${id}/correct`, body: validated.value }, parsePriceRecord, mapPriceFailure, `/admin/prices/${id}`);
}

export async function revokePriceAction(id: string, input: unknown): Promise<Result<PriceRecord, PriceFailure>> {
  const record = toStringRecord(input);
  if (!isUuid(id) || !record) return { ok: false, failure: INVALID };
  const validated = validateRevoke(record);
  if (!validated.ok) return { ok: false, failure: invalidFields(validated.fieldErrors) };
  return send({ method: "POST", path: `/api/v1/admin/prices/${id}/revoke`, body: validated.value }, parsePriceRecord, mapPriceFailure, `/admin/prices/${id}`);
}

// ───────────────────────────── 출처 ─────────────────────────────

export async function createSourceAction(input: unknown): Promise<Result<PriceSource>> {
  const record = toStringRecord(input);
  if (!record) return { ok: false, failure: INVALID };
  const validated = validateSourceCreate(record);
  if (!validated.ok) return { ok: false, failure: invalidFields(validated.fieldErrors) };
  return send({ method: "POST", path: "/api/v1/admin/price-sources", body: validated.value }, parsePriceSource, mapSourceFailure, "/admin/prices/new");
}

// ───────────────────────────── 행사 ─────────────────────────────

export async function createPromotionAction(input: unknown): Promise<Result<Promotion, PriceFailure>> {
  const record = toStringRecord(input);
  if (!record) return { ok: false, failure: INVALID };
  const validated = validatePromotionCreate(record);
  if (!validated.ok) return { ok: false, failure: invalidFields(validated.fieldErrors) };
  return send({ method: "POST", path: "/api/v1/admin/promotions", body: validated.value }, parsePromotion, mapPromotionFailure, "/admin/promotions");
}

export async function updatePromotionAction(id: string, patch: unknown): Promise<Result<Promotion, PriceFailure>> {
  if (!isUuid(id)) return { ok: false, failure: INVALID };
  const validated = validatePromotionPatch(patch);
  if (!validated.ok) return { ok: false, failure: invalidFields(validated.fieldErrors) };
  return send({ method: "PATCH", path: `/api/v1/admin/promotions/${id}`, body: validated.value }, parsePromotion, mapPromotionFailure, `/admin/promotions/${id}`);
}

export async function confirmPeriodAction(id: string, input: unknown): Promise<Result<{ promotion: Promotion; correctedCount: number }, PriceFailure>> {
  const record = toStringRecord(input);
  if (!isUuid(id) || !record) return { ok: false, failure: INVALID };
  const validated = validateConfirmPeriod(record);
  if (!validated.ok) return { ok: false, failure: invalidFields(validated.fieldErrors) };
  return send(
    { method: "POST", path: `/api/v1/admin/promotions/${id}/confirm-period`, body: validated.value },
    parseConfirmPeriod,
    mapPromotionFailure,
    `/admin/promotions/${id}`,
  );
}

// ───────────────────────────── 폼 선택지 ─────────────────────────────

export type StoreContext = {
  storeProducts: StoreProduct[];
  sources: PriceSource[];
  promotions: Promotion[];
  truncated: boolean;
};
export type LoadResult<T> = { ok: true; value: T } | { ok: false; message: string };

function loadFailure(status: number | null, next: string): { ok: false; message: string } {
  if (status === 401) redirect(adminLoginHref(next));
  if (status === 403) return { ok: false, message: "이 계정에는 관리자 권한이 없어요." };
  return { ok: false, message: "목록을 불러오지 못했어요. 잠시 후 다시 시도해 주세요." };
}

/** 마트를 고르면: 실효 활성 마트별 상품, 그 마트·공유 출처, 그 마트의 활성 행사. */
export async function loadStoreContextAction(storeId: string): Promise<LoadResult<StoreContext>> {
  if (!isUuid(storeId)) return { ok: false, message: INVALID.formError ?? "" };
  const [storeProducts, sources, promotions] = await Promise.all([
    listActiveStoreProducts(storeId),
    listSourcesForStore(storeId),
    listAllPromotions({ storeId, filter: "active" }),
  ]);
  for (const result of [storeProducts, sources, promotions]) if (!result.ok) return loadFailure(result.status, "/admin/prices/new");
  if (!storeProducts.ok || !sources.ok || !promotions.ok) return { ok: false, message: "" };
  return {
    ok: true,
    value: {
      storeProducts: storeProducts.value.items,
      sources: sources.value.items,
      promotions: promotions.value.items,
      truncated: storeProducts.value.truncated || sources.value.truncated || promotions.value.truncated,
    },
  };
}

/** 행사 등록 폼: 그 마트 출처 + 공유 출처. */
export async function loadSourcesAction(storeId: string): Promise<LoadResult<PriceSource[]>> {
  if (!isUuid(storeId)) return { ok: false, message: INVALID.formError ?? "" };
  const result = await listSourcesForStore(storeId);
  if (!result.ok) return loadFailure(result.status, "/admin/promotions");
  return { ok: true, value: result.value.items };
}

/** 상품 규격(규격 표시·무규격 신선 상품 용량 입력 판단). 마트별 상품 응답에는 규격이 없다(계약 보완 1-8). */
export async function loadProductSpecAction(productId: string): Promise<LoadResult<Product>> {
  if (!isUuid(productId)) return { ok: false, message: INVALID.formError ?? "" };
  const result = await getProduct(productId);
  if (!result.ok) return loadFailure(result.status, "/admin/prices/new");
  const product: Product = { ...result.value };
  delete (product as Partial<typeof result.value>).barcodes;
  delete (product as Partial<typeof result.value>).aliases;
  return { ok: true, value: product };
}

// ───────────────────────────── 목록 '더 보기' ─────────────────────────────

export type MoreResult<T> = { ok: true; page: Page<T> } | { ok: false; message: string };

function moreFailure(status: number | null, next: string): { ok: false; message: string } {
  if (status === 401) redirect(adminLoginHref(next));
  if (status === 403) return { ok: false, message: "이 계정에는 관리자 권한이 없어요." };
  if (status === 400) return { ok: false, message: "목록 위치가 바뀌었어요. 화면을 새로 고쳐 주세요." };
  return { ok: false, message: "목록을 더 불러오지 못했어요. 잠시 후 다시 시도해 주세요." };
}

export type PriceListQuery = {
  storeId?: string;
  storeProductId?: string;
  productId?: string;
  promotionId?: string;
  state: StateFilter;
  priceType?: PriceType;
};

export async function loadMorePricesAction(options: PriceListQuery, cursor: string): Promise<MoreResult<PriceRecord>> {
  const invalid = { ok: false as const, message: INVALID.formError ?? "" };
  if (typeof options !== "object" || options === null || !isValidCursor(cursor)) return invalid;
  const { storeId, storeProductId, productId, promotionId, state, priceType } = options;
  for (const id of [storeId, storeProductId, productId, promotionId]) if (id !== undefined && !isUuid(id)) return invalid;
  if (state !== "current" && state !== "all") return invalid;
  if (priceType !== undefined && !(PRICE_TYPES as readonly string[]).includes(priceType)) return invalid;
  const result = await listPrices({ storeId, storeProductId, productId, promotionId, state, priceType, cursor });
  return result.ok ? { ok: true, page: result.value } : moreFailure(result.status, "/admin/prices");
}

export async function loadMorePromotionsAction(
  options: { storeId?: string; filter: "all" | "active" | "inactive"; current?: boolean },
  cursor: string,
): Promise<MoreResult<Promotion>> {
  const invalid = { ok: false as const, message: INVALID.formError ?? "" };
  if (typeof options !== "object" || options === null || !isValidCursor(cursor)) return invalid;
  const { storeId, filter, current } = options;
  if (storeId !== undefined && !isUuid(storeId)) return invalid;
  if (filter !== "all" && filter !== "active" && filter !== "inactive") return invalid;
  if (current !== undefined && typeof current !== "boolean") return invalid;
  const result = await listPromotions({ storeId, filter, current, cursor });
  return result.ok ? { ok: true, page: result.value } : moreFailure(result.status, "/admin/promotions");
}
