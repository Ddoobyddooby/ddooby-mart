import { describe, expect, it, vi } from "vitest";

import { callAdminApi, parseErrorBody } from "@/lib/admin/api";

const BASE = new URL("http://api.internal:8000");
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

function setup(response: Response | Error = json(200, { ok: true }), token: string | null = "tok-123") {
  const fetchImpl = vi.fn<(input: URL, init: RequestInit) => Promise<Response>>(async () => {
    if (response instanceof Error) throw response;
    return response;
  });
  const getToken = vi.fn(async () => token);
  return { fetchImpl, getToken, deps: { apiBaseUrl: BASE, getToken, fetchImpl } };
}

describe("callAdminApi 요청 구성", () => {
  it("관리자 경로에 토큰·최소 헤더·no-store·manual redirect로 보낸다", async () => {
    const { fetchImpl, deps } = setup(json(201, { id: "x" }));
    const result = await callAdminApi({ method: "POST", path: "/api/v1/admin/regions", body: { code: "a", name: "b" } }, deps);
    expect(result).toEqual({ ok: true, status: 201, data: { id: "x" } });

    const [url, init] = fetchImpl.mock.calls[0]!;
    expect(url.toString()).toBe("http://api.internal:8000/api/v1/admin/regions");
    expect(init.method).toBe("POST");
    expect(init.cache).toBe("no-store");
    expect(init.redirect).toBe("manual");
    expect(init.body).toBe('{"code":"a","name":"b"}');
    const headers = init.headers as Headers;
    expect(headers.get("authorization")).toBe("Bearer tok-123");
    expect(headers.get("content-type")).toBe("application/json");
    expect(headers.get("accept")).toBe("application/json");
    expect(headers.get("x-request-id")).toMatch(/^[a-f0-9]{32}$/);
    expect(headers.get("cookie")).toBeNull();
    expect(headers.get("host")).toBeNull();
    expect([...headers.keys()].sort()).toEqual(["accept", "authorization", "content-type", "x-request-id"]);
  });

  it("DELETE(바코드·별칭 떼기, T07): 본문 없이 보내고 204 빈 응답은 data null", async () => {
    const { fetchImpl, deps } = setup(new Response(null, { status: 204 }));
    const path = "/api/v1/admin/products/11111111-1111-4111-8111-111111111111/barcodes/22222222-2222-4222-8222-222222222222";
    const result = await callAdminApi({ method: "DELETE", path }, deps);
    expect(result).toEqual({ ok: true, status: 204, data: null });
    const [, init] = fetchImpl.mock.calls[0]!;
    expect(init.method).toBe("DELETE");
    expect(init.body).toBeUndefined();
    expect((init.headers as Headers).get("authorization")).toBe("Bearer tok-123");
  });

  it("쿼리: undefined 값은 빼고 인코딩한다", async () => {
    const { fetchImpl, deps } = setup(json(200, {}));
    await callAdminApi(
      { method: "GET", path: "/api/v1/admin/stores", query: { active: "false", limit: "20", cursor: "a+b/c=", region_id: undefined } },
      deps,
    );
    const [url, init] = fetchImpl.mock.calls[0]!;
    expect(url.searchParams.get("cursor")).toBe("a+b/c=");
    expect(url.searchParams.has("region_id")).toBe(false);
    expect(url.searchParams.get("active")).toBe("false");
    expect(init.body).toBeUndefined();
    expect((init.headers as Headers).get("content-type")).toBeNull();
  });

  it("관리자 경로가 아니거나 경로 조작이면 보내지 않는다", async () => {
    for (const path of ["/api/v1/regions", "/api/v1/admin/../regions", "/api/v1/admin/stores/%2e%2e", "/api/v1/admin//x", "http://evil/api/v1/admin/x"]) {
      const { fetchImpl, getToken, deps } = setup();
      const result = await callAdminApi({ method: "GET", path }, deps);
      expect(result, path).toEqual({ ok: false, status: null, error: null });
      expect(fetchImpl).not.toHaveBeenCalled();
      expect(getToken).not.toHaveBeenCalled();
    }
  });

  it("세션 토큰이 없으면 API를 부르지 않고 401", async () => {
    const { fetchImpl, deps } = setup(json(200, {}), null);
    const result = await callAdminApi({ method: "GET", path: "/api/v1/admin/regions" }, deps);
    expect(result).toEqual({ ok: false, status: 401, error: { code: "UNAUTHORIZED", details: [] } });
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("API_BASE_URL이 없으면 unavailable", async () => {
    const { fetchImpl, getToken } = setup();
    const result = await callAdminApi({ method: "GET", path: "/api/v1/admin/regions" }, { apiBaseUrl: null, getToken, fetchImpl });
    expect(result.ok).toBe(false);
    expect(fetchImpl).not.toHaveBeenCalled();
  });
});

describe("callAdminApi 응답 처리", () => {
  it("오류 본문에서 code·details만 꺼낸다", async () => {
    const body = {
      error: { code: "CONFLICT", message: "중복", details: [{ loc: ["body", "name"], message: "dup", type: "conflict" }], request_id: "r" },
    };
    const { deps } = setup(json(409, body));
    const result = await callAdminApi({ method: "PATCH", path: "/api/v1/admin/stores/abc", body: { name: "x" } }, deps);
    expect(result).toEqual({
      ok: false,
      status: 409,
      error: { code: "CONFLICT", details: [{ loc: ["body", "name"], message: "dup", type: "conflict" }] },
    });
  });

  it("네트워크 오류·리다이렉트는 status null", async () => {
    expect(await callAdminApi({ method: "GET", path: "/api/v1/admin/regions" }, setup(new TypeError("fail")).deps)).toEqual({
      ok: false,
      status: null,
      error: null,
    });
    const redirect = new Response(null, { status: 307, headers: { location: "http://elsewhere" } });
    expect((await callAdminApi({ method: "GET", path: "/api/v1/admin/regions" }, setup(redirect).deps)).ok).toBe(false);
  });

  it("JSON이 아닌 오류 본문은 error null, status 유지", async () => {
    const { deps } = setup(new Response("<html>", { status: 502 }));
    expect(await callAdminApi({ method: "GET", path: "/api/v1/admin/regions" }, deps)).toEqual({ ok: false, status: 502, error: null });
  });

  it("parseErrorBody: 모양이 틀린 details 항목은 버린다", () => {
    expect(parseErrorBody({ error: { code: "X", details: [{ loc: "body" }, { loc: [{}] }, null, { loc: ["body", 0] }] } })).toEqual({
      code: "X",
      details: [{ loc: ["body", 0], message: "", type: "" }],
    });
    expect(parseErrorBody({ error: { details: [] } })).toBeNull();
    expect(parseErrorBody("x")).toBeNull();
  });
});

describe("parseErrorBody: 바코드 409 product_id(T07 계약 보완 1)", () => {
  it("details 항목의 product_id는 UUID일 때만 꺼낸다", () => {
    const id = "55555555-5555-4555-8555-555555555555";
    const body = parseErrorBody({
      error: {
        code: "CONFLICT",
        message: "m",
        details: [
          { loc: ["body", "code"], type: "duplicate", message: "x", product_id: id },
          { loc: ["body", "code"], type: "duplicate", message: "x", product_id: "javascript:alert(1)" },
          { loc: ["body", "code"], type: "duplicate", message: "x", product_id: 3 },
        ],
      },
    });
    expect(body?.details.map((detail) => detail.productId)).toEqual([id, undefined, undefined]);
  });
});
