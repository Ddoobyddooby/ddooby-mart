import { afterEach, beforeEach, expect, it, vi } from "vitest";

const setCookie = vi.fn();
vi.mock("next/headers", () => ({ cookies: async () => ({ getAll: () => [], set: setCookie }), headers: async () => new Headers() }));
vi.mock("next/navigation", () => ({
  redirect: (to: string) => {
    throw new Error(`redirect ${to}`);
  },
}));

import { loginAction } from "./actions";

const ATTEMPT = "11111111-2222-4333-8444-555555555555";
const USER = { id: "u", aud: "authenticated", app_metadata: {}, user_metadata: {}, created_at: "2026-12-01T00:00:00Z" };
let calls: string[];

/** 실제 Supabase 클라이언트를 쓰고 네트워크만 바꾼다. me: null이면 /admin/me 연결 실패 */
function network(options: { password: "right" | "wrong"; me?: [number, string] | null }) {
  calls = [];
  vi.stubGlobal("fetch", async (input: URL | string, init?: RequestInit) => {
    const { pathname } = new URL(String(input));
    calls.push(`${init?.method ?? "GET"} ${pathname}`);
    if (pathname.endsWith("/login-attempts")) return Response.json({ allowed: true, attempt_id: ATTEMPT });
    if (pathname.endsWith("/token")) {
      if (options.password === "wrong") return Response.json({ code: 400, error_code: "invalid_credentials", msg: "x" }, { status: 400 });
      return Response.json({ access_token: "a.b.c", refresh_token: "r", token_type: "bearer", expires_in: 900, user: USER });
    }
    if (pathname.endsWith("/admin/me")) {
      if (!options.me) throw new TypeError("fetch failed");
      const [status, code] = options.me;
      return Response.json({ error: { code, message: "x", details: [], request_id: "r" } }, { status });
    }
    return new Response(null, { status: 204 });
  });
}
const released = () => calls.some((call) => call.endsWith(`/${ATTEMPT}/release`));
function submit() {
  const form = new FormData();
  form.set("email", "a@example.com");
  form.set("password", "some-password");
  form.set("next", "/admin/products");
  return loginAction({ error: null, email: "" }, form);
}

beforeEach(() => {
  setCookie.mockClear();
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "http://127.0.0.1:9");
  vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "pk");
  vi.stubEnv("API_BASE_URL", "http://127.0.0.1:8");
  vi.stubEnv("INTERNAL_API_KEY", "k".repeat(32));
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

it("비관리자의 맞는 비밀번호는 틀린 비밀번호와 응답·쿠키·시도 기록이 같다", async () => {
  network({ password: "wrong" });
  const wrong = await submit();
  expect([released(), setCookie.mock.calls]).toEqual([false, []]);

  network({ password: "right", me: [403, "FORBIDDEN"] });
  expect(await submit()).toEqual(wrong);
  expect([released(), setCookie.mock.calls]).toEqual([false, []]);
  expect(calls).toContain("POST /auth/v1/logout"); // 만든 세션은 남기지 않는다
});

it.each([
  ["연결 실패", null],
  ["503", [503, "SERVICE_UNAVAILABLE"]],
] as const)("관리자인지 판정하지 못하면(%s) 기록을 지우고 들이지 않는다", async (_name, me) => {
  network({ password: "right", me: me ? [me[0], me[1]] : null });
  expect((await submit()).error).toContain("지금은 로그인할 수 없어요");
  expect([released(), setCookie.mock.calls]).toEqual([true, []]);
});

it("관리자면 판정이 끝난 뒤 기록을 지우고 쿠키를 써 다음 단계로 보낸다", async () => {
  network({ password: "right", me: [403, "MFA_REQUIRED"] });
  await expect(submit()).rejects.toThrow("redirect /admin/login?next=%2Fadmin%2Fproducts");
  expect(calls.map((call) => call.split("/").at(-1))).toEqual(["login-attempts", "token", "me", "release"]);
  expect(setCookie).toHaveBeenCalled();
  expect(setCookie.mock.calls[0]![2]).toMatchObject({ httpOnly: true, sameSite: "lax" });
});
