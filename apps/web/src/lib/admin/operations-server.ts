/** 서버 전용(next/headers 쿠키 사용). 운영 조회(T19, contract 5.15). 클라이언트 컴포넌트에서 가져오지 않는다. */
import { isValidCursor } from "@/lib/admin/catalog";
import { adminApi } from "@/lib/admin/catalog-server";
import { parseAttemptPage, parseSources, parseUsage, type AiUsage, type AttemptPage, type SourceStatus } from "@/lib/admin/operations";
import type { Fetched } from "@/lib/admin/products-server";

/** readAt: 읽은 시각(ms). 끝나지 않은 추출·수집이 얼마나 지났는지 볼 때 쓴다 */
type ReadAt = { readAt: number };

async function read<T>(path: string, parse: (raw: unknown) => T | null, query?: Record<string, string | undefined>): Promise<Fetched<T>> {
  const result = await adminApi({ method: "GET", path: `/api/v1/admin/${path}`, query });
  if (!result.ok) return { ok: false, status: result.status };
  const value = parse(result.data);
  return value === null ? { ok: false, status: null } : { ok: true, value };
}

export const getUsage = (month?: string): Promise<Fetched<AiUsage>> => read("ai-usage", parseUsage, { month });
export async function getSources(): Promise<Fetched<{ sources: SourceStatus[] } & ReadAt>> {
  const result = await read("sources/status", parseSources);
  return result.ok ? { ok: true, value: { sources: result.value, readAt: Date.now() } } : result;
}

export async function listAttempts(options: { failedOnly: boolean; limit?: number; cursor?: string }): Promise<Fetched<{ page: AttemptPage } & ReadAt>> {
  if (options.cursor !== undefined && !isValidCursor(options.cursor)) return { ok: false, status: 400 };
  const result = await read("extraction-attempts", parseAttemptPage, {
    outcome: options.failedOnly ? "FAILED" : undefined,
    limit: String(options.limit ?? 20),
    cursor: options.cursor,
  });
  return result.ok ? { ok: true, value: { page: result.value, readAt: Date.now() } } : result;
}
