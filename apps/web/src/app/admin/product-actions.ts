"use server";

import { redirect } from "next/navigation";

import { isUuid, isValidCursor, type ActiveFilter, type FieldErrors, type FormFailure, type Page } from "@/lib/admin/catalog";
import { adminApi } from "@/lib/admin/catalog-server";
import {
  mapAliasFailure,
  mapBarcodeFailure,
  mapProductFailure,
  mapStoreProductFailure,
  parseAlias,
  parseBarcode,
  parseProduct,
  parseQuery,
  parseStoreProduct,
  validateAlias,
  validateBarcode,
  validateProductCreate,
  validateProductPatch,
  validateStoreProductCreate,
  validateStoreProductPatch,
  type Alias,
  type Barcode,
  type BarcodeFailure,
  type Product,
  type StoreProduct,
} from "@/lib/admin/products";
import { listProducts, listStoreProducts } from "@/lib/admin/products-server";
import { adminLoginHref } from "@/lib/admin/redirect";

/**
 * 상품(T07) 변경 서버 액션. 방식·보안은 T06 catalog-actions와 같다.
 * - 서버 액션 → 서버에서 FastAPI 호출(lib/admin/api.ts: 관리자 경로만 토큰, 최소 헤더, no-store)
 * - 액션은 공개 엔드포인트라 인자를 모두 다시 검증한다. 권한 판단은 API(require_admin)가 한다
 * - 401이면 로그인 화면으로(next는 그 상품 화면)
 */

export type Result<T, F = FormFailure> = { ok: true; value: T } | { ok: false; failure: F };

const INVALID: FormFailure = {
  kind: "validation",
  formError: "요청을 처리할 수 없어요. 화면을 새로 고친 뒤 다시 시도해 주세요.",
  fieldErrors: {},
};
const UNAVAILABLE: FormFailure = {
  kind: "unavailable",
  formError: "지금은 저장할 수 없어요. 연결을 확인하고 잠시 후 다시 시도해 주세요.",
  fieldErrors: {},
};

function toStringRecord(input: unknown): Record<string, unknown> | null {
  if (typeof input !== "object" || input === null || Array.isArray(input)) return null;
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(input)) if (typeof value === "string") out[key] = value;
  return out;
}

function invalidFields(fieldErrors: FieldErrors): FormFailure {
  const { _form: formError, ...rest } = fieldErrors;
  return { kind: "validation", formError: formError ?? null, fieldErrors: rest };
}

function productHref(id?: string) {
  return id ? `/admin/products/${id}` : "/admin/products";
}

/** 공통: 실패면 401 → 로그인, 아니면 매핑. 성공이면 파싱(계약과 다르면 연결 불가로). */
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

// ───────────────────────────── 상품 ─────────────────────────────

export async function createProductAction(input: unknown): Promise<Result<Product>> {
  const record = toStringRecord(input);
  if (!record) return { ok: false, failure: INVALID };
  const validated = validateProductCreate(record);
  if (!validated.ok) return { ok: false, failure: invalidFields(validated.fieldErrors) };
  return send({ method: "POST", path: "/api/v1/admin/products", body: validated.value }, parseProduct, mapProductFailure, "/admin/products/new");
}

export async function updateProductAction(id: string, patch: unknown): Promise<Result<Product>> {
  if (!isUuid(id)) return { ok: false, failure: INVALID };
  const validated = validateProductPatch(patch);
  if (!validated.ok) return { ok: false, failure: invalidFields(validated.fieldErrors) };
  return send({ method: "PATCH", path: `/api/v1/admin/products/${id}`, body: validated.value }, parseProduct, mapProductFailure, productHref(id));
}

// ───────────────────────────── 바코드·별칭 ─────────────────────────────

export async function addBarcodeAction(productId: string, code: unknown): Promise<Result<Barcode, BarcodeFailure>> {
  if (!isUuid(productId) || typeof code !== "string") return { ok: false, failure: INVALID };
  const validated = validateBarcode(code);
  if (!validated.ok) return { ok: false, failure: invalidFields(validated.fieldErrors) };
  return send(
    { method: "POST", path: `/api/v1/admin/products/${productId}/barcodes`, body: validated.value },
    parseBarcode,
    (result) => mapBarcodeFailure(result, productId),
    productHref(productId),
  );
}

export async function removeBarcodeAction(productId: string, barcodeId: string): Promise<Result<true>> {
  if (!isUuid(productId) || !isUuid(barcodeId)) return { ok: false, failure: INVALID };
  return send(
    { method: "DELETE", path: `/api/v1/admin/products/${productId}/barcodes/${barcodeId}` },
    () => true as const,
    (result) => ({ ...mapBarcodeFailure(result, productId), ...(result.status === 404 ? { formError: "이미 떼어 낸 바코드예요. 화면을 새로 고쳐 주세요." } : {}) }),
    productHref(productId),
  );
}

export async function addAliasAction(productId: string, alias: unknown): Promise<Result<Alias>> {
  if (!isUuid(productId) || typeof alias !== "string") return { ok: false, failure: INVALID };
  const validated = validateAlias(alias);
  if (!validated.ok) return { ok: false, failure: invalidFields(validated.fieldErrors) };
  return send(
    { method: "POST", path: `/api/v1/admin/products/${productId}/aliases`, body: validated.value },
    parseAlias,
    mapAliasFailure,
    productHref(productId),
  );
}

export async function removeAliasAction(productId: string, aliasId: string): Promise<Result<true>> {
  if (!isUuid(productId) || !isUuid(aliasId)) return { ok: false, failure: INVALID };
  return send(
    { method: "DELETE", path: `/api/v1/admin/products/${productId}/aliases/${aliasId}` },
    () => true as const,
    (result) => ({ ...mapAliasFailure(result), ...(result.status === 404 ? { formError: "이미 삭제된 별칭이에요. 화면을 새로 고쳐 주세요." } : {}) }),
    productHref(productId),
  );
}

// ───────────────────────────── 마트별 상품 ─────────────────────────────

export async function createStoreProductAction(input: unknown): Promise<Result<StoreProduct>> {
  const record = toStringRecord(input);
  if (!record) return { ok: false, failure: INVALID };
  const validated = validateStoreProductCreate(record);
  if (!validated.ok) return { ok: false, failure: invalidFields(validated.fieldErrors) };
  return send(
    { method: "POST", path: "/api/v1/admin/store-products", body: validated.value },
    parseStoreProduct,
    mapStoreProductFailure,
    productHref(validated.value.product_id),
  );
}

export async function updateStoreProductAction(id: string, productId: string, patch: unknown): Promise<Result<StoreProduct>> {
  if (!isUuid(id) || !isUuid(productId)) return { ok: false, failure: INVALID };
  const validated = validateStoreProductPatch(patch);
  if (!validated.ok) return { ok: false, failure: invalidFields(validated.fieldErrors) };
  return send(
    { method: "PATCH", path: `/api/v1/admin/store-products/${id}`, body: validated.value },
    parseStoreProduct,
    mapStoreProductFailure,
    productHref(productId),
  );
}

// ───────────────────────────── 목록 '더 보기' ─────────────────────────────

export type MoreResult<T> = { ok: true; page: Page<T> } | { ok: false; message: string };

function moreFailure(status: number | null, next: string): { ok: false; message: string } {
  if (status === 401) redirect(adminLoginHref(next));
  if (status === 403) return { ok: false, message: "이 계정에는 관리자 권한이 없어요." };
  if (status === 400) return { ok: false, message: "목록 위치가 바뀌었어요. 화면을 새로 고쳐 주세요." };
  return { ok: false, message: "목록을 더 불러오지 못했어요. 잠시 후 다시 시도해 주세요." };
}

export async function loadMoreProductsAction(
  options: { filter: ActiveFilter; categoryId?: string; groupId?: string; q?: string },
  cursor: string,
): Promise<MoreResult<Product>> {
  const invalid = { ok: false as const, message: INVALID.formError ?? "" };
  if (typeof options !== "object" || options === null || !isValidCursor(cursor)) return invalid;
  const { filter, categoryId, groupId, q } = options;
  if (filter !== "all" && filter !== "active" && filter !== "inactive") return invalid;
  if ((categoryId !== undefined && !isUuid(categoryId)) || (groupId !== undefined && !isUuid(groupId))) return invalid;
  if (q !== undefined && parseQuery(q) !== q) return invalid;
  const result = await listProducts({ filter, categoryId, groupId, q, cursor });
  return result.ok ? { ok: true, page: result.value } : moreFailure(result.status, "/admin/products");
}

/** 검수 화면(T16)의 상품 검색: 활성 상품 첫 쪽만. 더 있으면 검색어를 좁힌다. */
export async function searchProductsAction(q: unknown): Promise<MoreResult<Product>> {
  const query = parseQuery(q);
  if (!query) return { ok: false, message: "검색어를 확인해 주세요." };
  const result = await listProducts({ filter: "active", q: query });
  return result.ok ? { ok: true, page: result.value } : moreFailure(result.status, "/admin/collections");
}

export async function loadMoreStoreProductsAction(productId: string, cursor: string): Promise<MoreResult<StoreProduct>> {
  if (!isUuid(productId) || !isValidCursor(cursor)) return { ok: false, message: INVALID.formError ?? "" };
  const result = await listStoreProducts({ productId, cursor });
  return result.ok ? { ok: true, page: result.value } : moreFailure(result.status, productHref(productId));
}
