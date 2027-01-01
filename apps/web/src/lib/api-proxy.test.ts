import { describe, expect, it, vi } from "vitest";

import {
  buildResponseHeaders,
  buildUpstreamHeaders,
  buildUpstreamUrl,
  isAdminPath,
  isInternalPath,
  isSameOriginRequest,
  proxyErrorResponse,
  readBodyWithLimit,
  upstreamAccessToken,
} from "./api-proxy";

const BASE = new URL("http://127.0.0.1:8000");

describe("buildUpstreamUrl", () => {
  it("경로와 쿼리를 API 주소로 옮긴다", () => {
    expect(buildUpstreamUrl(BASE, "/api/v1/admin/me", "")?.toString()).toBe("http://127.0.0.1:8000/api/v1/admin/me");
    expect(buildUpstreamUrl(BASE, "/api/v1/products", "?q=%EA%B3%84%EB%9E%80&limit=10")?.toString()).toBe(
      "http://127.0.0.1:8000/api/v1/products?q=%EA%B3%84%EB%9E%80&limit=10",
    );
  });

  it("API_BASE_URL에 경로가 있어도 /api/v1은 호스트 기준", () => {
    expect(buildUpstreamUrl(new URL("http://api.internal:9000/ignored/"), "/api/v1/regions", "")?.toString()).toBe(
      "http://api.internal:9000/api/v1/regions",
    );
  });

  it.each([
    "/api/v1",
    "/api/v1/",
    "/api/v2/x",
    "/health/ready",
    "/api/v1/../../health/ready",
    "/api/v1/./admin",
    "/api/v1/%2e%2e/health",
    "/api/v1/admin%2Fme",
    "/api/v1/admin%5cme",
    "/api/v1//evil.example/x",
    "/api/v1/admin/me%00",
    "/api/v1/a b",
  ])("거부: %s", (pathname) => {
    expect(buildUpstreamUrl(BASE, pathname, "")).toBeNull();
  });
});

describe("isInternalPath", () => {
  it.each([
    "/api/v1/internal",
    "/api/v1/internal/",
    "/api/v1/internal/login-attempts",
    "/api/v1/INTERNAL/login-attempts",
    "/API/V1/Internal/login-attempts",
    "/api/v1/%69nternal/login-attempts",
    "/api/v1/%2569nternal/login-attempts",
    "/api/v1/%69nternal/%ff",
    "/api/v1//internal/login-attempts",
    "//api//v1///internal",
    "/api/v1/internal%2Flogin-attempts",
    "/api/v1%2finternal/login-attempts",
    "/api/v1/internal;x=1/login-attempts",
  ])("막는다: %s", (pathname) => {
    expect(isInternalPath(pathname)).toBe(true);
    expect(buildUpstreamUrl(BASE, pathname, "")).toBeNull();
  });
  it.each(["/api/v1/internals", "/api/v1/products", "/api/v1/products/internal", "/api/v1/internal-news"])("다른 경로: %s", (pathname) => {
    expect(isInternalPath(pathname)).toBe(false);
  });
});

describe("isInternalPath의 표기 풀기", () => {
  /** "%69"를 n번 더 겹쳐 인코딩한 표기 */
  const nested = (n: number, rest = "nternal") => `/api/v1/%${"25".repeat(n)}69${rest}`;
  const decodes = (pathname: string) => {
    const replace = vi.spyOn(String.prototype, "replace");
    isInternalPath(pathname);
    const count = replace.mock.calls.filter(([pattern]) => (pattern as unknown) instanceof RegExp && String(pattern).startsWith("/%")).length;
    replace.mockRestore();
    return count;
  };

  it.each([1, 2, 3, 4, 5, 50])("%i번 겹친 내부 경로를 막는다", (n) => {
    expect(isInternalPath(nested(n))).toBe(true);
    expect(buildUpstreamUrl(BASE, nested(n), "")).toBeNull();
  });
  it("상한 안에서 다 풀리면 푼 경로로 판단하고, 넘으면 내부 경로로 본다", () => {
    expect(isInternalPath(nested(3, "tem"))).toBe(false);
    expect(isInternalPath(nested(4, "tem"))).toBe(true);
  });
  it("표기를 아무리 겹쳐도 푸는 횟수가 늘지 않는다", () => {
    expect(decodes("/api/v1/products")).toBe(1);
    expect(decodes(nested(10))).toBe(5);
    expect(decodes(nested(5000))).toBe(5);
  });
  it.each(["/api/v1/%EA%B3%84%EB%9E%80", "/api/v1/products/a%20b", "/api/v1/100%25", "/api/v1/%ff"])("정상 표기는 그대로 넘긴다: %s", (pathname) => {
    expect(isInternalPath(pathname)).toBe(false);
    expect(buildUpstreamUrl(BASE, pathname, "?q=%EA%B3%84%2525")?.toString()).toBe(`http://127.0.0.1:8000${pathname}?q=%EA%B3%84%2525`);
  });
  it.each(["/api/v1/%", "/api/v1/%2", "/api/v1/%zz", "/api/v1/%E"])("잘못된 표기는 내부 경로는 아니지만 넘기지 않는다: %s", (pathname) => {
    expect(isInternalPath(pathname)).toBe(false);
    expect(buildUpstreamUrl(BASE, pathname, "")).toBeNull();
  });
});

describe("isAdminPath", () => {
  it.each([
    ["/api/v1/admin", true],
    ["/api/v1/admin/me", true],
    ["/api/v1/administrator", false],
    ["/api/v1/products", false],
  ])("%s → %s", (pathname, expected) => {
    expect(isAdminPath(pathname)).toBe(expected);
  });
});

describe("buildUpstreamHeaders", () => {
  const incoming = new Headers({
    host: "localhost:3001",
    cookie: "sb-127-auth-token=secret",
    authorization: "Bearer attacker-supplied",
    "content-type": "application/json",
    accept: "application/json",
    "accept-language": "ko-KR",
    origin: "http://localhost:3001",
    referer: "http://localhost:3001/admin",
    "x-forwarded-for": "1.2.3.4",
    "x-request-id": "abc-123",
  });

  it("허용 목록 헤더와 세션 토큰만 넘긴다", () => {
    const headers = buildUpstreamHeaders(incoming, "session.jwt.token");
    expect(Object.fromEntries(headers)).toEqual({
      accept: "application/json",
      "accept-language": "ko-KR",
      "content-type": "application/json",
      "x-request-id": "abc-123",
      authorization: "Bearer session.jwt.token",
    });
  });

  it("세션이 없으면 Authorization 없음(브라우저가 보낸 값도 버림)", () => {
    const headers = buildUpstreamHeaders(incoming, null);
    expect(headers.has("authorization")).toBe(false);
    expect(headers.has("cookie")).toBe(false);
    expect(headers.has("host")).toBe(false);
  });

  it("형식이 다른 X-Request-ID는 버린다", () => {
    const headers = buildUpstreamHeaders(new Headers({ "x-request-id": "bad idé" }), null);
    expect(headers.has("x-request-id")).toBe(false);
  });
});

describe("buildResponseHeaders", () => {
  const upstream = new Headers({
    "content-type": "application/json",
    "cache-control": "public, max-age=60",
    etag: '"v1"',
    "set-cookie": "a=b",
    server: "uvicorn",
    "x-request-id": "r1",
    "www-authenticate": "Bearer",
    "access-control-allow-origin": "*",
  });

  it("관리자 경로는 no-store, 검증자 제거", () => {
    expect(Object.fromEntries(buildResponseHeaders(upstream, { admin: true }))).toEqual({
      "content-type": "application/json",
      "cache-control": "no-store",
      "x-request-id": "r1",
      "www-authenticate": "Bearer",
    });
  });

  it("공개 경로는 API의 캐시 헤더 유지, set-cookie·server 등은 버림", () => {
    const headers = buildResponseHeaders(upstream, { admin: false });
    expect(headers.get("cache-control")).toBe("public, max-age=60");
    expect(headers.get("etag")).toBe('"v1"');
    expect(headers.has("set-cookie")).toBe(false);
    expect(headers.has("server")).toBe(false);
    expect(headers.has("access-control-allow-origin")).toBe(false);
  });
});

describe("isSameOriginRequest", () => {
  it.each([
    [{ host: "localhost:3001", origin: "http://localhost:3001" }, true],
    [{ host: "LOCALHOST:3001", origin: "http://localhost:3001" }, true],
    [{ host: "internal:3001", "x-forwarded-host": "mart.example", origin: "https://mart.example" }, true],
    [{ host: "localhost:3001", "sec-fetch-site": "same-origin" }, true],
    [{ host: "localhost:3001", origin: "https://evil.example" }, false],
    [{ host: "localhost:3001", origin: "http://localhost:3002" }, false],
    [{ host: "localhost:3001", origin: "null" }, false],
    [{ host: "localhost:3001", origin: "not a url" }, false],
    [{ host: "localhost:3001", origin: "file://localhost:3001" }, false],
    [{ host: "localhost:3001" }, false],
    [{ host: "localhost:3001", "sec-fetch-site": "cross-site" }, false],
    [{ host: "localhost:3001", "sec-fetch-site": "same-site" }, false],
    [{ origin: "http://localhost:3001" }, false],
  ])("%j → %s", (headers, expected) => {
    expect(isSameOriginRequest(new Headers(headers))).toBe(expected);
  });
});

describe("proxyErrorResponse", () => {
  it("공통 오류 형식·no-store·X-Request-ID", async () => {
    const response = proxyErrorResponse(403, "FORBIDDEN", "허용하지 않는 요청입니다.", { requestId: "r9" });
    expect(response.status).toBe(403);
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(response.headers.get("x-request-id")).toBe("r9");
    await expect(response.json()).resolves.toEqual({
      error: { code: "FORBIDDEN", message: "허용하지 않는 요청입니다.", details: [], request_id: "r9" },
    });
  });
});

describe("upstreamAccessToken (리뷰 S3-1)", () => {
  it.each(["/api/v1/admin", "/api/v1/admin/me", "/api/v1/admin/stores/1"])("관리자 경로 %s는 세션 토큰을 싣는다", async (p) => {
    const getToken = vi.fn(async () => "session.jwt");
    await expect(upstreamAccessToken(p, getToken)).resolves.toBe("session.jwt");
    expect(getToken).toHaveBeenCalledOnce();
  });

  it.each(["/api/v1/products", "/api/v1/regions", "/api/v1/administrator", "/api/v1/products/admin"])(
    "공개 경로 %s는 세션을 읽지 않고 토큰 없음",
    async (p) => {
      const getToken = vi.fn(async () => "session.jwt");
      const token = await upstreamAccessToken(p, getToken);
      expect(token).toBeNull();
      expect(getToken).not.toHaveBeenCalled();
      // 로그인한 관리자가 공개 API를 불러도 Authorization이 실리지 않는다
      const headers = buildUpstreamHeaders(new Headers({ authorization: "Bearer attacker", cookie: "sb=1" }), token);
      expect(headers.has("authorization")).toBe(false);
    },
  );
});

function streamOf(chunks: number[], onCancel?: () => void, onPull?: () => void): ReadableStream<Uint8Array> {
  let i = 0;
  return new ReadableStream<Uint8Array>({
    pull(controller) {
      onPull?.();
      const size = chunks[i++];
      if (size === undefined) controller.close();
      else controller.enqueue(new Uint8Array(size).fill(97));
    },
    cancel() {
      onCancel?.();
    },
  });
}

describe("readBodyWithLimit (리뷰 S3-2)", () => {
  it("상한 이하면 본문을 그대로 모은다", async () => {
    const result = await readBodyWithLimit(streamOf([3, 4]), null, 10);
    expect(result.ok).toBe(true);
    if (result.ok) expect(result.body?.byteLength).toBe(7);
  });

  it("정확히 상한이면 허용", async () => {
    const result = await readBodyWithLimit(streamOf([5, 5]), "10", 10);
    expect(result.ok).toBe(true);
  });

  it("본문이 없으면 undefined", async () => {
    await expect(readBodyWithLimit(null, null, 10)).resolves.toEqual({ ok: true, body: undefined });
  });

  it("Content-Length가 상한보다 크면 읽기 전에 거부하고 스트림을 취소", async () => {
    let pulls = 0;
    let cancelled = false;
    const stream = streamOf([1], () => (cancelled = true), () => pulls++);
    await expect(readBodyWithLimit(stream, "11", 10)).resolves.toEqual({ ok: false, reason: "too_large" });
    expect(cancelled).toBe(true);
    expect(pulls).toBeLessThanOrEqual(1); // start 직후 자동 pull 1회 외에는 읽지 않음
  });

  it("chunked(Content-Length 없음): 넘는 순간 멈추고 나머지는 읽지 않는다", async () => {
    let pulls = 0;
    let cancelled = false;
    const chunks = [4, 4, 4, 4, 4, 4, 4, 4];
    const result = await readBodyWithLimit(streamOf(chunks, () => (cancelled = true), () => pulls++), null, 10);
    expect(result).toEqual({ ok: false, reason: "too_large" });
    expect(cancelled).toBe(true);
    expect(pulls).toBeLessThan(chunks.length);
  });

  it("Content-Length를 작게 속여도 실제 바이트로 거부", async () => {
    await expect(readBodyWithLimit(streamOf([6, 6]), "1", 10)).resolves.toEqual({ ok: false, reason: "too_large" });
  });

  it("형식이 이상한 Content-Length는 무시하고 실제 바이트로 판단", async () => {
    const result = await readBodyWithLimit(streamOf([2]), "abc", 10);
    expect(result.ok).toBe(true);
  });
});
