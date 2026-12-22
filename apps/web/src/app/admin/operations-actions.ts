"use server";

import { redirect } from "next/navigation";

import { isValidCursor } from "@/lib/admin/catalog";
import type { AttemptPage } from "@/lib/admin/operations";
import { listAttempts } from "@/lib/admin/operations-server";
import { adminLoginHref } from "@/lib/admin/redirect";

/** 추출 기록 '더 보기'(T19). 액션은 공개 엔드포인트라 인자 형식을 다시 확인한다. */
export async function loadMoreAttemptsAction(failedOnly: boolean, cursor: string): Promise<{ ok: true; page: AttemptPage; readAt: number } | { ok: false; message: string }> {
  if (!isValidCursor(cursor)) return { ok: false, message: "기록을 더 불러오지 못했어요. 화면을 새로 고쳐 주세요." };
  const result = await listAttempts({ failedOnly: failedOnly === true, cursor });
  if (result.ok) return { ok: true, ...result.value };
  if (result.status === 401) redirect(adminLoginHref("/admin/operations"));
  if (result.status === 403) return { ok: false, message: "이 계정에는 관리자 권한이 없어요." };
  return { ok: false, message: "기록을 더 불러오지 못했어요. 잠시 후 다시 시도해 주세요." };
}
