import { describe, expect, it, vi } from "vitest";

import { clientIpFrom, failureText, guardAttempt, verdictOf, type Verdict } from "./login-attempts";

const ID = "11111111-2222-4333-8444-555555555555";
const KEY = "k".repeat(32);
const BASE = new URL("http://127.0.0.1:8000");
const INPUT = { purpose: "PASSWORD", email: "a@example.com", clientIp: "203.0.113.7" } as const;

function setup(first: () => Response | Promise<Response>, verdict: Verdict | Error = "ok") {
  const order: string[] = [];
  const fetchImpl = vi.fn(async (url: URL, init: RequestInit) => {
    void init;
    order.push(url.pathname.replace("/api/v1/internal/login-attempts", "") || "record");
    return url.pathname.endsWith("/release") ? new Response(null, { status: 204 }) : first();
  });
  const check = vi.fn(async () => {
    order.push("check");
    if (verdict instanceof Error) throw verdict;
    return verdict;
  });
  return { order, fetchImpl, check, deps: { apiBaseUrl: BASE, key: KEY, fetchImpl } };
}
const allowed = () => Response.json({ allowed: true, attempt_id: ID });

describe("guardAttempt", () => {
  it("기록 → 확인 → 지우기 순서이고, 계약의 본문과 키를 보낸다", async () => {
    const t = setup(allowed);
    await expect(guardAttempt(INPUT, t.check, t.deps)).resolves.toEqual({ kind: "ok" });
    expect(t.order).toEqual(["record", "check", `/${ID}/release`]);
    const init = t.fetchImpl.mock.calls[0]![1];
    expect(JSON.parse(String(init.body))).toEqual({ purpose: "PASSWORD", email: "a@example.com", client_ip: "203.0.113.7" });
    for (const [, sent] of t.fetchImpl.mock.calls) expect(new Headers(sent.headers).get("x-internal-key")).toBe(KEY);
  });

  it("틀리면 기록을 남긴다", async () => {
    const t = setup(allowed, "wrong");
    await expect(guardAttempt(INPUT, t.check, t.deps)).resolves.toEqual({ kind: "wrong" });
    expect(t.order).toEqual(["record", "check"]);
  });

  it.each([["판정 못 함", "undecided" as const], ["예외", new Error("down")]])("Auth 장애(%s)면 기록을 지운다", async (_name, verdict) => {
    const t = setup(allowed, verdict);
    await expect(guardAttempt(INPUT, t.check, t.deps)).resolves.toEqual({ kind: "undecided" });
    expect(t.order.at(-1)).toBe(`/${ID}/release`);
  });

  it("막히면 확인하지 않고 남은 시간을 준다", async () => {
    const t = setup(() => Response.json({ allowed: false, retry_after_seconds: 61 }));
    await expect(guardAttempt(INPUT, t.check, t.deps)).resolves.toEqual({ kind: "blocked", seconds: 61 });
    expect(t.check).not.toHaveBeenCalled();
  });

  it.each([
    ["401", () => Response.json({}, { status: 401 })],
    ["503", () => Response.json({}, { status: 503 })],
    ["리다이렉트", () => new Response(null, { status: 307, headers: { location: "http://evil.example" } })],
    ["JSON 아님", () => new Response("<html>")],
    ["null", () => Response.json(null)],
    ["id 형식 오류", () => Response.json({ allowed: true, attempt_id: "../x" })],
    ["연결 실패", () => Promise.reject(new TypeError("fetch failed"))],
  ])("내부 경로가 답하지 않으면(%s) 확인하지 않는다", async (_name, first) => {
    const t = setup(first);
    await expect(guardAttempt(INPUT, t.check, t.deps)).resolves.toEqual({ kind: "unavailable" });
    expect(t.check).not.toHaveBeenCalled();
  });

  it("키나 주소가 없으면 부르지도 확인하지도 않는다", async () => {
    const t = setup(allowed);
    for (const missing of [{ key: null }, { apiBaseUrl: null }]) {
      await expect(guardAttempt(INPUT, t.check, { ...t.deps, ...missing })).resolves.toEqual({ kind: "unavailable" });
    }
    expect(t.fetchImpl).not.toHaveBeenCalled();
    expect(t.check).not.toHaveBeenCalled();
  });

  it("지우지 못해도 맞은 결과는 그대로", async () => {
    const t = setup(allowed);
    const fetchImpl = async (url: URL, init: RequestInit) => {
      if (url.pathname.endsWith("/release")) throw new TypeError("fetch failed");
      return t.fetchImpl(url, init);
    };
    await expect(guardAttempt(INPUT, t.check, { ...t.deps, fetchImpl })).resolves.toEqual({ kind: "ok" });
  });
});

describe("clientIpFrom", () => {
  it.each([
    ["203.0.113.7", "203.0.113.7"],
    [" 2001:db8::1 ", "2001:db8::1"],
    ["203.0.113.7, 10.0.0.1", null],
    ["fe80::1%en0", null],
    ["203.0.113.7:443", null],
    ["unknown", null],
    ["", null],
  ])("%s → %s", (value, expected) => {
    expect(clientIpFrom(new Headers({ "x-real-ip": value }), "x-real-ip")).toBe(expected);
  });
  it("설정하지 않은 헤더는 읽지 않는다", () => {
    const headers = new Headers({ "x-forwarded-for": "203.0.113.7" });
    for (const name of [undefined, "", "x-real-ip", "x-real-ip, x-forwarded-for"]) expect(clientIpFrom(headers, name)).toBeNull();
  });
});

it("verdictOf: 한도·서버 오류·연결 실패는 틀린 것이 아니다", () => {
  expect(verdictOf(null)).toBe("ok");
  expect([400, 403, 422].map((status) => verdictOf({ status }))).toEqual(["wrong", "wrong", "wrong"]);
  expect([undefined, 0, 429, 500, 503].map((status) => verdictOf({ status }))).toEqual(Array(5).fill("undecided"));
});

it("failureText: 남은 시간은 올림한 분", () => {
  expect(failureText({ kind: "blocked", seconds: 61 }, "x")).toContain("2분 뒤");
  expect(failureText({ kind: "blocked", seconds: 1 }, "x")).toContain("1분 뒤");
  expect(failureText({ kind: "wrong" }, "틀림")).toBe("틀림");
});
