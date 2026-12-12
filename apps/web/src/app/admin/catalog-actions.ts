"use server";

import { redirect } from "next/navigation";

import {
  PAGE_LIMIT,
  RESOURCES,
  isUuid,
  isValidCursor,
  mapApiFailure,
  parseItem,
  validateCategoryCreate,
  validatePatch,
  validateProductGroupCreate,
  validateRegionCreate,
  validateStoreCreate,
  type ActiveFilter,
  type FormFailure,
  type ItemOf,
  type Page,
  type Resource,
} from "@/lib/admin/catalog";
import { adminApi, listResource } from "@/lib/admin/catalog-server";
import { collectPages } from "@/lib/admin/list-state";
import { adminLoginHref } from "@/lib/admin/redirect";

/**
 * 지역·마트·카테고리(T06)·상품군(T07) 변경 서버 액션.
 * 방식: 서버 액션 → 서버에서 FastAPI 호출(claude-main 승인 2026-12-11).
 * - Next.js가 서버 액션 요청의 Origin을 확인한다(CSRF). 토큰은 서버에서만 다루고 브라우저 JS에는 없다.
 * - 호출 규칙(관리자 경로만 토큰, 최소 헤더, no-store)은 lib/admin/api.ts → lib/api-proxy.ts 공통 함수.
 * - 액션은 공개 엔드포인트라 인자를 모두 다시 검증한다. 권한 판단은 API(require_admin)가 한다.
 * - 401이면 로그인 화면으로 보낸다(next는 그 자원 목록).
 */

export type MutationResult<R extends Resource> = { ok: true; item: ItemOf<R> } | { ok: false; failure: FormFailure };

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

function isResource(value: unknown): value is Resource {
  return typeof value === "string" && (RESOURCES as readonly string[]).includes(value);
}

function toStringRecord(input: unknown): Record<string, unknown> | null {
  if (typeof input !== "object" || input === null || Array.isArray(input)) return null;
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(input)) if (typeof value === "string") out[key] = value;
  return out;
}

function validateCreate(resource: Resource, input: Record<string, unknown>) {
  if (resource === "regions") return validateRegionCreate(input);
  if (resource === "stores") return validateStoreCreate(input);
  if (resource === "product-groups") return validateProductGroupCreate(input);
  return validateCategoryCreate(input);
}

async function send<R extends Resource>(
  resource: R,
  method: "POST" | "PATCH",
  path: string,
  body: Record<string, unknown>,
): Promise<MutationResult<R>> {
  const result = await adminApi({ method, path, body });
  if (!result.ok) {
    const failure = mapApiFailure(resource, result);
    if (failure.kind === "unauthenticated") redirect(adminLoginHref(`/admin/${resource}`));
    return { ok: false, failure };
  }
  const item = parseItem(resource, result.data);
  return item ? { ok: true, item } : { ok: false, failure: UNAVAILABLE };
}

export async function createItemAction<R extends Resource>(resource: R, input: unknown): Promise<MutationResult<R>> {
  if (!isResource(resource)) return { ok: false, failure: INVALID };
  const record = toStringRecord(input);
  if (!record) return { ok: false, failure: INVALID };
  const validated = validateCreate(resource, record);
  if (!validated.ok) return { ok: false, failure: { kind: "validation", formError: null, fieldErrors: validated.fieldErrors } };
  return send(resource, "POST", `/api/v1/admin/${resource}`, validated.value);
}

export async function updateItemAction<R extends Resource>(resource: R, id: string, patch: unknown): Promise<MutationResult<R>> {
  if (!isResource(resource) || !isUuid(id)) return { ok: false, failure: INVALID };
  const validated = validatePatch(resource, patch);
  if (!validated.ok) {
    const { _form: formError, ...fieldErrors } = validated.fieldErrors;
    return { ok: false, failure: { kind: "validation", formError: formError ?? null, fieldErrors } };
  }
  return send(resource, "PATCH", `/api/v1/admin/${resource}/${id}`, validated.value);
}

export async function setActiveAction<R extends Resource>(resource: R, id: string, active: boolean): Promise<MutationResult<R>> {
  if (typeof active !== "boolean") return { ok: false, failure: INVALID };
  return updateItemAction(resource, id, { active });
}

export type LoadMoreResult<R extends Resource> = { ok: true; page: Page<ItemOf<R>> } | { ok: false; message: string };
/** complete=false: 상한까지 받았지만 목표에 못 미침(목록이 바뀌는 중). 받은 행과 커서로 '더 보기'를 이어 간다. */
export type ReloadResult<R extends Resource> = { ok: true; page: Page<ItemOf<R>>; complete: boolean } | { ok: false; message: string };

/** '더 보기': 다음 커서 페이지. 401은 로그인으로. */
export async function loadMoreAction<R extends Resource>(
  resource: R,
  filter: ActiveFilter,
  cursor: string,
  scopeId?: string,
): Promise<LoadMoreResult<R>> {
  if (!isResource(resource) || !isValidCursor(cursor)) return { ok: false, message: INVALID.formError ?? "" };
  if (filter !== "all" && filter !== "active" && filter !== "inactive") return { ok: false, message: INVALID.formError ?? "" };
  if (scopeId !== undefined && !isUuid(scopeId)) return { ok: false, message: INVALID.formError ?? "" };
  const result = await listResource(resource, { filter, cursor, scopeId });
  if (result.ok) return { ok: true, page: result.page };
  if (result.status === 401) redirect(adminLoginHref(`/admin/${resource}`));
  if (result.status === 403) return { ok: false, message: "이 계정에는 관리자 권한이 없어요." };
  if (result.status === 400) return { ok: false, message: "목록 위치가 바뀌었어요. 화면을 새로 고쳐 주세요." };
  return { ok: false, message: "목록을 더 불러오지 못했어요. 잠시 후 다시 시도해 주세요." };
}

const RELOAD_MAX_ITEMS = 1000;

/**
 * 변경 뒤 목록 다시 받기(리뷰 codex S2-2): 같은 필터로 처음부터, 지금 펼쳐 둔 개수만큼.
 * 서버의 필터·표시 순서를 그대로 반영한다. 100개씩 이어 받고 최대 1,000개.
 */
export async function reloadAction<R extends Resource>(
  resource: R,
  filter: ActiveFilter,
  count: number,
  scopeId?: string,
): Promise<ReloadResult<R>> {
  const invalid = { ok: false as const, message: INVALID.formError ?? "" };
  if (!isResource(resource) || !Number.isInteger(count) || count < 0) return invalid;
  if (filter !== "all" && filter !== "active" && filter !== "inactive") return invalid;
  if (scopeId !== undefined && !isUuid(scopeId)) return invalid;

  const target = Math.min(Math.max(count, PAGE_LIMIT), RELOAD_MAX_ITEMS);
  // ID로 합치고 고유 행 수로 target을 센다(리뷰 codex S2-R4). 상한: target 페이지 수 + 여유 5쪽
  const result = await collectPages(
    async (cursor, limit) => {
      const page = await listResource(resource, { filter, cursor, scopeId, limit });
      return page.ok ? page : { ok: false as const, error: page.status };
    },
    target,
    { pageSize: 100, maxPages: Math.ceil(RELOAD_MAX_ITEMS / 100) + 5 },
  );
  if (!result.ok) {
    if (result.error === 401) redirect(adminLoginHref(`/admin/${resource}`));
    return { ok: false, message: "목록을 새로 고치지 못했어요. 화면을 새로 고쳐 주세요." };
  }
  return { ok: true, page: result.page, complete: result.complete };
}
