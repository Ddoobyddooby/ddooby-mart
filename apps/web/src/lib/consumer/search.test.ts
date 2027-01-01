import { describe, expect, it, vi } from "vitest";

import { codeFromInput, codeFromScan } from "@/lib/scan/barcode";
import { productText } from "./offer-text";
import {
  NO_CONDITIONS, emptyText, fetchGroups, hasConditions, isTooLong, loadSearch, parseSearchPage, priceText, readConditions, searchHref, type SearchPage,
} from "./search";

const AS_OF = "2026-12-23T03:00:00Z";
const after = (seconds: number) => new Date(Date.parse(AS_OF) + seconds * 1000).toISOString();
const regular = {
  sale_price: "4290", unit_price: { value: "429.00", base_quantity: "100", base_unit: "mL" }, store_count: 2,
  quantity: "1", quantity_unit: "L", pack_count: 1, observed_at: "2026-12-22T03:00:00Z", source_type: "RECEIPT",
};
const item = (id: string, extra: object = {}) => ({
  id, name: `상품 ${id}`, brand: null, origin: "국산", group_id: "g", group_name: "우유", category_code: "milk",
  quantity: "1", quantity_unit: "L", pack_count: 1, regular, on_deal: false, ...extra,
});
const body = (items: unknown[], extra: object = {}) => ({
  as_of: AS_OF, refresh_at: after(60), query_kind: "text", barcode_issue: null, items, next_cursor: null, ...extra,
});

describe("조건과 주소", () => {
  const read = (search: string) => readConditions(new URLSearchParams(search));

  it("주소 → 조건 → 주소가 그대로다", () => {
    const c = { q: "1+1 우유 & 50%", category: "milk", group: "g1" };
    const href = searchHref(c, "other");
    expect(read(href.split("?")[1]!)).toEqual(c);
    expect(new URLSearchParams(href.split("?")[1]).get("region")).toBe("other");
    expect(searchHref(NO_CONDITIONS, "dasan-jigeum")).toBe("/search");
    expect(searchHref(NO_CONDITIONS, "other")).toBe("/search?region=other");
  });

  it("공백뿐인 검색어는 조건이 아니고, 카테고리 없는 상품군은 버린다", () => {
    expect(read("q=%20%20&group=g1")).toEqual(NO_CONDITIONS);
    expect(hasConditions(read("q=+"))).toBe(false);
    expect(searchHref({ q: "", category: "", group: "g1" }, "dasan-jigeum")).toBe("/search");
  });

  it("길이는 앞뒤 공백을 빼고 글자 수로 센다", () => {
    expect(isTooLong(` ${"가".repeat(100)} `)).toBe(false);
    expect(isTooLong("가".repeat(101))).toBe(true);
    expect(isTooLong("🥛".repeat(100))).toBe(false);
  });
});

describe("응답 검사", () => {
  const first = (extra: object) => parseSearchPage(body([item("a", extra), item("b")]))!.page.items[0]!;

  it("정상 행, 가격 없는 행, 행사만 있는 행", () => {
    expect(first({}).regular).toEqual(regular);
    expect(first({ regular: null })).toMatchObject({ regular: null, on_deal: false });
    expect(first({ regular: null, on_deal: true })).toMatchObject({ regular: null, on_deal: true });
  });

  it.each([
    ["0원", { sale_price: "0" }],
    ["숫자형", { sale_price: 4290 }],
    ["음수", { sale_price: "-1" }],
    ["마트 0곳", { store_count: 0 }],
    ["시간대 없는 시각", { observed_at: "2026-12-22T03:00:00" }],
    ["모르는 출처", { source_type: "X" }],
  ])("일반가가 %s이면 그 행만 확인 불가(없다고 하지 않는다)", (_, broken) => {
    const page = parseSearchPage(body([item("a", { regular: { ...regular, ...broken } }), item("b")]))!.page;
    expect(page.items.map((i) => i.regular)).toEqual(["invalid", regular]);
  });
  it("일반가가 빠져 있어도 없음으로 보지 않는다", () => expect(first({ regular: undefined }).regular).toBe("invalid"));

  it("단위가격만 이상하면 그 줄만 빼고, 0.00은 정상이다", () => {
    const unit = (value: unknown) => first({ regular: { ...regular, unit_price: { ...regular.unit_price, value } } }).regular;
    expect(unit("NaN")).toMatchObject({ sale_price: "4290", unit_price: null });
    expect(unit("0.00")).toMatchObject({ unit_price: { value: "0.00" } });
  });

  it("수량이 없는 상품은 규격을 비운다", () => {
    expect(productText(first({ quantity: null, quantity_unit: null }))).toBe("국산");
    expect(productText(first({ quantity: "x" }))).toBe("국산");
    expect(productText(first({}))).toBe("국산 · 1L");
  });

  it("알아볼 수 없는 행은 빼고 알린다. 모두 그러면 실패", () => {
    for (const broken of [null, {}, item("a", { name: " " }), item("a", { on_deal: "yes" })]) {
      expect(parseSearchPage(body([broken, item("b")]))!.page).toMatchObject({ incomplete: true, items: [{ id: "b" }] });
      expect(parseSearchPage(body([broken]))).toBeNull();
    }
  });

  it("언제까지 보여 줄지 알 수 없으면 전체 실패", () => {
    const priceless = item("a", { regular: null });
    expect(parseSearchPage(body([item("a")]))!.ttl).toBe(60_000);
    expect(parseSearchPage(body([priceless], { refresh_at: null }))!.ttl).toBe(Infinity);
    expect(parseSearchPage(body([], { refresh_at: null }))!.page.items).toEqual([]);
    for (const extra of [{ refresh_at: null }, { refresh_at: undefined }, { refresh_at: after(-1) }, { as_of: "x" }, { query_kind: "x" }, { barcode_issue: "x" }, { next_cursor: 1 }]) {
      expect(parseSearchPage(body([item("a")], extra))).toBeNull();
    }
  });
});

describe("읽기", () => {
  const serve = (...replies: [unknown, number?][]) => {
    const fetcher = vi.fn<typeof fetch>();
    for (const [data, status = 200] of replies) fetcher.mockResolvedValueOnce(Response.json(data, { status }));
    const query = (n: number) => Object.fromEntries(new URL(String(fetcher.mock.calls[n]![0]), "http://x").searchParams);
    return { fetcher, query };
  };
  const c = { q: "a&b", category: "milk", group: "" };

  it("같은 출처로 있는 조건만 보내고 캐시·쿠키를 쓰지 않는다", async () => {
    const { fetcher, query } = serve([body([item("a")])]);
    expect(await loadSearch(c, "r", { fetcher })).toMatchObject({ kind: "ok", ttl: expect.closeTo(60_000, -2) });
    expect(String(fetcher.mock.calls[0]![0])).toMatch(/^\/api\/v1\/products\?/);
    expect(query(0)).toEqual({ region: "r", limit: "20", q: "a&b", category: "milk" });
    expect(fetcher.mock.calls[0]![1]).toMatchObject({ cache: "no-store", credentials: "omit" });
  });

  it.each([
    ["04252614", "042100005264"], // UPC-E → UPC-A
    [" 0425-2614 ", "042100005264"],
    ["12345670", "12345670"], // 1로 시작하면 EAN-8
    ["04252615", "04252615"], // 체크 숫자가 틀리면 서버가 안내한다
    ["96385074", "96385074"],
    ["036000291452", "036000291452"],
    ["880-1043-01480-9", "880-1043-01480-9"],
    ["우유 04252614", "우유 04252614"],
  ])("검색어 %s → %s 한 번만 조회한다", async (q, sent) => {
    const { fetcher, query } = serve([body([])]);
    await loadSearch({ ...c, q }, "r", { fetcher });
    expect(query(0).q).toBe(sent);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it("UPC-E는 카메라·직접 입력과 같은 번호로 조회한다", async () => {
    for (const upcE of ["04252614", "01234565", "01234531"]) {
      const { fetcher, query } = serve([body([])]);
      await loadSearch({ ...c, q: upcE }, "r", { fetcher });
      expect(query(0).q).toHaveLength(12);
      expect([codeFromInput(upcE), codeFromScan({ format: "UPCE", text: upcE })]).toEqual([query(0).q, query(0).q]);
    }
  });

  it("더 보기: 커서로 이어 읽고, 겹친 상품은 자리를 두고 새 값으로 바꾼다", async () => {
    const start = parseSearchPage(body([item("a"), item("b")], { next_cursor: "c1" }))!.page;
    const { fetcher, query } = serve([body([item("b", { regular: null }), item("c")], { refresh_at: after(5) })]);
    const result = await loadSearch(c, "r", { fetcher, after: start });
    expect(query(0).cursor).toBe("c1");
    if (result.kind !== "ok") throw new Error(result.kind);
    expect(result.page.items.map((i) => i.id)).toEqual(["a", "b", "c"]);
    expect(result.page.items[1]!.regular).toBeNull();
    expect(result.page.next_cursor).toBeNull();
    expect(result.ttl).toBeLessThan(6_000);
  });

  it("다시 읽을 때 보던 만큼 채우고, 가장 짧은 기한을 쓴다", async () => {
    const many = (from: number, n: number) => Array.from({ length: n }, (_, i) => item(`p${from + i}`));
    const { fetcher, query } = serve([body(many(0, 100), { next_cursor: "c1", refresh_at: after(5) })], [body(many(100, 40), { next_cursor: "c2" })]);
    const result = await loadSearch(c, "r", { fetcher, count: 140 });
    expect([query(0).limit, query(1).limit, query(1).cursor]).toEqual(["100", "40", "c1"]);
    expect(result).toMatchObject({ kind: "ok", ttl: expect.closeTo(5_000, -2), page: { next_cursor: "c2" } });
  });

  it("오류를 구분한다", async () => {
    const start: SearchPage = parseSearchPage(body([item("a")], { next_cursor: "c1" }))!.page;
    const kind = async (status: number, from?: SearchPage) => (await loadSearch(c, "r", { fetcher: serve([{}, status]).fetcher, after: from })).kind;
    expect(await kind(404)).toBe("region-gone");
    expect(await kind(422)).toBe("rejected");
    expect(await kind(503)).toBe("error");
    expect(await kind(400)).toBe("error"); // 처음 읽기에서 다시 처음으로 가면 끝나지 않는다
    expect(await kind(400, start)).toBe("restart");
    expect(await kind(200)).toBe("error");
  });

  it("상품군: 빈 목록과 실패를 구분하고 이상한 행만 뺀다", async () => {
    const groups = (data: unknown, status?: number) => fetchGroups("m&k", { fetcher: serve([data, status]).fetcher });
    expect(await groups({ items: [{ id: "1", name: "우유", category_code: "milk" }, { id: "2" }] })).toEqual([{ id: "1", name: "우유" }]);
    expect(await groups({ items: [] })).toEqual([]);
    expect(await groups({}, 503)).toBeNull();
    expect(await groups(null)).toBeNull();
    expect(await fetchGroups("m", { fetcher: vi.fn().mockRejectedValue(new TypeError("down")) })).toBeNull();
  });
});

describe("일반가 읽는 법", () => {
  const none = { quantity: null, quantity_unit: null, pack_count: 1 };
  const g500 = { quantity: "500", quantity_unit: "g" as const, pack_count: 1 };

  it("규격이 정해진 상품은 여러 마트일 때만 부터", () => {
    expect(priceText(g500, { ...g500, store_count: 1 })).toEqual({ amount: "", suffix: "", stores: "마트 1곳" });
    expect(priceText(g500, { ...g500, store_count: 2 })).toEqual({ amount: "", suffix: "부터", stores: "마트 2곳" });
  });

  it("규격 없는 상품은 양을 적고 부터를 붙이지 않는다(리뷰 S2-1)", () => {
    expect(priceText(none, { ...g500, store_count: 1 })).toEqual({ amount: "500g", suffix: "", stores: "마트 1곳" });
    expect(priceText(none, { ...g500, store_count: 2 })).toEqual({ amount: "500g", suffix: "", stores: "마트 2곳 중 단위가격이 가장 낮아요" });
  });

  it("규격 없는 상품인데 기록의 양을 읽을 수 없으면 금액을 보이지 않는다", () => {
    const regularOf = (product: object, record: object) =>
      parseSearchPage(body([item("a", { ...product, regular: { ...regular, ...record } })]))!.page.items[0]!.regular;
    for (const record of [{ quantity: null }, { quantity: "0" }, { quantity: undefined }, { quantity_unit: "x" }, { pack_count: 0 }]) {
      expect(regularOf(none, record)).toBe("invalid");
      expect(regularOf({}, record)).toMatchObject({ sale_price: "4290" }); // 상품 규격이 있으면 필요 없다
    }
    expect(regularOf(none, g500)).toMatchObject(g500);
  });
});

it("결과 없음 안내: 바코드 문제는 상품 이름 검색을 권한다", () => {
  const title = (kind: "text" | "barcode", issue: SearchPage["barcode_issue"], extra: object) =>
    emptyText({ query_kind: kind, barcode_issue: issue }, { ...NO_CONDITIONS, ...extra });
  for (const t of [title("barcode", "restricted", { q: "2" }), title("barcode", "invalid", { q: "2" }), title("barcode", null, { q: "2" })]) {
    expect(t.body).toContain("상품 이름으로 검색");
  }
  expect(title("barcode", null, { q: "2", category: "milk" }).title).toContain("카테고리"); // 다른 카테고리에는 있을 수 있다
  expect(title("text", null, { q: "없음" }).title).toBe("검색 결과가 없어요");
  expect(title("text", null, {}).title).toBe("등록된 상품이 없어요");
});
