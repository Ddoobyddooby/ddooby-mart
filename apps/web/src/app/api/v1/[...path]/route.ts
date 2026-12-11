import {
  ALLOWED_METHODS,
  MAX_BODY_BYTES,
  SAFE_METHODS,
  buildResponseHeaders,
  buildUpstreamHeaders,
  buildUpstreamUrl,
  isAdminPath,
  isSameOriginRequest,
  newRequestId,
  proxyErrorResponse,
} from "@/lib/api-proxy";
import { getApiBaseUrl } from "@/lib/env";
import { getSessionAccessToken } from "@/lib/supabase/server";

/**
 * 같은 출처 프록시: 브라우저 → /api/v1/* → API_BASE_URL/api/v1/*.
 * 세션 쿠키의 access token을 Authorization에 붙인다. 쿠키·Host는 API로 넘기지 않는다.
 * 토큰·쿠키·본문은 로그에 남기지 않는다.
 */
export const dynamic = "force-dynamic";

const UPSTREAM_TIMEOUT_MS = 15000;

async function handle(request: Request): Promise<Response> {
  const incomingId = request.headers.get("x-request-id");
  const requestId = incomingId && /^[A-Za-z0-9._-]{1,64}$/.test(incomingId) ? incomingId : newRequestId();
  const method = request.method.toUpperCase();

  if (!ALLOWED_METHODS.has(method)) {
    return proxyErrorResponse(405, "METHOD_NOT_ALLOWED", "허용하지 않는 요청 방식입니다.", {
      requestId,
      headers: { allow: [...ALLOWED_METHODS].join(", ") },
    });
  }
  if (!SAFE_METHODS.has(method) && !isSameOriginRequest(request.headers)) {
    return proxyErrorResponse(403, "FORBIDDEN", "허용하지 않는 요청입니다.", { requestId });
  }

  const apiBaseUrl = getApiBaseUrl();
  if (!apiBaseUrl) {
    return proxyErrorResponse(503, "SERVICE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", { requestId });
  }
  // nextUrl 대신 원래 URL을 쓴다: 퍼센트 인코딩을 그대로 검사하기 위함
  const { pathname, search } = new URL(request.url);
  const upstreamUrl = buildUpstreamUrl(apiBaseUrl, pathname, search);
  if (!upstreamUrl) {
    return proxyErrorResponse(404, "NOT_FOUND", "요청한 주소를 찾을 수 없습니다.", { requestId });
  }

  let body: ArrayBuffer | undefined;
  if (method !== "GET" && method !== "HEAD") {
    const declared = Number(request.headers.get("content-length") ?? "0");
    if (Number.isFinite(declared) && declared > MAX_BODY_BYTES) {
      return proxyErrorResponse(413, "PAYLOAD_TOO_LARGE", "요청 본문이 너무 큽니다.", { requestId });
    }
    body = await request.arrayBuffer();
    if (body.byteLength > MAX_BODY_BYTES) {
      return proxyErrorResponse(413, "PAYLOAD_TOO_LARGE", "요청 본문이 너무 큽니다.", { requestId });
    }
  }

  const headers = buildUpstreamHeaders(request.headers, await getSessionAccessToken());
  headers.set("x-request-id", requestId);

  let upstream: Response;
  try {
    upstream = await fetch(upstreamUrl, {
      method,
      headers,
      body,
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
  } catch {
    return proxyErrorResponse(503, "SERVICE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", { requestId });
  }

  // API 쪽 리다이렉트(Location이 API 주소)는 브라우저에 넘기지 않는다
  if (upstream.status >= 300 && upstream.status < 400) {
    await upstream.body?.cancel();
    return proxyErrorResponse(503, "SERVICE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", { requestId });
  }

  const responseHeaders = buildResponseHeaders(upstream.headers, { admin: isAdminPath(pathname) });
  if (!responseHeaders.has("x-request-id")) responseHeaders.set("x-request-id", requestId);
  return new Response(method === "HEAD" ? null : upstream.body, { status: upstream.status, headers: responseHeaders });
}

export const GET = handle;
export const HEAD = handle;
export const POST = handle;
export const PUT = handle;
export const PATCH = handle;
export const DELETE = handle;
export const OPTIONS = handle;
