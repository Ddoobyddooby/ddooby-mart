/** 공개 바코드 조회(contract 5.2)와 안내 문구. */
import { isObj, isText } from "@/lib/consumer/response-check";
import { NO_CONDITIONS, emptyText } from "@/lib/consumer/search";

/** error는 등록 여부를 모른다는 뜻이다. 미등록이라고 말하지 않는다. */
export type LookupProblem = "missing" | "restricted" | "invalid" | "error";
export type LookupResult = { kind: "found"; productId: string } | { kind: LookupProblem };

const TIMEOUT_MS = 10_000;

export async function lookupBarcode(
  code: string,
  signal: AbortSignal,
  { fetcher = fetch, timeoutMs = TIMEOUT_MS }: { fetcher?: typeof fetch; timeoutMs?: number } = {},
): Promise<LookupResult> {
  // AbortSignal.any는 iOS 17.4부터라 직접 잇는다
  const request = new AbortController();
  const cancel = () => request.abort();
  if (signal.aborted) cancel();
  signal.addEventListener("abort", cancel, { once: true });
  const timer = setTimeout(cancel, timeoutMs);
  try {
    const response = await fetcher(`/api/v1/products/barcode/${encodeURIComponent(code)}`, {
      cache: "no-store",
      credentials: "omit",
      headers: { accept: "application/json" },
      signal: request.signal,
    });
    const body: unknown = await response.json();
    if (response.ok) return isObj(body) && isText(body.id) ? { kind: "found", productId: body.id } : { kind: "error" };
    const error = isObj(body) && isObj(body.error) ? body.error : null;
    // 프록시·배포 설정 문제로 온 404를 미등록으로 읽지 않는다
    if (response.status === 404 && error?.code === "NOT_FOUND") return { kind: "missing" };
    if (response.status === 422 && Array.isArray(error?.details)) {
      return { kind: error.details.some((d) => isObj(d) && d.type === "restricted_barcode") ? "restricted" : "invalid" };
    }
    return { kind: "error" };
  } catch {
    return { kind: "error" };
  } finally {
    clearTimeout(timer);
    signal.removeEventListener("abort", cancel);
  }
}

export function lookupText(kind: LookupProblem): { title: string; body: string } {
  if (kind === "error") return { title: "상품을 확인하지 못했어요", body: "인터넷 연결을 확인하고 다시 시도해 주세요." };
  return emptyText({ query_kind: "barcode", barcode_issue: kind === "missing" ? null : kind }, NO_CONDITIONS);
}
