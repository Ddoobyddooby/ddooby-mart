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
