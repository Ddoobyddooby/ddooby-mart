import { describe, expect, it, vi } from "vitest";

import { fetchStore, fetchStores, naverMapHref, isUnknownStore, storeInRegion } from "./stores";

const baseUrl = new URL("http://api.test");
const ID = "00000000-0000-4000-8000-000000000001";
const store = (id = ID, extra: object = {}) => ({ id, region_code: "r", name: "합성마트", address: "합성로 1", ...extra });
const page = (items: unknown[], next_cursor: string | null = null) => ({ items, next_cursor });
const replies = (...list: unknown[]) => vi.fn<typeof fetch>().mockImplementation(async () => Response.json(list.shift()));
const status = (code: number) => vi.fn<typeof fetch>().mockImplementation(async () => Response.json({}, { status: code }));

describe("마트 목록", () => {
  it("끝까지 이어 읽고, 겹친 마트는 한 번만 담는다", async () => {
    const fetcher = replies(page([store("a"), store("b")], "c&1"), page([store("b"), store("c", { address: null })]));
    const stores = await fetchStores("r&1", { baseUrl, fetcher });
    expect(stores?.map((s) => [s.id, s.address])).toEqual([["a", "합성로 1"], ["b", "합성로 1"], ["c", null]]);
    expect(fetcher.mock.calls.map(([url]) => String(url))).toEqual([
      "http://api.test/api/v1/stores?region=r%261&limit=100",
      "http://api.test/api/v1/stores?region=r%261&limit=100&cursor=c%261",
    ]);
  });

  it("없음과 실패를 구분한다. 일부만 읽히거나 커서가 끝나지 않아도 실패다", async () => {
    expect(await fetchStores("r", { baseUrl, fetcher: replies(page([])) })).toEqual([]);
    expect(await fetchStores("r", { baseUrl, fetcher: status(503) })).toBeNull();
    expect(await fetchStores("r", { baseUrl: null })).toBeNull();
    expect(await fetchStores("r", { baseUrl, fetcher: replies(page([store()], "c"), null) })).toBeNull();
    expect(await fetchStores("r", { baseUrl, fetcher: replies(page([store("a", { name: " " })])) })).toBeNull();
    const endless = vi.fn<typeof fetch>().mockImplementation(async () => Response.json(page([store()], "c")));
    expect(await fetchStores("r", { baseUrl, fetcher: endless })).toBeNull();
    expect(endless).toHaveBeenCalledTimes(10);
  });
});

describe("마트 하나", () => {
  it("없는 마트와 읽지 못한 마트를 구분하고, 마트 주소가 아니면 묻지 않는다", async () => {
    expect(await fetchStore(ID, { baseUrl, fetcher: replies(store()) })).toEqual({ kind: "ok", store: store() });
    expect(await fetchStore(ID, { baseUrl, fetcher: status(404) })).toEqual({ kind: "missing" });
    expect(await fetchStore(ID, { baseUrl, fetcher: status(503) })).toEqual({ kind: "error" });
    expect(await fetchStore(ID, { baseUrl, fetcher: replies({ id: ID }) })).toEqual({ kind: "error" });
    const fetcher = status(200);
    expect(await fetchStore("../regions", { baseUrl, fetcher })).toEqual({ kind: "missing" });
    expect(fetcher).not.toHaveBeenCalled();
  });
});

describe("지역의 마트", () => {
  it("다른 지역의 마트는 없는 마트로 본다", () => {
    const ok = { kind: "ok", store: store() } as const;
    expect(storeInRegion(ok, "r")).toBe(ok);
    expect(storeInRegion(ok, "other")).toEqual({ kind: "missing" });
    expect(storeInRegion({ kind: "error" }, "other")).toEqual({ kind: "error" });
  });
  it("이 지역에 없는 마트를 고른 주소를 가려낸다. 목록을 못 읽었거나 고르지 않았으면 아니다", () => {
    const stores = [{ id: "a" }, { id: "b" }];
    expect(isUnknownStore("c", stores)).toBe(true);
    expect(isUnknownStore("c", [])).toBe(true);
    expect(isUnknownStore("b", stores)).toBe(false);
    expect(isUnknownStore("c", null)).toBe(false);
    expect(isUnknownStore("", stores)).toBe(false);
  });
});

describe("네이버 지도 주소", () => {
  const query = (href: string) => decodeURIComponent(href.replace("https://map.naver.com/p/search/", ""));
  it("이름과 주소, 주소가 없으면 이름과 지역으로 찾는다", () => {
    expect(query(naverMapHref({ name: "합성마트", address: "합성로 1" }, "다산"))).toBe("합성마트 합성로 1");
    expect(query(naverMapHref({ name: "합성마트", address: null }, "다산"))).toBe("합성마트 다산");
  });
  it("특수 문자가 주소를 바꾸지 못한다", () => {
    const href = naverMapHref({ name: "A/B?c#d&e", address: "../x" }, "다산");
    const url = new URL(href);
    expect([url.origin, url.search, url.hash]).toEqual(["https://map.naver.com", "", ""]);
    expect(url.pathname.split("/")).toHaveLength(4);
    expect(query(href)).toBe("A/B?c#d&e ../x");
  });
});
