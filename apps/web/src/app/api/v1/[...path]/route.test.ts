import { afterEach, expect, it, vi } from "vitest";

vi.mock("@/lib/supabase/server", () => ({ getSessionAccessToken: async () => null }));

import { POST } from "./route";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

it("환경변수의 키와 접속 IP 헤더를 계산 경로에 쓴다(contract 5.23)", async () => {
  const fetchMock = vi.fn(async (url: URL, init: RequestInit) => {
    void url;
    void init;
    return Response.json({});
  });
  vi.stubGlobal("fetch", fetchMock);
  vi.stubEnv("API_BASE_URL", "http://127.0.0.1:8002");
  vi.stubEnv("INTERNAL_API_KEY", "k".repeat(32));
  vi.stubEnv("CLIENT_IP_HEADER", "x-real-ip");
  const headers = { host: "localhost:3002", origin: "http://localhost:3002", "x-real-ip": "203.0.113.7" };
  const response = await POST(new Request("http://localhost:3002/api/v1/price-check", { method: "POST", headers, body: "{}" }));
  expect(response.status).toBe(200);
  const sent = fetchMock.mock.calls[0]?.[1].headers as Headers;
  expect([sent.get("x-internal-key"), sent.get("x-client-ip")]).toEqual(["k".repeat(32), "203.0.113.7"]);
});
