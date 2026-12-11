import { redirect } from "next/navigation";

import { adminLoginHref } from "@/lib/admin/redirect";
import { fetchAdminMe, type AdminMeResult } from "@/lib/admin/me";
import { getApiBaseUrl } from "@/lib/env";
import { getSessionAccessToken } from "@/lib/supabase/server";

/** 현재 세션의 관리자 상태를 API(/api/v1/admin/me)로 확인한다. 캐시하지 않는다. */
export async function getAdminStatus(): Promise<AdminMeResult> {
  const token = await getSessionAccessToken();
  return fetchAdminMe(token, { apiBaseUrl: getApiBaseUrl() });
}

/**
 * /admin 이하 각 페이지 맨 앞에서 부른다(레이아웃은 페이지 이동 때 다시 렌더되지 않으므로 페이지마다 확인).
 * 401이면 로그인 화면으로 보내고, 그 밖의 상태는 호출한 페이지가 그린다.
 */
export async function requireAdmin(currentPath: string): Promise<Exclude<AdminMeResult, { status: "unauthenticated" }>> {
  const result = await getAdminStatus();
  if (result.status === "unauthenticated") redirect(adminLoginHref(currentPath));
  return result;
}
