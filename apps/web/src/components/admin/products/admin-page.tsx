import { redirect } from "next/navigation";

import { AdminShell } from "@/components/admin/admin-shell";
import { AdminForbidden, AdminUnavailable } from "@/components/admin/admin-status";
import { adminLoginHref } from "@/lib/admin/redirect";
import { requireAdmin } from "@/lib/admin/session";

/**
 * 관리자 페이지 공통 입구(T06 CatalogScreen과 같은 순서): requireAdmin → 403·확인 불가 화면.
 * 통과하면 null, 아니면 그릴 화면을 돌려준다.
 */
export async function adminGate(path: string): Promise<React.ReactNode | null> {
  const gate = await requireAdmin(path);
  if (gate.status === "forbidden") {
    return (
      <AdminShell signedIn>
        <AdminForbidden />
      </AdminShell>
    );
  }
  if (gate.status === "unavailable") {
    return (
      <AdminShell signedIn={false}>
        <AdminUnavailable retryHref={path} />
      </AdminShell>
    );
  }
  return null;
}

/** 조회 실패 status 공통 처리: 401 → 로그인, 403 → 권한 없음 화면. 그 밖은 null(호출 쪽이 "불러오지 못함"). */
export function fetchFailureScreen(status: number | null | undefined, path: string): React.ReactNode | null {
  if (status === 401) redirect(adminLoginHref(path));
  if (status === 403) {
    return (
      <AdminShell signedIn>
        <AdminForbidden />
      </AdminShell>
    );
  }
  return null;
}
