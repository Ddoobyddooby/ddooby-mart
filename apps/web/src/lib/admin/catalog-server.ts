/** 서버 전용(next/headers 쿠키 사용). 클라이언트 컴포넌트에서 가져오지 않는다. */
import { callAdminApi, type AdminApiRequest, type AdminApiResult } from "@/lib/admin/api";
import {
  PAGE_LIMIT,
  activeQuery,
  parsePage,
  type ActiveFilter,
  type ItemOf,
  type Page,
  type Region,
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

export type ListOptions = { filter: ActiveFilter; cursor?: string; regionId?: string; limit?: number };

export async function listResource<R extends Resource>(resource: R, options: ListOptions): Promise<ListResult<R>> {
  const result = await adminApi({
    method: "GET",
    path: `/api/v1/admin/${resource}`,
    query: {
      active: activeQuery(options.filter),
      limit: String(options.limit ?? PAGE_LIMIT),
      cursor: options.cursor,
      region_id: resource === "stores" ? options.regionId : undefined,
    },
  });
  if (!result.ok) return { ok: false, status: result.status };
  const page = parsePage(resource, result.data);
  return page ? { ok: true, page } : { ok: false, status: null };
}

const MAX_REGION_PAGES = 10;

/**
 * 마트 화면의 지역 선택·이름 표시용 전체 지역(비활성 포함). 100개씩 최대 10쪽.
 * 그보다 많으면 truncated=true(화면이 안내).
 */
export async function listAllRegions(): Promise<{ ok: true; regions: Region[]; truncated: boolean } | { ok: false; status: number | null }> {
  const regions: Region[] = [];
  let cursor: string | undefined;
  for (let page = 0; page < MAX_REGION_PAGES; page += 1) {
    const result = await listResource("regions", { filter: "all", cursor, limit: 100 });
    if (!result.ok) return result;
    regions.push(...result.page.items);
    if (!result.page.nextCursor) return { ok: true, regions, truncated: false };
    cursor = result.page.nextCursor;
  }
  return { ok: true, regions, truncated: true };
}
