import { describe, expect, it } from "vitest";

import { parseOfferPage } from "@/lib/consumer/deals";
import type { Product } from "@/lib/consumer/product";
import { parseProductPrices } from "@/lib/consumer/product-prices";
import { KEEP_MS, SAVED_PRODUCTS, askedProduct, parseSaved, savedHome, savedProduct, staleKeys, visibleAt, type SavedProduct } from "./saved";

const SERVER = Date.parse("2026-12-26T03:00:00Z");
/** 이 기기의 시계는 서버보다 3시간 느리다 */
const T0 = SERVER - 3 * 3_600_000;
const HOUR = 3_600_000;
const at = (hours: number) => new Date(SERVER + hours * HOUR).toISOString();
const region = { code: "dasan", name: "다산" };
const NO_TERMS = { description: null, card_issuer: null, bundle_quantity: null, purchase_limit: null };

const offer = (id: string, hours: number) => ({
  price_id: id, price_type: "PROMOTION", sale_price: "990", unit_price: null, buy_count: null, free_count: null, conditions: NO_TERMS,
  valid_from: at(-24), valid_until: at(hours), display_until: at(hours), observed_at: at(-1), source_type: "FLYER", promotion: null, store: { id: "s", name: "마트" },
  product: { id: "x", name: "우유", brand: null, origin: null, category_code: "milk", quantity: "1", quantity_unit: "L", pack_count: 1 },
});
const home = (...offers: object[]) => savedHome(region, parseOfferPage({ as_of: at(0), items: offers, next_cursor: null })!, T0);

const product = (id: string): Product => ({ id, name: "우유", brand: null, origin: "국산", category_code: "milk", quantity: "1", quantity_unit: "L", pack_count: 1, basis: null });
const price = (id: string, type: string, until: string | null) => ({
  price_id: id, store_id: "s", store_name: "마트", price_type: type, sale_price: "2980", regular_price: null, discount_rate: null, value: "298.00",
  quantity: "1", quantity_unit: "L", pack_count: 1, buy_count: null, free_count: null,
  conditions: type === "MEMBER" ? { ...NO_TERMS, description: "회원" } : NO_TERMS,
  observed_at: at(-24), freshness: "FRESH", valid_from: null, valid_until: until, source_type: "RECEIPT", representative: true,
});
const GROUPS = [
  { bucket: "REGULAR", store_count: 1, prices: [price("r1", "REGULAR", null), price("r2", "REGULAR", at(5))] },
  { bucket: "PROMOTION", store_count: 1, prices: [price("p", "PROMOTION", at(48))] },
  { bucket: "MEMBER", store_count: 1, prices: [price("m1", "MEMBER", at(48)), price("m2", "MEMBER", at(1)), price("m3", "MEMBER", null)] },
];
const none = { total: 0, items: [] };
const parsed = parseProductPrices({ as_of: at(0), refresh_at: at(2), base_quantity: "100", base_unit: "mL", groups: GROUPS, past: [], unit: none, similar: none })!;
const milk = (id = "a", askedAt = T0) => savedProduct(product(id), region, parsed, askedAt);
const ids = (s: SavedProduct | undefined) => [...s!.regular, ...s!.deals].map((row) => row.price.price_id);

describe("표시 기한", () => {
  it("홈 할인: 서버의 display_until을 기기 시각으로 바꿔 그 순간부터 숨긴다", () => {
    const saved = [home(offer("a", 1), offer("b", 5))];
    const shown = (now: number) => visibleAt(saved, now).home!.deals.map((row) => row.price.price_id);
    expect(shown(T0 + HOUR - 1)).toEqual(["a", "b"]);
    expect(shown(T0 + HOUR)).toEqual(["b"]);
    expect(shown(T0 + 5 * HOUR)).toEqual([]);
    expect(visibleAt(saved, T0).nextAt).toBe(T0 + HOUR);
    expect(visibleAt(saved, T0 + HOUR)).toMatchObject({ nextAt: T0 + 5 * HOUR, trimmed: new Set(["home"]) });
    expect(visibleAt(saved, T0 + 5 * HOUR).nextAt).toBe(T0 + KEEP_MS);
  });

  it("상품: 종료 시각을 지키고, 행사가가 아닌 할인은 응답 전체의 기한도 지킨다", () => {
    const shown = (hours: number) => ids(visibleAt([milk()], T0 + hours * HOUR).products[0]);
    expect(shown(0)).toEqual(["r1", "r2", "p", "m1", "m2", "m3"]);
    expect(shown(1)).toEqual(["r1", "r2", "p", "m1", "m3"]);
    expect(shown(2)).toEqual(["r1", "r2", "p"]);
    expect(shown(5)).toEqual(["r1", "p"]);
    expect(shown(48)).toEqual(["r1"]);
  });
});

describe("지난 가격", () => {
  const seen = (id: string, hours: number, until: string | null = null) => ({ ...price(id, "REGULAR", until), observed_at: at(hours) });
  const page = (current: object[], past: object[]) =>
    parseProductPrices({
      as_of: at(0), refresh_at: at(2), base_quantity: "100", base_unit: "mL", unit: none, similar: none, past,
      groups: [{ bucket: "REGULAR", store_count: current.length, prices: current }],
    })!;
  const saved = savedProduct(product("a"), region, page([seen("new", -24), seen("soon", -165), seen("ends", -165, at(5))], [seen("old", -200)]), T0);
  const names = (now: number) => {
    const { regular, past } = visibleAt([saved], now).products[0]!;
    return [regular, past].map((rows) => rows.map((row) => row.price.price_id));
  };

  it("관측 168시간 정각까지는 일반가, 지나면 숨기지 않고 지난 가격으로 옮긴다(최근 관측순)", () => {
    expect(names(T0)).toEqual([["new", "soon", "ends"], ["old"]]);
    expect(names(T0 + 3 * HOUR)).toEqual([["new", "soon", "ends"], ["old"]]);
    expect(names(T0 + 3 * HOUR + 1)).toEqual([["new"], ["soon", "ends", "old"]]);
  });

  it("열어 둔 화면이 옮길 때를 알 수 있고, 종료 시각은 지난 가격에서도 지킨다", () => {
    expect(visibleAt([saved], T0).nextAt).toBe(T0 + 3 * HOUR + 1);
    expect(visibleAt([saved], T0 + 3 * HOUR + 1).nextAt).toBe(T0 + 5 * HOUR);
    expect(names(T0 + 5 * HOUR)).toEqual([["new"], ["soon", "old"]]);
    expect(visibleAt([saved], T0 + KEEP_MS).products).toEqual([]);
  });
});

describe("7일과 시계", () => {
  it("7일이 되는 순간부터 보이지 않고 지운다", () => {
    expect(visibleAt([milk()], T0 + KEEP_MS - 1).products).toHaveLength(1);
    expect(visibleAt([milk()], T0 + KEEP_MS).products).toEqual([]);
    expect(staleKeys([milk()], T0 + KEEP_MS - 1, false)).toEqual([]);
    expect(staleKeys([milk()], T0 + KEEP_MS, false)).toEqual(["product:a"]);
  });

  it("기기 시계가 저장한 때보다 앞이면 보이지 않는다. 읽기만으로는 지우지 않고 새로 저장할 때 지운다", () => {
    expect(visibleAt([milk(), home(offer("a", 1))], T0 - 1)).toMatchObject({ home: null, products: [] });
    expect(staleKeys([milk()], T0 - 1, false)).toEqual([]);
    expect(staleKeys([milk()], T0 - 1, true)).toEqual(["product:a"]);
  });
});

describe("자르기와 검사", () => {
  it("상품은 최근 20개만 남기고 홈 할인은 세지 않는다", () => {
    const products = Array.from({ length: SAVED_PRODUCTS + 2 }, (_, i) => milk(`p${i}`, T0 + i));
    expect(staleKeys([home(), ...products], T0 + HOUR, true).sort()).toEqual(["product:p0", "product:p1"]);
    expect(visibleAt(products, T0 + HOUR).products[0]!.product.id).toBe("p21");
  });

  it("저장했다 꺼내도 같은 값이다", () => {
    expect(parseSaved(structuredClone(milk()))).toEqual(milk());
    expect(parseSaved(structuredClone(home(offer("a", 1))))).toEqual(home(offer("a", 1)));
  });

  it.each([
    ["빈 값", null],
    ["모르는 종류", { ...milk(), kind: "x" }],
    ["다른 상품의 key", { ...milk(), key: "product:b" }],
    ["저장한 때 없음", { ...milk(), saved_at: undefined }],
    ["확인 시각이 이상함", { ...milk(), as_of: "어제" }],
    ["지역 없음", { ...milk(), region: null }],
    ["0원", { ...milk(), regular: [{ price: { ...price("a", "REGULAR", null), sale_price: "0" }, hide_at: null }] }],
    ["할인 자리에 일반가", { ...milk(), deals: [{ price: price("a", "REGULAR", null), hide_at: null }] }],
    ["기한이 숫자가 아님", { ...milk(), regular: [{ price: price("a", "REGULAR", null), hide_at: "내일" }] }],
    ["홈 할인의 유형이 이상함", { ...home(), deals: [{ price: { ...offer("a", 1), price_type: "X" }, hide_at: T0 }] }],
  ])("손상된 사본은 버린다: %s", (_, value) => {
    expect(parseSaved(value)).toBeNull();
    if (value) expect(staleKeys([value], T0, false)).toEqual([value.key]);
  });
});

describe("주소", () => {
  it("상품 상세만 상품을 가리키고 지역은 온라인 화면과 같은 규칙이다", () => {
    expect(askedProduct({ pathname: "/products/AB-1", search: "?region=x" })).toEqual({ id: "ab-1", regionCode: "x" });
    expect(askedProduct({ pathname: "/products/ab-1/", search: "" })).toEqual({ id: "ab-1", regionCode: "dasan-jigeum" });
    for (const pathname of ["/", "/products", "/products/a/b", "/search"]) expect(askedProduct({ pathname, search: "" })).toBeNull();
  });
});
