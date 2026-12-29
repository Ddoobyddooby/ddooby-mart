/**
 * 같은 출처 프록시 처리(브라우저 → /api/v1/* → API_BASE_URL/api/v1/*). 라우트(src/app/api/v1/[...path]/route.ts)는 의존성만 넣는다.
 * 의존성을 받는 함수로 떼어 낸 이유: 응답 스트리밍·헤더 유지를 Vitest로 확인한다(T11 이미지 바이트 응답).
 *
 * - 관리자 경로(/api/v1/admin/*)에만 세션 access token을 Authorization에 붙인다. 쿠키·Host는 API로 넘기지 않는다
 * - 공개 계산 경로 2개의 POST에만 내부 키와 접속 IP를 붙인다(contract 5.23). 브라우저가 보낸 같은 이름의 헤더는 버린다
 * - 요청 본문은 1MB 상한(업로드는 브라우저가 Storage로 직접 올려 이 프록시를 거치지 않는다, contract 5.5.1)
 * - 응답 본문은 **버퍼링하지 않고** API 스트림을 그대로 넘긴다. 시간 제한은 응답 헤더를 받을 때까지만 건다
 *   (15MB 원본을 느린 회선으로 받는 중에 끊기지 않게)
 * - 토큰·쿠키·본문·내부 키·IP는 로그에 남기지 않는다
 */
import { clientIpFrom } from "@/lib/admin/login-attempts";
import {
  ALLOWED_METHODS,
  MAX_BODY_BYTES,
  SAFE_METHODS,
  buildResponseHeaders,
  buildUpstreamHeaders,
  buildUpstreamUrl,
  isAdminPath,
  isInternalPath,
  isRateLimitedPath,
  isSameOriginRequest,
  newRequestId,
  proxyErrorResponse,
  readBodyWithLimit,
  upstreamAccessToken,
} from "@/lib/api-proxy";

export type ProxyDeps = {
  apiBaseUrl: URL | null;
  getToken: () => Promise<string | null>;
  /** 서버 전용. 없으면 두 헤더 없이 보내고 API는 "직접 호출"로 센다 */
  internalKey?: string | null;
  /** 접속 IP를 읽을 헤더 이름(CLIENT_IP_HEADER) */
  clientIpHeader?: string;
  fetchImpl?: (input: URL, init: RequestInit) => Promise<Response>;
  headerTimeoutMs?: number;
};

export const UPSTREAM_HEADER_TIMEOUT_MS = 15000;

export async function handleProxyRequest(request: Request, deps: ProxyDeps): Promise<Response> {
  const incomingId = request.headers.get("x-request-id");
  const requestId = incomingId && /^[A-Za-z0-9._-]{1,64}$/.test(incomingId) ? incomingId : newRequestId();
  const method = request.method.toUpperCase();

  // 어떤 방식으로 불러도 있는지조차 알리지 않는다
  if (isInternalPath(new URL(request.url).pathname)) {
    return proxyErrorResponse(404, "NOT_FOUND", "요청한 주소를 찾을 수 없습니다.", { requestId });
  }
  if (!ALLOWED_METHODS.has(method)) {
    return proxyErrorResponse(405, "METHOD_NOT_ALLOWED", "허용하지 않는 요청 방식입니다.", {
      requestId,
      headers: { allow: [...ALLOWED_METHODS].join(", ") },
    });
  }
  if (!SAFE_METHODS.has(method) && !isSameOriginRequest(request.headers)) {
    return proxyErrorResponse(403, "FORBIDDEN", "허용하지 않는 요청입니다.", { requestId });
  }

  if (!deps.apiBaseUrl) {
    return proxyErrorResponse(503, "SERVICE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", { requestId });
  }
  // nextUrl 대신 원래 URL을 쓴다: 퍼센트 인코딩을 그대로 검사하기 위함
  const { pathname, search } = new URL(request.url);
  const upstreamUrl = buildUpstreamUrl(deps.apiBaseUrl, pathname, search);
  if (!upstreamUrl) {
    return proxyErrorResponse(404, "NOT_FOUND", "요청한 주소를 찾을 수 없습니다.", { requestId });
  }

  let body: Uint8Array<ArrayBuffer> | undefined;
  if (method !== "GET" && method !== "HEAD") {
    const read = await readBodyWithLimit(request.body, request.headers.get("content-length"), MAX_BODY_BYTES);
    if (!read.ok) {
      return proxyErrorResponse(413, "PAYLOAD_TOO_LARGE", "요청 본문이 너무 큽니다.", { requestId });
    }
    body = read.body;
  }

  // 세션 토큰은 관리자 경로에만 싣는다(공개 경로는 세션을 읽지 않음)
  const headers = buildUpstreamHeaders(request.headers, await upstreamAccessToken(pathname, deps.getToken));
  headers.set("x-request-id", requestId);
  if (method === "POST" && deps.internalKey && isRateLimitedPath(upstreamUrl.pathname)) {
    headers.set("x-internal-key", deps.internalKey);
    const clientIp = clientIpFrom(request.headers, deps.clientIpHeader);
    if (clientIp !== null) headers.set("x-client-ip", clientIp);
  }

  // 헤더 대기에만 시간 제한. 본문 스트림은 브라우저가 끊으면(request.signal) 같이 끊는다
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(new DOMException("upstream header timeout", "TimeoutError")), deps.headerTimeoutMs ?? UPSTREAM_HEADER_TIMEOUT_MS);
  const onClientAbort = () => controller.abort(request.signal.reason);
  if (request.signal.aborted) onClientAbort();
  else request.signal.addEventListener("abort", onClientAbort, { once: true });

  let upstream: Response;
  try {
    upstream = await (deps.fetchImpl ?? fetch)(upstreamUrl, {
      method,
      headers,
      body,
      cache: "no-store",
      redirect: "manual",
      signal: controller.signal,
    });
  } catch {
    request.signal.removeEventListener("abort", onClientAbort);
    return proxyErrorResponse(503, "SERVICE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", { requestId });
  } finally {
    clearTimeout(timer);
  }

  // API 쪽 리다이렉트(Location이 API 주소)는 브라우저에 넘기지 않는다
  if (upstream.status >= 300 && upstream.status < 400) {
    request.signal.removeEventListener("abort", onClientAbort);
    await upstream.body?.cancel().catch(() => undefined);
    return proxyErrorResponse(503, "SERVICE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", { requestId });
  }

  const responseHeaders = buildResponseHeaders(upstream.headers, { admin: isAdminPath(pathname) });
  if (!responseHeaders.has("x-request-id")) responseHeaders.set("x-request-id", requestId);
  if (method === "HEAD" || upstream.body === null) {
    request.signal.removeEventListener("abort", onClientAbort);
    await upstream.body?.cancel().catch(() => undefined);
    return new Response(null, { status: upstream.status, headers: responseHeaders });
  }
  // 본문은 API 스트림 그대로(모아 두지 않음)
  return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
}
