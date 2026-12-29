import { describe, expect, it } from "vitest";

import { cautionText, conditionText, openPeriodText, periodText, productText, sourceText, specText, unitPriceText } from "./offer-text";
import type { Offer } from "./deals";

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
    expect(unitPriceText({ value: "0.01", base_quantity: "100", base_unit: "g" })).toBe("100g당 0.01원");
    expect(unitPriceText({ value: "0.00", base_quantity: "100", base_unit: "g" })).toBe("100g당 0.01원 미만"); // 0원이 아니다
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

  it("자정이 아닌 시작·종료는 시각을 밝힌다", () => {
    // 12월 22일 18시~23일 0시: 하루 종일이 아니다(리뷰 S2-1)
    expect(periodText("2026-12-22T09:00:00Z", "2026-12-22T15:00:00Z")).toBe("12.22 18:00–24:00");
    expect(periodText("2026-12-21T15:00:00Z", "2026-12-22T09:00:00Z")).toBe("12.22 00:00–18:00");
    expect(periodText("2026-12-20T15:00:00Z", "2026-12-24T09:00:00Z")).toBe("12.21 00:00–12.24 18:00");
    expect(periodText("2026-12-22T09:30:15Z", "2026-12-24T15:00:00Z")).toBe("12.22 18:30–12.24 24:00");
  });

  it("초·마이크로초만 어긋나도 하루라고 하지 않는다", () => {
    expect(periodText("2026-12-21T15:00:01Z", "2026-12-22T15:00:00Z")).toBe("12.22 00:00–24:00");
    expect(periodText("2026-12-21T15:00:00.000001Z", "2026-12-22T15:00:00Z")).toBe("12.22 00:00–24:00");
    expect(periodText("2026-12-21T15:00:00Z", "2026-12-22T14:59:59Z")).toBe("12.22 00:00–23:59");
  });

  it("초는 보이지 않는다. 종료는 이르게 보이는 쪽으로 버린다", () => {
    expect(periodText("2026-12-21T15:00:00Z", "2026-12-24T13:59:01Z")).toBe("12.22 00:00–12.24 22:59");
    expect(openPeriodText(null, "2026-12-24T13:59:01Z")).toBe("2026.12.24 22:59까지");
    expect(openPeriodText("2026-12-24T13:59:59.999Z", null)).toBe("2026.12.24 22:59부터");
    expect(openPeriodText(null, "2026-12-24T15:00:01Z")).toBe("2026.12.25 00:00까지"); // 자정을 넘겼으면 전날까지가 아니다
  });

  it("같은 분 안에서 끝나면 같은 시각을 두 번 적지 않는다", () => {
    expect(periodText("2026-12-22T01:00:05Z", "2026-12-22T01:00:50Z")).toBe("12.22 10:00 1분 미만");
    expect(periodText("2026-12-21T15:00:00Z", "2026-12-21T15:00:30Z")).toBe("12.22 00:00 1분 미만");
    expect(periodText("2026-12-22T01:00:50Z", "2026-12-22T01:01:05Z")).toBe("12.22 10:00–10:01");
    expect(periodText("2026-12-22T01:00:00Z", "2026-12-23T01:00:00Z")).toBe("12.22 10:00–12.23 10:00");
  });

  it("해가 바뀌면 연도", () => {
    expect(periodText("2026-12-30T15:00:00Z", "2027-01-03T15:00:00Z")).toBe("2026.12.31–2027.01.03");
    expect(periodText("2026-12-31T09:00:00Z", "2026-12-31T15:00:00Z")).toBe("12.31 18:00–24:00");
    expect(periodText("2026-12-31T09:00:00Z", "2026-12-31T16:00:00Z")).toBe("2026.12.31 18:00–2027.01.01 01:00");
    expect(periodText("x", "y")).toBeNull();
  });
});

describe("출처와 안내", () => {
  const store = { id: "s", name: "합성마트" };
  it("전단지가 아니면 확인한 날(KST)을 붙인다", () => {
    const observed_at = "2026-12-15T15:30:00Z";
    expect(sourceText({ store, source_type: "FLYER", observed_at })).toBe("합성마트 전단지");
    expect(sourceText({ store, source_type: "RECEIPT", observed_at })).toBe("합성마트 영수증 · 2026.12.16 확인");
    expect(sourceText({ store, source_type: "PRICE_TAG", observed_at })).toBe("합성마트 가격표 · 2026.12.16 확인");
  });
  it("출처가 섞이면 전단지라고 하지 않는다", () => {
    expect(cautionText([{ source_type: "FLYER" }])).toContain("전단지");
    expect(cautionText([{ source_type: "FLYER" }, { source_type: "RECEIPT" }])).not.toContain("전단지");
  });
});
