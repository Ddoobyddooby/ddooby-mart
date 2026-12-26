/** 상세 화면 주소의 대상이 없는지. proxy.ts가 문서의 상태 코드를 404로 정할 때만 쓴다. */
import { getApiBaseUrl } from "@/lib/env";

const DETAIL = /^\/(products|stores|events)\/([^/]+)\/?$/;
const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
/** 화면을 그리기 전에 기다리는 시간이라 화면의 조회(5초)보다 짧게 둔다. 넘으면 200으로 두고 화면이 다시 읽는다. */
const TIMEOUT_MS = 2_000;

/**
 * API가 404로 답했거나 id가 UUID가 아닐 때만 true. 조회 실패·시간 초과·5xx는 있는지 모르는 것이라 false.
 * 행사는 API가 끝난 행사와 없는 행사를 구분하지 않으므로(contract 5.19) UUID 형식만 본다.
 */
export async function isMissingPage(
  pathname: string,
  { baseUrl = getApiBaseUrl(), fetcher = fetch }: { baseUrl?: URL | null; fetcher?: typeof fetch } = {},
): Promise<boolean> {
  const [, kind, id] = DETAIL.exec(pathname) ?? [];
  if (!kind || !id) return false;
  if (!UUID.test(id)) return true;
  if (kind === "events" || !baseUrl) return false;
  try {
    const response = await fetcher(new URL(`/api/v1/${kind}/${id}`, baseUrl), {
      cache: "no-store",
      headers: { accept: "application/json" },
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    await response.body?.cancel();
    return response.status === 404;
  } catch {
    return false;
  }
}
