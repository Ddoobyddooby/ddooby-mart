import { describe, expect, it, vi } from "vitest";

import { fetchCategories, fetchRegions } from "./public-api";

const baseUrl = new URL("http://api.test");
const respond = (body: unknown, status = 200) => vi.fn<typeof fetch>().mockResolvedValue(Response.json(body, { status }));

describe("공개 API 읽기", () => {
  it("캐시·인증을 쓰지 않는다", async () => {
    const fetcher = respond({ items: [] });
    await fetchRegions({ baseUrl, fetcher });
    const [url, init] = fetcher.mock.calls[0]!;
    expect(String(url)).toBe("http://api.test/api/v1/regions");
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
  });
});
