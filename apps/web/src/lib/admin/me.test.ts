import { describe, expect, it, vi } from "vitest";

import { adminDisplayName, fetchAdminMe } from "./me";

const BASE = new URL("http://127.0.0.1:8000");

function errorBody(code: string) {
  return { error: { code, message: "x", details: [], request_id: "r1" } };
}

describe("fetchAdminMe", () => {
  it("토큰이 없으면 API를 부르지 않고 unauthenticated", async () => {
    const fetchImpl = vi.fn();
    await expect(fetchAdminMe(null, { apiBaseUrl: BASE, fetchImpl })).resolves.toEqual({ status: "unauthenticated" });
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("API 주소가 없으면 unavailable", async () => {
    await expect(fetchAdminMe("t", { apiBaseUrl: null })).resolves.toEqual({ status: "unavailable" });
  });

  it("Bearer 토큰·no-store로 /api/v1/admin/me를 부른다", async () => {
    const fetchImpl = vi.fn(async () => Response.json({ user_id: "u-1", display_name: "두비" }));
    const result = await fetchAdminMe("tok.en.value", { apiBaseUrl: BASE, fetchImpl });
    expect(result).toEqual({ status: "admin", admin: { userId: "u-1", displayName: "두비" } });
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [URL, RequestInit];
    expect(url.toString()).toBe("http://127.0.0.1:8000/api/v1/admin/me");
    expect(new Headers(init.headers).get("authorization")).toBe("Bearer tok.en.value");
    expect(init.cache).toBe("no-store");
    expect(init.redirect).toBe("manual");
  });

  it("display_name null 허용", async () => {
    const fetchImpl = async () => Response.json({ user_id: "u-1", display_name: null });
    await expect(fetchAdminMe("t", { apiBaseUrl: BASE, fetchImpl })).resolves.toEqual({
      status: "admin",
      admin: { userId: "u-1", displayName: null },
    });
  });

  it.each([
    [401, "UNAUTHORIZED", "unauthenticated"],
    [403, "FORBIDDEN", "forbidden"],
    [403, "MFA_REQUIRED", "mfa_required"],
    [401, "MFA_REQUIRED", "unauthenticated"],
    [500, "INTERNAL_ERROR", "unavailable"],
    [503, "SERVICE_UNAVAILABLE", "unavailable"],
    [404, "NOT_FOUND", "unavailable"],
  ])("%i %s → %s", async (status, code, expected) => {
    const fetchImpl = async () => Response.json(errorBody(code), { status });
    await expect(fetchAdminMe("t", { apiBaseUrl: BASE, fetchImpl })).resolves.toEqual({ status: expected });
  });

  it("리다이렉트 응답은 따라가지 않고 unavailable", async () => {
    const fetchImpl = async () => new Response(null, { status: 307, headers: { location: "http://evil.example" } });
    await expect(fetchAdminMe("t", { apiBaseUrl: BASE, fetchImpl })).resolves.toEqual({ status: "unavailable" });
  });

  it.each([
    ["본문이 JSON이 아님", new Response("<html>", { status: 200 })],
    ["user_id 없음", Response.json({ display_name: "x" })],
    ["display_name 숫자", Response.json({ user_id: "u", display_name: 1 })],
    ["배열", Response.json([])],
  ])("200이어도 형식이 다르면 unavailable: %s", async (_name, response) => {
    await expect(fetchAdminMe("t", { apiBaseUrl: BASE, fetchImpl: async () => response })).resolves.toEqual({
      status: "unavailable",
    });
  });

  it("네트워크 오류는 unavailable", async () => {
    const fetchImpl = async () => {
      throw new TypeError("fetch failed");
    };
    await expect(fetchAdminMe("t", { apiBaseUrl: BASE, fetchImpl })).resolves.toEqual({ status: "unavailable" });
  });
});

describe("adminDisplayName", () => {
  it.each([
    ["두비", "두비"],
    ["  두비 ", "두비"],
    [null, "관리자"],
    ["", "관리자"],
    ["   ", "관리자"],
  ])("%j → %s", (displayName, expected) => {
    expect(adminDisplayName({ userId: "u", displayName })).toBe(expected);
  });
});
