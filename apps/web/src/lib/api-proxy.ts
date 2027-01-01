/**
 * 같은 출처 프록시(/api/v1/* → API_BASE_URL)의 순수 함수. 라우트 핸들러는 src/app/api/v1/[...path]/route.ts.
 * PLAN 2절: 브라우저는 FastAPI를 직접 부르지 않는다. 전달 범위는 최소로 한다.
 */

export const API_PREFIX = "/api/v1";
export const MAX_BODY_BYTES = 1024 * 1024;

/** 브라우저 요청에서 API로 넘기는 헤더(이 밖의 것은 버린다: Host·Cookie·클라이언트 Authorization 등). */
const FORWARD_REQUEST_HEADERS = ["accept", "accept-language", "content-type", "if-none-match", "if-modified-since"] as const;

/**
 * API 응답에서 브라우저로 돌려주는 헤더.
 * content-disposition·nosniff·CSP·CORP는 수집 이미지 바이트 응답(T11, contract 5.5.2 "바이트 응답")의 보호 헤더라 그대로 넘긴다.
 * content-length·content-encoding은 넘기지 않는다(fetch가 압축을 풀면 길이가 달라진다. 런타임이 다시 정한다).
 */
const FORWARD_RESPONSE_HEADERS = [
  "content-type",
  "cache-control",
  "content-disposition",
  "content-security-policy",
  "cross-origin-resource-policy",
  "etag",
  "last-modified",
  "retry-after",
  "www-authenticate",
  "x-content-type-options",
  "x-request-id",
] as const;

const REQUEST_ID_PATTERN = /^[A-Za-z0-9._-]{1,64}$/;
const SEGMENT_PATTERN = /^[A-Za-z0-9._~!$&'()*+,;=:@-]+$/;

export const SAFE_METHODS = new Set(["GET", "HEAD"]);
/** API의 CORS 허용 메서드(apps/api/app/factory.py)와 같다. */
export const ALLOWED_METHODS = new Set(["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"]);

/**
 * 요청 경로를 API 주소로 바꾼다. /api/v1 밖이거나 점 세그먼트·인코딩한 구분자가 있으면 null.
 * pathname은 브라우저가 보낸 그대로(퍼센트 인코딩 유지)의 값이어야 한다.
 */
export function buildUpstreamUrl(apiBaseUrl: URL, pathname: string, search: string): URL | null {
  if (!pathname.startsWith(`${API_PREFIX}/`) || isInternalPath(pathname)) return null;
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

/** 겹친 퍼센트 표기를 푸는 횟수. 정상 주소는 한 번이면 끝난다 */
const MAX_DECODES = 4;

/**
 * 웹 서버만 부르는 내부 경로(/api/v1/internal, contract 5.21). 대소문자·퍼센트 인코딩(겹친 것까지)·겹친 슬래시로
 * 표기를 바꿔도 같은 경로로 본다. 상한까지 풀어도 더 풀 것이 남으면 내부 경로로 보고 막는다.
 */
export function isInternalPath(pathname: string): boolean {
  // ASCII만 한 글자씩 푼다. decodeURIComponent는 %ff 하나만 섞여도 통째로 실패해 검사를 빠져나간다
  let path = pathname;
  for (let count = 0; ; count += 1) {
    const decoded = path.replace(/%([0-7][0-9a-f])/gi, (_, hex: string) => String.fromCharCode(parseInt(hex, 16)));
    if (decoded === path) break;
    if (count === MAX_DECODES) return true;
    path = decoded;
  }
  return /^\/api\/v1\/internal(?![a-z0-9_-])/i.test(path.normalize("NFKC").replace(/[\\/]+/g, "/"));
}

/** 요청 빈도를 제한하는 공개 계산 경로(contract 5.23). 이 경로의 POST에만 내부 키와 접속 IP를 붙인다. */
const RATE_LIMITED_PATHS = new Set([`${API_PREFIX}/price-check`, `${API_PREFIX}/basket-comparison`]);

/**
 * API가 이 경로로 받아들일 표기만 true. API처럼 퍼센트 인코딩을 한 번만 푼다(`price%2Dcheck`도 같은 경로, `%252D`는 다른 경로).
 * upstreamPathname은 실제로 보낼 주소의 경로여야 한다.
 */
export function isRateLimitedPath(upstreamPathname: string): boolean {
  try {
    return RATE_LIMITED_PATHS.has(decodeURIComponent(upstreamPathname));
  } catch {
    return false;
  }
}

export function isAdminPath(pathname: string): boolean {
  return pathname === `${API_PREFIX}/admin` || pathname.startsWith(`${API_PREFIX}/admin/`);
}

/**
 * 이 요청에 실을 세션 토큰. 관리자 경로(/api/v1/admin, /api/v1/admin/*)에만 토큰을 싣고,
 * 공개 경로는 세션을 읽지도 않는다(리뷰 S3-1: 최소 권한, 공개 응답이 토큰에 따라 달라져 캐시되는 일 방지).
 */
export async function upstreamAccessToken(
  pathname: string,
  getToken: () => Promise<string | null>,
): Promise<string | null> {
  return isAdminPath(pathname) ? getToken() : null;
}

export type BodyReadResult = { ok: true; body: Uint8Array<ArrayBuffer> | undefined } | { ok: false; reason: "too_large" };

/**
 * 요청 본문을 읽되 누적 바이트가 limit를 넘는 순간 읽기를 멈추고 스트림을 취소한다(리뷰 S3-2).
 * Content-Length가 limit보다 크면 읽기 전에 거부한다. chunked(Content-Length 없음)도 같은 상한.
 */
export async function readBodyWithLimit(
  stream: ReadableStream<Uint8Array> | null,
  contentLength: string | null,
  limit: number = MAX_BODY_BYTES,
): Promise<BodyReadResult> {
  if (contentLength !== null && /^[0-9]+$/.test(contentLength.trim()) && Number(contentLength.trim()) > limit) {
    await stream?.cancel().catch(() => undefined);
    return { ok: false, reason: "too_large" };
  }
  if (!stream) return { ok: true, body: undefined };

  const reader = stream.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > limit) {
      await reader.cancel().catch(() => undefined);
      return { ok: false, reason: "too_large" };
    }
    chunks.push(value);
  }
  const body = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    body.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return { ok: true, body };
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

/**
 * 브라우저로 돌려줄 응답 헤더. 관리자 경로는 항상 no-store: API 값에 no-store가 있으면 그대로(예: `private, no-store`),
 * 없으면 no-store로 바꾼다.
 */
export function buildResponseHeaders(upstream: Headers, options: { admin: boolean }): Headers {
  const headers = new Headers();
  for (const name of FORWARD_RESPONSE_HEADERS) {
    const value = upstream.get(name);
    if (value !== null) headers.set(name, value);
  }
  if (options.admin) {
    const cacheControl = headers.get("cache-control");
    if (!cacheControl || !/(^|[\s,])no-store($|[\s,])/i.test(cacheControl)) headers.set("cache-control", "no-store");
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
