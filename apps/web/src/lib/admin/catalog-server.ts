/** 서버 전용(next/headers 쿠키 사용). 클라이언트 컴포넌트에서 가져오지 않는다. */
import { callAdminApi, type AdminApiRequest, type AdminApiResult } from "@/lib/admin/api";
import {
  PAGE_LIMIT,
  SCOPE_PARAM,
  activeQuery,
  parsePage,
  type ActiveFilter,
  type ItemOf,
  type Page,
  type Resource,
} from "@/lib/admin/catalog";
import { getApiBaseUrl } from "@/lib/env";
import { getSessionAccessToken } from "@/lib/supabase/server";

/** 서버에서 현재 세션 토큰으로 관리자 API를 부른다(토큰은 서버 안에서만). */
export function adminApi(request: AdminApiRequest): Promise<AdminApiResult> {
  return callAdminApi(request, { apiBaseUrl: getApiBaseUrl(), getToken: getSessionAccessToken });
}

export type ListResult<R extends Resource> =
  | { ok: true; page: Page<ItemOf<R>> }
  | { ok: false; status: number | null };

/** scopeId: 마트는 region_id, 상품군은 category_id로 보낸다(SCOPE_PARAM). */
export type ListOptions = { filter: ActiveFilter; cursor?: string; scopeId?: string; limit?: number };

export async function listResource<R extends Resource>(resource: R, options: ListOptions): Promise<ListResult<R>> {
  const result = await adminApi({
    method: "GET",
    path: `/api/v1/admin/${resource}`,
    query: {
      active: activeQuery(options.filter),
      limit: String(options.limit ?? PAGE_LIMIT),
      cursor: options.cursor,
      ...(SCOPE_PARAM[resource] && options.scopeId ? { [SCOPE_PARAM[resource]]: options.scopeId } : {}),
    },
  });
  if (!result.ok) return { ok: false, status: result.status };
  const page = parsePage(resource, result.data);
  return page ? { ok: true, page } : { ok: false, status: null };
}

const MAX_ALL_PAGES = 10;

export type AllResult<R extends Resource> =
  | { ok: true; items: ItemOf<R>[]; truncated: boolean }
  | { ok: false; status: number | null };

/**
 * 선택 목록·이름 표시용 전체 항목(기본 비활성 포함). 100개씩 최대 10쪽.
 * 그보다 많으면 truncated=true(화면이 안내). 마트 화면의 지역, 상품군 화면의 카테고리 등.
 */
export async function listAll<R extends Resource>(
  resource: R,
  options: { filter?: ActiveFilter; scopeId?: string } = {},
): Promise<AllResult<R>> {
  const items: ItemOf<R>[] = [];
  let cursor: string | undefined;
  for (let page = 0; page < MAX_ALL_PAGES; page += 1) {
    const result = await listResource(resource, { filter: options.filter ?? "all", scopeId: options.scopeId, cursor, limit: 100 });
    if (!result.ok) return result;
    items.push(...result.page.items);
    if (!result.page.nextCursor) return { ok: true, items, truncated: false };
    cursor = result.page.nextCursor;
  }
  return { ok: true, items, truncated: true };
}
