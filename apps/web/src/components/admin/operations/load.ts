import { redirect } from "next/navigation";

import type { Fetched } from "@/lib/admin/products-server";
import { adminLoginHref } from "@/lib/admin/redirect";

/** 영역별 조회 공통: 401이면 로그인으로. 그 밖의 실패는 그 영역이 그린다. */
export async function orLogin<T>(request: Promise<Fetched<T>>, path: string): Promise<Fetched<T>> {
  const result = await request;
  if (!result.ok && result.status === 401) redirect(adminLoginHref(path));
  return result;
}
