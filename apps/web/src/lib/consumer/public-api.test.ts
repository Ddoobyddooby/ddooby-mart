import { describe, expect, it, vi } from "vitest";

import { fetchCategories, fetchHomeDeals, fetchRegions } from "./public-api";

const baseUrl = new URL("http://api.test");
const respond = (body: unknown, status = 200) => vi.fn<typeof fetch>().mockResolvedValue(Response.json(body, { status }));

const offer = {
  price_id: "p", price_type: "PROMOTION", sale_price: "990", valid_from: "a", valid_until: "b",
  source_type: "FLYER", conditions: {}, store: {}, product: {},
};

describe("공개 API 읽기", () => {
  it("지역 코드와 3건 제한을 보내고 캐시·인증을 쓰지 않는다", async () => {
    const fetcher = respond({ items: [offer], next_cursor: null, as_of: "2026-12-22T03:00:00Z" });
    expect((await fetchHomeDeals("a&b", { baseUrl, fetcher }))?.items).toHaveLength(1);
    const [url, init] = fetcher.mock.calls[0]!;
    expect(String(url)).toBe("http://api.test/api/v1/promotions?region=a%26b&limit=3");
    expect(init?.cache).toBe("no-store");
    expect(Object.keys(init?.headers ?? {})).toEqual(["accept"]);
  });

  it("빈 목록은 실패가 아니다", async () => {
    expect(await fetchRegions({ baseUrl, fetcher: respond({ items: [] }) })).toEqual([]);
  });

  it("실패는 모두 null(예시 값으로 대신하지 않는다)", async () => {
    expect(await fetchCategories({ baseUrl: null })).toBeNull();
    expect(await fetchCategories({ baseUrl, fetcher: respond({ error: {} }, 503) })).toBeNull();
    expect(await fetchCategories({ baseUrl, fetcher: vi.fn().mockRejectedValue(new TypeError("down")) })).toBeNull();
    expect(await fetchCategories({ baseUrl, fetcher: vi.fn().mockResolvedValue(new Response("<html>")) })).toBeNull();
  });

  it("항목 하나라도 모양이 다르면 실패로 본다", async () => {
    expect(await fetchRegions({ baseUrl, fetcher: respond({ items: [{ code: "a", name: "A" }, { code: "b" }] }) })).toBeNull();
    const broken = { items: [{ ...offer, sale_price: 990 }], as_of: "x" };
    expect(await fetchHomeDeals("a", { baseUrl, fetcher: respond(broken) })).toBeNull();
    expect(await fetchHomeDeals("a", { baseUrl, fetcher: respond({ items: [offer] }) })).toBeNull();
  });
});
