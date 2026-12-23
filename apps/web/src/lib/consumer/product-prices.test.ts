import { describe, expect, it, vi } from "vitest";

import { openPeriodText } from "./offer-text";
import { differsText, firstTab, loadProductPrices, lowestText, missingText, parseProductPrices, tabCounts } from "./product-prices";

const AS_OF = "2026-12-23T03:00:00Z";
const LATER = "2026-12-23T04:00:00Z";
const NO_TERMS = { description: null, card_issuer: null, bundle_quantity: null, purchase_limit: null };
const price = (id: string, extra: object = {}) => ({
  price_id: id, store_id: `s-${id}`, store_name: `마트 ${id}`, price_type: "REGULAR", sale_price: "2980", regular_price: null, discount_rate: null,
  value: "298.00", quantity: "1", quantity_unit: "L", pack_count: 1, buy_count: null, free_count: null, conditions: NO_TERMS,
  observed_at: "2026-12-22T03:00:00Z", freshness: "FRESH", valid_from: null, valid_until: null, source_type: "RECEIPT", representative: true, ...extra,
});
const dear = price("b", { sale_price: "3380", value: "338.00" });
const group = (bucket: string, prices: unknown[], extra: object = {}) => ({
  bucket, sample: "SINGLE", store_count: prices.length, value: "298.00", lowest: null, highest: null, average: null, average_sale_price: null, prices, ...extra,
});
const two = (prices: unknown[] = [price("a"), dear], extra: object = {}) =>
  group("REGULAR", prices, { store_count: 2, value: null, lowest: "298.00", highest: "338.00", average: "318.00", average_sale_price: "3180", ...extra });
const promo = (id: string, extra: object = {}) =>
  price(id, { price_type: "PROMOTION", valid_from: "2026-12-20T15:00:00Z", valid_until: "2026-12-25T15:00:00Z", ...extra });
const related = (id: string, extra: object = {}) => ({
  id, name: `상품 ${id}`, brand: null, origin: "국산", group_id: "g", group_name: "우유", category_code: "milk", quantity: "2", quantity_unit: "L", pack_count: 1,
  regular: {
    sale_price: "5400", unit_price: { value: "270.00", base_quantity: "100", base_unit: "mL" }, store_count: 1,
    quantity: "2", quantity_unit: "L", pack_count: 1, observed_at: "2026-12-22T03:00:00Z", source_type: "RECEIPT",
  },
  on_deal: false, value: "270.00", differs: [], comparable: true, ...extra,
});
const list = (items: unknown[], total = items.length) => ({ total, items });
const body = (extra: object = {}) => ({
  as_of: AS_OF, refresh_at: LATER, value_kind: "UNIT_PRICE", base_quantity: "100", base_unit: "mL",
  groups: [], past: [], unit: list([]), similar: list([]), ...extra,
});
const parse = (extra: object) => parseProductPrices(body(extra))!.page;

describe("일반가 요약", () => {
  it("규격 있는 상품은 최저 행의 판매가와 서버의 평균 판매가를 쓴다", () => {
    expect(parse({ groups: [two()] }).regular).toMatchObject({ store_count: 2, stats: { by: "sale", lowest: "2980", average: "3180" }, lowest: "298.00" });
  });
  it("평균 판매가가 없으면 최저와 평균 모두 단위가격이다", () => {
    expect(parse({ groups: [two(undefined, { average_sale_price: null })] }).regular.stats).toEqual({ by: "unit", lowest: "298.00", average: "318.00" });
  });
  it("최저 행이 빠지면 남은 행을 최저로 내세우지 않는다", () => {
    const { regular } = parse({ groups: [two([price("a", { sale_price: "0" }), dear])] });
    expect(regular.items.map((p) => p.price_id)).toEqual(["b"]);
    expect(regular).toMatchObject({ incomplete: true, stats: { by: "unit", lowest: "298.00" } });
  });
  it("1곳이면 최저도 평균도 없다", () => {
    expect(parse({ groups: [group("REGULAR", [price("a")])] }).regular).toMatchObject({ store_count: 1, stats: null, lowest: null });
  });
});

describe("응답 검사", () => {
  it.each([
    ["0원", { sale_price: "0" }],
    ["NaN", { sale_price: "NaN" }],
    ["빈칸", { sale_price: "" }],
    ["숫자형", { sale_price: 2980 }],
    ["읽을 수 없는 비교 값", { value: "NaN" }],
    ["규격 없음", { quantity: null }],
    ["시간대 없는 시각", { observed_at: "2026-12-22T03:00:00" }],
    ["빈 마트 이름", { store_name: " " }],
    ["모르는 출처", { source_type: "X" }],
    ["묶음과 다른 유형", { price_type: "MEMBER" }],
  ])("%s인 행만 빠진다", (_, broken) => {
    const page = parse({ groups: [two([price("a", broken), dear])], past: [price("c", broken)] });
    expect(page.regular.items.map((p) => p.price_id)).toEqual(["b"]);
    expect(page.past).toEqual({ items: [], incomplete: true });
  });

  it("조건을 읽을 수 없는 가격은 빠진다", () => {
    const multi = promo("m", { price_type: "MULTIBUY", buy_count: 2, free_count: 1 });
    const page = parse({
      groups: [
        group("MEMBER", [promo("x", { price_type: "MEMBER" })]),
        group("MULTIBUY", [multi, { ...multi, price_id: "n", free_count: null }]),
      ],
    });
    expect(page.conditional.items.map((p) => p.price_id)).toEqual(["m"]);
    expect(page.conditional.incomplete).toBe(true);
  });

  it("단위가격을 낼 수 없는 행사는 남기고 건수에도 넣는다. 일반가와 지난 가격은 빠진다", () => {
    const net = { value: null, quantity: "1", quantity_unit: "net", sale_price: "3900", representative: false };
    const none = { sample: "NONE", store_count: 0, value: null };
    const page = parse({
      groups: [
        group("PROMOTION", [promo("a", net), promo("b", { ...net, value: undefined }), promo("c", { ...net, value: "" }), promo("d", { ...net, sale_price: "0" })], none),
        group("MEMBER", [promo("e", { ...net, price_type: "MEMBER", conditions: { ...NO_TERMS, description: "회원" } })], none),
      ],
    });
    expect(page.promotions).toMatchObject({ items: [{ price_id: "a", value: null, sale_price: "3900", quantity_unit: "net" }], incomplete: true });
    expect(tabCounts(page).deals).toBe(2);
    expect(firstTab(page)).toBe("deals");
    expect(missingText(page)?.title).toBe("지금은 행사·조건부 가격만 있어요");
    const regular = parse({ groups: [group("REGULAR", [price("a", net)])], past: [price("b", net)] });
    expect([regular.regular.items, regular.past.items]).toEqual([[], []]);
  });

  it("정상가가 없으면 할인율도 버린다", () => {
    const [none, both, zero] = parse({
      groups: [group("PROMOTION", [
        promo("a", { discount_rate: "20.0" }),
        promo("b", { regular_price: "3500", discount_rate: "14.9" }),
        promo("c", { regular_price: "2980", discount_rate: "0.0" }),
      ])],
    }).promotions.items;
    expect(none).toMatchObject({ regular_price: null, discount_rate: null });
    expect(both).toMatchObject({ regular_price: "3500", discount_rate: "14.9" });
    expect(zero).toMatchObject({ regular_price: "2980", discount_rate: null });
  });

  it("다른 상품은 읽을 수 없는 행만 빼고, 비교 안 되는 상품은 남긴다", () => {
    const { similar } = parse({
      similar: list([
        related("a", { differs: ["brand", "모름"] }),
        related("b", { value: null }),
        related("c", { value: null, comparable: false }),
        related("d", { regular: null }),
        related("e", { comparable: false }), // 비교할 수 없다면서 값이 있다
      ], 35),
    });
    expect(similar.items.map((i) => [i.id, i.value, i.differs])).toEqual([["a", "270.00", ["brand"]], ["c", null, []]]);
    expect(similar).toMatchObject({ total: 35, received: 5, incomplete: true });
  });

  it.each([
    ["표시 기한 없음", { refresh_at: null, groups: [two()] }],
    ["다른 상품만 있는데 표시 기한 없음", { refresh_at: null, unit: list([related("a")]) }],
    ["이미 지난 표시 기한", { refresh_at: "2026-12-23T02:00:00Z" }],
    ["모르는 묶음", { groups: [group("X", [])] }],
    ["되풀이된 묶음", { groups: [two(), two()] }],
    ["읽을 수 없는 기준량", { base_quantity: "0" }],
    ["받은 수보다 작은 전체 수", { unit: list([related("a")], 0) }],
  ])("%s이면 전체를 실패로 본다", (_, extra) => expect(parseProductPrices(body(extra))).toBeNull());

  it("표시할 수 있는 시간은 서버 시각의 차이다. 지난 가격만 있으면 기한이 없다", () => {
    expect(parseProductPrices(body({ groups: [two()] }))!.ttl).toBe(3_600_000);
    expect(parseProductPrices(body({ refresh_at: null, past: [price("a")] }))!.ttl).toBe(Infinity);
  });
});

describe("탭과 안내", () => {
  const all = parse({ groups: [two(), group("PROMOTION", [promo("p")]), group("CARD", [promo("q", { price_type: "CARD", conditions: { ...NO_TERMS, description: "카드 결제", card_issuer: "별이음카드" } })])], unit: list([related("a")], 4), similar: list([related("b")], 25) });
  it("건수는 행사와 조건부를 합치고, 다른 상품은 전체 수를 합친다", () => expect(tabCounts(all)).toEqual({ regular: 0, deals: 2, others: 29 }));
  it("보여 줄 것이 있는 첫 탭을 연다", () => {
    expect(firstTab(all)).toBe("regular");
    expect(firstTab(parse({ past: [price("a")] }))).toBe("regular");
    expect(firstTab(parse({ groups: [group("PROMOTION", [promo("p")])] }))).toBe("deals");
    expect(firstTab(parse({ unit: list([related("a")]) }))).toBe("others");
    expect(firstTab(parse({ refresh_at: null }))).toBeNull();
  });
  it("일반가가 없는 이유를 구분한다", () => {
    const title = (extra: object) => missingText(parse(extra))?.title;
    expect(missingText(all)).toBeNull();
    expect(title({ groups: [group("PROMOTION", [promo("p")])] })).toBe("지금은 행사 가격만 있어요");
    expect(title({ past: [price("a")] })).toBe("최근에 확인한 가격이 없어요");
    expect(title({})).toBe("아직 확인한 가격이 없어요");
    expect(title({ groups: [group("REGULAR", [price("a", { sale_price: "0" })])] })).toBe("일반가를 확인할 수 없어요");
    expect(title({ groups: [group("PROMOTION", [promo("p", { sale_price: "0" })])] })).toBe("가격을 확인할 수 없어요");
  });
  it("규격 없는 상품의 최저는 단위가격 기준임을 밝힌다", () => {
    const basis = { base_quantity: "100", base_unit: "g" } as const;
    expect(lowestText({ quantity: null }, basis)).toBe("100g당 최저");
    expect(lowestText({ quantity: "500" }, basis)).toBe("최저");
  });
  it("다른 점과 한쪽만 아는 기간을 읽는다", () => {
    expect(differsText(["brand", "origin"])).toBe("브랜드·원산지가 달라요");
    expect(differsText(["grade"])).toBe("등급이 달라요");
    expect(differsText(["storage"])).toBe("보관 방법이 달라요");
    expect(differsText([])).toBeNull();
    expect(openPeriodText(null, "2026-12-25T15:00:00Z")).toBe("2026.12.25까지");
    expect(openPeriodText(null, "2026-12-25T11:00:00Z")).toBe("2026.12.25 20:00까지");
    expect(openPeriodText("2026-12-20T15:00:00Z", null)).toBe("2026.12.21부터");
    expect(openPeriodText(null, null)).toBeNull();
  });
});

it("지역을 붙여 읽고, 404·장애·이상한 응답을 구분한다", async () => {
  const fetcher = vi.fn<typeof fetch>();
  const load = (response: Response) => {
    fetcher.mockResolvedValueOnce(response);
    return loadProductPrices("p1", "a&b", { fetcher });
  };
  expect(await load(Response.json(body()))).toMatchObject({ kind: "ok", ttl: 3_600_000 });
  expect(fetcher.mock.calls[0]).toMatchObject(["/api/v1/products/p1/prices?region=a%26b", { cache: "no-store", credentials: "omit" }]);
  expect(await load(new Response(null, { status: 404 }))).toEqual({ kind: "region-gone" });
  expect(await load(new Response(null, { status: 503 }))).toEqual({ kind: "error" });
  expect(await load(Response.json({}))).toEqual({ kind: "error" });
});
