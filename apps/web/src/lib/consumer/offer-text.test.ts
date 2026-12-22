import { describe, expect, it } from "vitest";

import { conditionText, periodText, productText, specText, unitPriceText } from "./offer-text";
import type { Offer } from "./public-api";

const NONE = { description: null, card_issuer: null, bundle_quantity: null, purchase_limit: null };
const terms = (price_type: Offer["price_type"], extra: Partial<Offer> & { c?: Partial<Offer["conditions"]> } = {}) =>
  conditionText({ price_type, buy_count: extra.buy_count ?? null, free_count: extra.free_count ?? null, conditions: { ...NONE, ...extra.c } });

const product: Offer["product"] = {
  id: "1", name: "흰우유", brand: null, origin: "국산", category_code: "milk", quantity: "900", quantity_unit: "mL", pack_count: 2,
};

describe("규격·단위가격", () => {
  it("규격", () => {
    expect(productText(product)).toBe("국산 · 900mL × 2");
    expect(specText({ ...product, quantity: "10", quantity_unit: "ea", pack_count: 1 })).toBe("10개입");
    expect(specText({ ...product, quantity: "1", quantity_unit: "net", pack_count: 1 })).toBe("1망");
  });

  it("단위가격은 서버 값을 그대로, 없으면 null", () => {
    expect(unitPriceText({ value: "249.00", base_quantity: "100", base_unit: "g" })).toBe("100g당 249원");
    expect(unitPriceText({ value: "1833.33", base_quantity: "1", base_unit: "ea" })).toBe("1개당 1,833.33원");
    expect(unitPriceText(null)).toBeNull();
    expect(unitPriceText({ value: "NaN", base_quantity: "1", base_unit: "ea" })).toBeNull();
  });
});

describe("조건 — 카드·수량·한도·설명이 빠지지 않는다", () => {
  it("누구나는 조건이 없는 행사가뿐", () => {
    expect(terms("PROMOTION")).toEqual({ label: "누구나", special: false, details: [] });
    expect(terms("PROMOTION", { c: { purchase_limit: 2 } }).details).toEqual(["1회 최대 2개"]);
    expect(terms("PROMOTION", { c: { description: "오후 5시부터" } })).toEqual({ label: "조건 확인", special: true, details: ["오후 5시부터"] });
  });

  it("조건부 가격", () => {
    expect(terms("MEMBER", { c: { description: "OO멤버십" } })).toEqual({ label: "회원 전용", special: true, details: ["OO멤버십"] });
    expect(terms("CARD", { c: { description: "3만원 이상", card_issuer: "가카드", purchase_limit: 1 } })).toEqual({
      label: "가카드 결제", special: true, details: ["3만원 이상", "1회 최대 1개"],
    });
    expect(terms("BULK", { c: { bundle_quantity: 2 } })).toEqual({ label: "2개 묶음", special: true, details: ["묶음 전체 가격"] });
    expect(terms("MULTIBUY", { buy_count: 2, free_count: 1 })).toEqual({ label: "2+1", special: true, details: ["2개 값"] });
    expect(terms("CLEARANCE").label).toBe("마감 할인");
  });
});

describe("행사 기간", () => {
  it("종료 제외 경계를 마지막 날로 보여 준다(KST)", () => {
    expect(periodText("2026-12-20T15:00:00Z", "2026-12-24T15:00:00Z")).toBe("12.21–12.24");
    expect(periodText("2026-12-21T15:00:00Z", "2026-12-22T15:00:00Z")).toBe("12.22 하루");
  });

  it("자정에 끝나지 않으면 시각, 해가 바뀌면 연도", () => {
    expect(periodText("2026-12-20T15:00:00Z", "2026-12-24T09:00:00Z")).toBe("12.21–12.24 18:00 전");
    expect(periodText("2026-12-21T15:00:00Z", "2026-12-22T09:00:00Z")).toBe("12.22 18:00 전");
    expect(periodText("2026-12-30T15:00:00Z", "2027-01-03T15:00:00Z")).toBe("2026.12.31–2027.01.03");
    expect(periodText("x", "y")).toBeNull();
  });
});
