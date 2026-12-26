import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const createServerClient = vi.hoisted(() => vi.fn(() => ({ auth: { getSession: vi.fn().mockResolvedValue({}) } })));
vi.mock("@supabase/ssr", () => ({ createServerClient }));
vi.mock("@/lib/env", () => ({
  getSupabasePublicEnv: () => ({ url: "http://supabase.test", publishableKey: "pk" }),
  getApiBaseUrl: () => new URL("http://api.test"),
}));
const api = vi.fn<typeof fetch>();
vi.stubGlobal("fetch", api);

import { config, proxy } from "./proxy";

const visit = (path: string, headers = {}) => proxy(new NextRequest(`http://web.test${path}`, { headers: { cookie: "sb-auth=1", ...headers } }));
const matches = (path: string) => config.matcher.some((m) => !m.includes(":path") && new RegExp(`^${m}$`).test(path));

describe("proxy", () => {
  beforeEach(() => {
    createServerClient.mockClear();
    api.mockReset();
  });

  it("소비자 화면: CSP만 붙이고 관리자 세션을 읽지 않는다", async () => {
    for (const path of ["/", "/?region=x", "/events", "/products/a", "/products/foo.bar", "/administrator"]) {
      const response = await visit(path);
      const csp = response.headers.get("content-security-policy");
      expect(csp).toContain("connect-src 'self';");
      expect(csp).not.toContain("supabase.test");
      // Next.js가 nonce를 읽는 요청 헤더에도 같은 값이 간다
      expect(response.headers.get("x-middleware-request-content-security-policy")).toBe(csp);
      expect(response.headers.get("set-cookie")).toBeNull();
      expect(response.headers.get("x-robots-tag")).toBeNull();
    }
    expect(createServerClient).not.toHaveBeenCalled();
  });

  it("없는 상품·마트의 문서만 404. 화면은 그대로 그리고(CSP 유지) 화면 안 이동은 건드리지 않는다", async () => {
    const id = "00000000-0000-4000-8000-000000000001";
    api.mockImplementation(async () => new Response(null, { status: 404 }));
    for (const path of [`/products/${id}`, `/stores/${id}?region=x`, "/events/bad"]) {
      const response = await visit(path, { "sec-fetch-dest": "document" });
      expect(response.status).toBe(404);
      expect(response.headers.get("x-middleware-next")).toBe("1");
      expect(response.headers.get("x-middleware-request-content-security-policy")).toBe(response.headers.get("content-security-policy"));
    }
    expect((await visit(`/products/${id}`)).status).toBe(404); // 검색 로봇은 sec-fetch-dest를 보내지 않는다
    // 서비스 워커가 다시 보낸 문서 요청
    expect((await visit(`/products/${id}`, { "sec-fetch-dest": "empty", accept: "text/html,*/*;q=0.8" })).status).toBe(404);
    api.mockClear();
    expect((await visit(`/products/${id}`, { "sec-fetch-dest": "empty", accept: "*/*" })).status).toBe(200);
    expect(api).not.toHaveBeenCalled();
    api.mockImplementation(async () => new Response(null, { status: 503 }));
    expect((await visit(`/products/${id}`)).status).toBe(200);
  });

  it("관리자 화면: 세션 갱신·no-store·noindex·관리자 CSP 유지", async () => {
    const response = await visit("/admin/prices");
    expect(createServerClient).toHaveBeenCalledTimes(1);
    expect(response.headers.get("content-security-policy")).toContain("connect-src 'self' http://supabase.test;");
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(response.headers.get("x-robots-tag")).toBe("noindex, nofollow");
  });

  it("관리자 API: 세션만 갱신하고 CSP는 붙이지 않는다", async () => {
    const response = await visit("/api/v1/admin/me");
    expect(createServerClient).toHaveBeenCalledTimes(1);
    expect(response.headers.get("content-security-policy")).toBeNull();
  });

  it("matcher: 공개 API·Next 내부 경로는 거치지 않는다", () => {
    for (const path of ["/", "/region", "/products/abc", "/products/foo.bar", "/products/a.png"]) expect(matches(path)).toBe(true);
    for (const path of ["/api/v1/regions", "/_next/static/a.js", "/_next/image"]) expect(matches(path)).toBe(false);
  });
});
