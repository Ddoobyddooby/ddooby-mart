import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const createServerClient = vi.hoisted(() => vi.fn(() => ({ auth: { getSession: vi.fn().mockResolvedValue({}) } })));
vi.mock("@supabase/ssr", () => ({ createServerClient }));
vi.mock("@/lib/env", () => ({ getSupabasePublicEnv: () => ({ url: "http://supabase.test", publishableKey: "pk" }) }));

import { config, proxy } from "./proxy";

const visit = (path: string) => proxy(new NextRequest(`http://web.test${path}`, { headers: { cookie: "sb-auth=1" } }));
const matches = (path: string) => config.matcher.some((m) => !m.includes(":path") && new RegExp(`^${m}$`).test(path));

describe("proxy", () => {
  beforeEach(() => createServerClient.mockClear());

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
