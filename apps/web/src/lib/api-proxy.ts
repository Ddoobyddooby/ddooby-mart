/**
 * 같은 출처 프록시(/api/v1/* → API_BASE_URL)의 순수 함수. 라우트 핸들러는 src/app/api/v1/[...path]/route.ts.
 * PLAN 2절: 브라우저는 FastAPI를 직접 부르지 않는다. 전달 범위는 최소로 한다.
 */

export const API_PREFIX = "/api/v1";
export const MAX_BODY_BYTES = 1024 * 1024;

/** 브라우저 요청에서 API로 넘기는 헤더(이 밖의 것은 버린다: Host·Cookie·클라이언트 Authorization 등). */
const FORWARD_REQUEST_HEADERS = ["accept", "accept-language", "content-type", "if-none-match", "if-modified-since"] as const;

/** API 응답에서 브라우저로 돌려주는 헤더. */
const FORWARD_RESPONSE_HEADERS = [
  "content-type",
  "cache-control",
  "etag",
  "last-modified",
  "retry-after",
  "www-authenticate",
  "x-request-id",
] as const;

const REQUEST_ID_PATTERN = /^[A-Za-z0-9._-]{1,64}$/;
const SEGMENT_PATTERN = /^[A-Za-z0-9._~!$&'()*+,;=:@-]+$/;

export const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);
export const ALLOWED_METHODS = new Set(["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"]);

/**
 * 요청 경로를 API 주소로 바꾼다. /api/v1 밖이거나 점 세그먼트·인코딩한 구분자가 있으면 null.
 * pathname은 브라우저가 보낸 그대로(퍼센트 인코딩 유지)의 값이어야 한다.
 */
export function buildUpstreamUrl(apiBaseUrl: URL, pathname: string, search: string): URL | null {
  if (!pathname.startsWith(`${API_PREFIX}/`)) return null;
  const segments = pathname.slice(API_PREFIX.length + 1).split("/");
  for (const segment of segments) {
    if (segment === "" || segment === "." || segment === "..") return null;
    if (!SEGMENT_PATTERN.test(segment.replace(/%[0-9A-Fa-f]{2}/g, "_"))) return null;
    if (/%(2f|5c|2e|00)/i.test(segment)) return null;
  }
  const url = new URL(`${API_PREFIX}/${segments.join("/")}`, apiBaseUrl);
  if (url.origin !== apiBaseUrl.origin || !url.pathname.startsWith(`${API_PREFIX}/`)) return null;
  url.search = search;
  return url;
}

export function isAdminPath(pathname: string): boolean {
  return pathname === `${API_PREFIX}/admin` || pathname.startsWith(`${API_PREFIX}/admin/`);
}

/** API로 보낼 헤더를 새로 만든다. 인증은 세션 토큰만 쓴다(브라우저가 보낸 Authorization은 버림). */
export function buildUpstreamHeaders(incoming: Headers, accessToken: string | null): Headers {
  const headers = new Headers();
  for (const name of FORWARD_REQUEST_HEADERS) {
    const value = incoming.get(name);
    if (value !== null) headers.set(name, value);
  }
  const requestId = incoming.get("x-request-id");
  if (requestId !== null && REQUEST_ID_PATTERN.test(requestId)) headers.set("x-request-id", requestId);
  if (accessToken) headers.set("authorization", `Bearer ${accessToken}`);
  return headers;
}

/** 브라우저로 돌려줄 응답 헤더. 관리자 경로는 항상 no-store. */
export function buildResponseHeaders(upstream: Headers, options: { admin: boolean }): Headers {
  const headers = new Headers();
  for (const name of FORWARD_RESPONSE_HEADERS) {
    const value = upstream.get(name);
    if (value !== null) headers.set(name, value);
  }
  if (options.admin) {
    headers.set("cache-control", "no-store");
    headers.delete("etag");
    headers.delete("last-modified");
  }
  return headers;
}

/**
 * 변경 요청(POST 등)의 교차 사이트 차단(CSRF). Origin이 이 서버의 호스트와 같아야 한다.
 * Origin이 없으면 Sec-Fetch-Site가 same-origin일 때만 허용한다. 둘 다 없으면 거부.
 * host는 x-forwarded-host(배포 프록시가 붙임) → host 순서로 본다.
 */
export function isSameOriginRequest(headers: Headers): boolean {
  const host = (headers.get("x-forwarded-host") ?? headers.get("host"))?.split(",")[0]?.trim().toLowerCase();
  if (!host) return false;

  const origin = headers.get("origin");
  if (origin !== null) {
    if (origin === "null") return false;
    try {
      const parsed = new URL(origin);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
      return parsed.host.toLowerCase() === host;
    } catch {
      return false;
    }
  }
  return headers.get("sec-fetch-site") === "same-origin";
}

export function newRequestId(): string {
  return crypto.randomUUID().replaceAll("-", "");
}

/** 공통 오류 응답(docs/api/contract.md 2절)과 같은 모양. 프록시가 직접 답할 때 쓴다. */
export function proxyErrorResponse(
  status: number,
  code: string,
  message: string,
  options: { requestId: string; headers?: Record<string, string> },
): Response {
  return Response.json(
    { error: { code, message, details: [], request_id: options.requestId } },
    {
      status,
      headers: { "cache-control": "no-store", "x-request-id": options.requestId, ...options.headers },
    },
  );
}
