import { afterEach, describe, expect, it, vi } from "vitest";

import { handleProxyRequest } from "./api-proxy-handler";

const BASE = new URL("http://127.0.0.1:8000");
const ID = "11111111-1111-4111-8111-111111111111";
const CONTENT_PATH = `/api/v1/admin/collections/${ID}/images/${ID}/content`;

/** 바이트를 한 조각씩 밀어 넣을 수 있는 API 응답 스트림. */
function controllableStream() {
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  let cancelled: unknown = undefined;
  const stream = new ReadableStream<Uint8Array>({
    start(c) {
      controller = c;
    },
    cancel(reason) {
      cancelled = reason ?? "cancelled";
    },
  });
  return { stream, push: (bytes: number[]) => controller.enqueue(new Uint8Array(bytes)), close: () => controller.close(), cancelled: () => cancelled };
}

const IMAGE_HEADERS = {
  "content-type": "image/jpeg",
  "content-disposition": "inline",
  "cache-control": "private, no-store",
  "x-content-type-options": "nosniff",
  "content-security-policy": "default-src 'none'; sandbox",
  "cross-origin-resource-policy": "same-origin",
  "content-length": "4",
  "content-encoding": "identity",
  "set-cookie": "a=b",
  server: "uvicorn",
  "x-request-id": "r1",
};

afterEach(() => {
  vi.useRealTimers();
});

describe("handleProxyRequest — 이미지 바이트 응답(T11)", () => {
  it("본문을 버퍼링하지 않는다: API가 끝나기 전에 첫 조각을 브라우저가 읽는다", async () => {
    const upstream = controllableStream();
    const fetchImpl = vi.fn(async () => new Response(upstream.stream, { status: 200, headers: IMAGE_HEADERS }));
    const response = await handleProxyRequest(new Request(`http://localhost:3001${CONTENT_PATH}?variant=display`), {
      apiBaseUrl: BASE,
      getToken: async () => "token",
      fetchImpl,
    });
    expect(response.status).toBe(200);

    const reader = response.body!.getReader();
    upstream.push([0xff, 0xd8]);
    const first = await reader.read();
    expect(Array.from(first.value!)).toEqual([0xff, 0xd8]);

    upstream.push([0xff, 0xd9]);
    upstream.close();
    const second = await reader.read();
    expect(Array.from(second.value!)).toEqual([0xff, 0xd9]);
    expect((await reader.read()).done).toBe(true);
  });

  it("계약의 보호 헤더를 그대로 유지하고, 서버·쿠키·길이·인코딩은 넘기지 않는다", async () => {
    const fetchImpl = vi.fn(async () => new Response(new Uint8Array([1, 2, 3, 4]), { status: 200, headers: IMAGE_HEADERS }));
    const response = await handleProxyRequest(new Request(`http://localhost:3001${CONTENT_PATH}?variant=original`), {
      apiBaseUrl: BASE,
      getToken: async () => "token",
      fetchImpl,
    });
    expect(Object.fromEntries(response.headers)).toEqual({
      "content-type": "image/jpeg",
      "content-disposition": "inline",
      "cache-control": "private, no-store",
      "x-content-type-options": "nosniff",
      "content-security-policy": "default-src 'none'; sandbox",
      "cross-origin-resource-policy": "same-origin",
      "x-request-id": "r1",
    });
    expect(new Uint8Array(await response.arrayBuffer())).toEqual(new Uint8Array([1, 2, 3, 4]));
    // 관리자 경로라 토큰을 싣고, 쿼리(variant)는 그대로
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [URL, RequestInit];
    expect(url.toString()).toBe(`http://127.0.0.1:8000${CONTENT_PATH}?variant=original`);
    expect(new Headers(init.headers).get("authorization")).toBe("Bearer token");
  });

  it("원본 내려받기의 attachment 파일 이름도 그대로", async () => {
    const fetchImpl = vi.fn(async () => new Response("x", { headers: { ...IMAGE_HEADERS, "content-disposition": `attachment; filename="${ID}.heic"` } }));
    const response = await handleProxyRequest(new Request(`http://localhost:3001${CONTENT_PATH}?variant=original`), { apiBaseUrl: BASE, getToken: async () => "t", fetchImpl });
    expect(response.headers.get("content-disposition")).toBe(`attachment; filename="${ID}.heic"`);
  });

  it("관리자 응답에 no-store가 없으면 no-store로 바꾼다", async () => {
    const fetchImpl = vi.fn(async () => new Response("{}", { headers: { "content-type": "application/json", "cache-control": "private, max-age=60" } }));
    const response = await handleProxyRequest(new Request(`http://localhost:3001/api/v1/admin/collections`), { apiBaseUrl: BASE, getToken: async () => "t", fetchImpl });
    expect(response.headers.get("cache-control")).toBe("no-store");
  });

  it("시간 제한은 응답 헤더까지만: 헤더 뒤 늦게 오는 본문은 끊지 않는다", async () => {
    vi.useFakeTimers();
    const upstream = controllableStream();
    let signal: AbortSignal | undefined;
    const fetchImpl = vi.fn(async (_url: URL, init: RequestInit) => {
      signal = init.signal ?? undefined;
      return new Response(upstream.stream, { headers: IMAGE_HEADERS });
    });
    const response = await handleProxyRequest(new Request(`http://localhost:3001${CONTENT_PATH}`), { apiBaseUrl: BASE, getToken: async () => "t", fetchImpl, headerTimeoutMs: 1000 });
    await vi.advanceTimersByTimeAsync(5000);
    expect(signal?.aborted).toBe(false);
    upstream.push([9]);
    upstream.close();
    expect(Array.from(new Uint8Array(await response.arrayBuffer()))).toEqual([9]);
  });

  it("헤더가 제한 시간 안에 안 오면 503", async () => {
    vi.useFakeTimers();
    const fetchImpl = vi.fn(
      (_url: URL, init: RequestInit) =>
        new Promise<Response>((_resolve, reject) => init.signal?.addEventListener("abort", () => reject(init.signal?.reason))),
    );
    const pending = handleProxyRequest(new Request(`http://localhost:3001${CONTENT_PATH}`), { apiBaseUrl: BASE, getToken: async () => "t", fetchImpl, headerTimeoutMs: 1000 });
    await vi.advanceTimersByTimeAsync(1000);
    const response = await pending;
    expect(response.status).toBe(503);
  });

  it("브라우저가 끊으면 API 요청도 끊는다", async () => {
    const client = new AbortController();
    let signal: AbortSignal | undefined;
    const fetchImpl = vi.fn(async (_url: URL, init: RequestInit) => {
      signal = init.signal ?? undefined;
      return new Response(controllableStream().stream, { headers: IMAGE_HEADERS });
    });
    await handleProxyRequest(new Request(`http://localhost:3001${CONTENT_PATH}`, { signal: client.signal }), { apiBaseUrl: BASE, getToken: async () => "t", fetchImpl });
    client.abort();
    expect(signal?.aborted).toBe(true);
  });
});

describe("handleProxyRequest — 기존 규칙 유지", () => {
  it("요청 본문 1MB 상한은 그대로(업로드는 프록시를 거치지 않음)", async () => {
    const fetchImpl = vi.fn();
    const response = await handleProxyRequest(
      new Request("http://localhost:3001/api/v1/admin/collections", {
        method: "POST",
        headers: { origin: "http://localhost:3001", host: "localhost:3001", "content-length": String(1024 * 1024 + 1) },
        body: "x",
      }),
      { apiBaseUrl: BASE, getToken: async () => "t", fetchImpl },
    );
    expect(response.status).toBe(413);
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("다른 출처의 POST는 403", async () => {
    const fetchImpl = vi.fn();
    const response = await handleProxyRequest(
      new Request("http://localhost:3001/api/v1/admin/collections", { method: "POST", headers: { origin: "https://evil.example", host: "localhost:3001" }, body: "{}" }),
      { apiBaseUrl: BASE, getToken: async () => "t", fetchImpl },
    );
    expect(response.status).toBe(403);
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("공개 경로는 토큰을 읽지 않는다", async () => {
    const getToken = vi.fn(async () => "t");
    const fetchImpl = vi.fn(async () => new Response("{}", { headers: { "content-type": "application/json" } }));
    await handleProxyRequest(new Request("http://localhost:3001/api/v1/regions"), { apiBaseUrl: BASE, getToken, fetchImpl });
    expect(getToken).not.toHaveBeenCalled();
  });

  it("API 리다이렉트는 넘기지 않는다", async () => {
    const fetchImpl = vi.fn(async () => new Response(null, { status: 307, headers: { location: "http://127.0.0.1:8000/x" } }));
    const response = await handleProxyRequest(new Request("http://localhost:3001/api/v1/admin/collections"), { apiBaseUrl: BASE, getToken: async () => "t", fetchImpl });
    expect(response.status).toBe(503);
    expect(response.headers.has("location")).toBe(false);
  });

  it("API 주소가 없으면 503", async () => {
    const response = await handleProxyRequest(new Request("http://localhost:3001/api/v1/regions"), { apiBaseUrl: null, getToken: async () => null });
    expect(response.status).toBe(503);
  });
});

describe("handleProxyRequest — 영수증 가림(T12)", () => {
  const REDACTION_PATH = `/api/v1/admin/collections/${ID}/images/${ID}/redaction`;
  const sameOrigin = { origin: "http://localhost:3001", host: "localhost:3001" };

  it("variant=redacted는 보호 헤더를 그대로 두고 스트림으로 넘긴다", async () => {
    const upstream = controllableStream();
    const fetchImpl = vi.fn(async () => new Response(upstream.stream, { status: 200, headers: IMAGE_HEADERS }));
    const response = await handleProxyRequest(new Request(`http://localhost:3001${CONTENT_PATH}?variant=redacted`), { apiBaseUrl: BASE, getToken: async () => "t", fetchImpl });
    expect(response.headers.get("content-type")).toBe("image/jpeg");
    expect(response.headers.get("content-security-policy")).toBe("default-src 'none'; sandbox");
    expect(response.headers.get("x-content-type-options")).toBe("nosniff");
    expect(response.headers.get("cache-control")).toBe("private, no-store");
    const reader = response.body!.getReader();
    upstream.push([0xff, 0xd8]);
    expect(Array.from((await reader.read()).value!)).toEqual([0xff, 0xd8]);
    const [url] = fetchImpl.mock.calls[0] as unknown as [URL];
    expect(url.search).toBe("?variant=redacted");
    upstream.close();
  });

  it("PUT redaction은 본문과 토큰을 API로 넘긴다", async () => {
    const fetchImpl = vi.fn(async () => new Response("{}", { headers: { "content-type": "application/json" } }));
    const body = JSON.stringify({ boxes: [{ x: 0.1, y: 0.1, width: 0.2, height: 0.2 }], no_pii_confirmed: false, base_redaction_id: null });
    await handleProxyRequest(new Request(`http://localhost:3001${REDACTION_PATH}`, { method: "PUT", headers: { ...sameOrigin, "content-type": "application/json" }, body }), {
      apiBaseUrl: BASE,
      getToken: async () => "tok",
      fetchImpl,
    });
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [URL, RequestInit];
    expect(url.toString()).toBe(`http://127.0.0.1:8000${REDACTION_PATH}`);
    expect(init.method).toBe("PUT");
    expect(new TextDecoder().decode(init.body as Uint8Array)).toBe(body);
    expect(new Headers(init.headers).get("authorization")).toBe("Bearer tok");
  });

  it("DELETE redaction은 base_redaction_id 쿼리를 그대로 넘긴다", async () => {
    const fetchImpl = vi.fn(async () => new Response("{}", { headers: { "content-type": "application/json" } }));
    await handleProxyRequest(new Request(`http://localhost:3001${REDACTION_PATH}?base_redaction_id=${ID}`, { method: "DELETE", headers: sameOrigin }), {
      apiBaseUrl: BASE,
      getToken: async () => "tok",
      fetchImpl,
    });
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [URL, RequestInit];
    expect(url.toString()).toBe(`http://127.0.0.1:8000${REDACTION_PATH}?base_redaction_id=${ID}`);
    expect(init.method).toBe("DELETE");
  });

  it("다른 출처의 PUT·DELETE는 403(API에 가지 않는다)", async () => {
    const fetchImpl = vi.fn();
    for (const method of ["PUT", "DELETE"]) {
      const response = await handleProxyRequest(new Request(`http://localhost:3001${REDACTION_PATH}?base_redaction_id=${ID}`, { method, headers: { origin: "https://evil.example", host: "localhost:3001" }, body: method === "PUT" ? "{}" : undefined }), {
        apiBaseUrl: BASE,
        getToken: async () => "t",
        fetchImpl,
      });
      expect(response.status).toBe(403);
    }
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("409 redaction_mismatch·503 VERIFY_BUSY와 Retry-After를 그대로 돌려준다", async () => {
    const conflict = JSON.stringify({ code: "CONFLICT", details: [{ loc: ["body", "base_redaction_id"], message: "m", type: "redaction_mismatch" }] });
    let call = 0;
    const fetchImpl = vi.fn(async () => (call++ === 0 ? new Response(conflict, { status: 409, headers: { "content-type": "application/json" } }) : new Response("{}", { status: 503, headers: { "content-type": "application/json", "retry-after": "5" } })));
    const make = () => new Request(`http://localhost:3001${REDACTION_PATH}`, { method: "PUT", headers: { ...sameOrigin, "content-type": "application/json" }, body: "{}" });
    const first = await handleProxyRequest(make(), { apiBaseUrl: BASE, getToken: async () => "t", fetchImpl });
    expect(first.status).toBe(409);
    expect(await first.text()).toBe(conflict);
    const second = await handleProxyRequest(make(), { apiBaseUrl: BASE, getToken: async () => "t", fetchImpl });
    expect(second.status).toBe(503);
    expect(second.headers.get("retry-after")).toBe("5");
  });
});

describe("handleProxyRequest — 내부 경로(T05-F)", () => {
  it.each(["GET", "POST", "OPTIONS"])("%s: 다른 사이트의 요청이어도 404이고 API를 부르지 않는다", async (method) => {
    const fetchImpl = vi.fn(async () => Response.json({}));
    for (const path of ["/api/v1/internal/login-attempts", "/api/v1/%49nternal/login-attempts", "/api/v1//internal/login-attempts", `/api/v1/%${"25".repeat(9)}41`]) {
      const request = new Request(`http://localhost:3001${path}`, { method, headers: { origin: "http://evil.example", "x-internal-key": "k" } });
      const response = await handleProxyRequest(request, { apiBaseUrl: BASE, getToken: async () => "token", fetchImpl });
      expect(response.status).toBe(404);
    }
    expect(fetchImpl).not.toHaveBeenCalled();
  });
});

describe("handleProxyRequest — 공개 계산 경로의 빈도 제한 헤더(contract 5.23)", () => {
  const KEY = "k".repeat(32);
  const IP = "203.0.113.7";

  async function send(path: string, init: { method?: string; headers?: Record<string, string>; key?: string | null; ipHeader?: string; upstream?: Response } = {}) {
    const calls: { url: URL; headers: Headers }[] = [];
    const method = init.method ?? "POST";
    const response = await handleProxyRequest(
      new Request(`http://localhost:3002${path}`, {
        method,
        headers: { host: "localhost:3002", origin: "http://localhost:3002", "x-real-ip": IP, ...init.headers },
        body: method === "GET" || method === "HEAD" ? undefined : "{}",
      }),
      {
        apiBaseUrl: BASE,
        getToken: async () => "token",
        internalKey: init.key === undefined ? KEY : init.key,
        clientIpHeader: init.ipHeader ?? "x-real-ip",
        fetchImpl: async (url, request) => {
          calls.push({ url, headers: request.headers as Headers });
          return init.upstream ?? Response.json({});
        },
      },
    );
    return { response, sent: calls[0]?.headers, url: calls[0]?.url };
  }

  it.each(["/api/v1/price-check", "/api/v1/basket-comparison", "/api/v1/price%2Dcheck", "/api/v1/%62asket-comparison?x=1"])("%s의 POST에 키와 IP를 붙인다", async (path) => {
    const { sent, response } = await send(path);
    expect(response.status).toBe(200);
    expect(sent!.get("x-internal-key")).toBe(KEY);
    expect(sent!.get("x-client-ip")).toBe(IP);
    expect(sent!.has("x-real-ip")).toBe(false);
  });

  it.each([
    ["GET", "/api/v1/price-check"],
    ["HEAD", "/api/v1/price-check"],
    ["PUT", "/api/v1/basket-comparison"],
    ["DELETE", "/api/v1/basket-comparison"],
    ["GET", "/api/v1/products"],
    ["POST", "/api/v1/admin/prices"],
    ["POST", "/api/v1/price-check/x"],
    ["POST", "/api/v1/price-checks"],
    ["POST", "/api/v1/PRICE-CHECK"],
    ["POST", "/api/v1/price%252Dcheck"],
    ["POST", "/api/v1/price-check%ff"],
  ])("다른 요청에는 붙이지 않고 브라우저가 보낸 값도 버린다: %s %s", async (method, path) => {
    const { sent } = await send(path, { method, headers: { "x-internal-key": "forged", "x-client-ip": "198.51.100.1" } });
    expect(sent!.has("x-internal-key")).toBe(false);
    expect(sent!.has("x-client-ip")).toBe(false);
  });

  it("브라우저가 보낸 같은 이름의 헤더는 API에 닿지 않는다", async () => {
    const forged = { "X-Internal-Key": "forged", "X-Client-IP": "198.51.100.1", "x-forwarded-for": "198.51.100.2" };
    const { sent } = await send("/api/v1/price-check", { headers: forged });
    expect([sent!.get("x-internal-key"), sent!.get("x-client-ip")]).toEqual([KEY, IP]);
    expect(sent!.has("x-forwarded-for")).toBe(false);

    // 접속 IP를 알 수 없으면 비워 보낸다. 위조한 값으로 채우지 않는다
    const unknown = await send("/api/v1/price-check", { headers: forged, ipHeader: "" });
    expect(unknown.sent!.get("x-internal-key")).toBe(KEY);
    expect(unknown.sent!.has("x-client-ip")).toBe(false);
  });

  it("키가 없어도 요청은 진행한다", async () => {
    const { sent, response } = await send("/api/v1/basket-comparison", { key: null, headers: { "x-internal-key": "forged", "x-client-ip": "198.51.100.1" } });
    expect(response.status).toBe(200);
    expect(sent!.has("x-internal-key")).toBe(false);
    expect(sent!.has("x-client-ip")).toBe(false);
  });

  it("429의 Retry-After는 브라우저까지 가고 키와 IP는 나가지 않는다", async () => {
    const logs = (["log", "info", "warn", "error"] as const).map((name) => vi.spyOn(console, name).mockImplementation(() => undefined));
    const { response } = await send("/api/v1/price-check", {
      upstream: Response.json({ error: { code: "RATE_LIMITED" } }, { status: 429, headers: { "retry-after": "17", "cache-control": "no-store", "x-request-id": "r1", "x-internal-key": KEY, "x-client-ip": IP } }),
    });
    expect(response.status).toBe(429);
    expect([response.headers.get("retry-after"), response.headers.get("cache-control"), response.headers.get("x-request-id")]).toEqual(["17", "no-store", "r1"]);
    const visible = JSON.stringify([...response.headers]) + (await response.text());
    expect(visible).not.toContain(KEY);
    expect(visible).not.toContain(IP);
    for (const log of logs) {
      expect(log).not.toHaveBeenCalled();
      log.mockRestore();
    }
  });
});
