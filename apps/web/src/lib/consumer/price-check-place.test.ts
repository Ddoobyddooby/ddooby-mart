import { describe, expect, it } from "vitest";

import type { CheckDraft } from "./price-check";
import { backToInput, checkHref, isScanForCheck, openResult, recallDraft, scanHref } from "./price-check-place";

const DRAFT: CheckDraft = { amount: "3080", quantity: "", unit: "kg" };
const REGION = "dasan-jigeum";

/** 방문 기록이 있는 브라우저 */
function browser(...urls: string[]) {
  const entries = urls.map((url) => ({ url, state: { __NA: true } as unknown }));
  let at = entries.length - 1;
  const win = {
    get location() {
      const { pathname, search } = new URL(entries[at]!.url, "http://web.test");
      return { pathname, search };
    },
    history: {
      get state() {
        return entries[at]!.state;
      },
      replaceState(state: unknown, _: string, url?: string | URL | null) {
        entries[at] = { url: String(url ?? entries[at]!.url), state: structuredClone(state) };
      },
      pushState(state: unknown, _: string, url?: string | URL | null) {
        entries.splice(++at, Infinity, { url: String(url), state: structuredClone(state) });
      },
      back: () => void at--,
    },
  };
  return { win, entries, urls: () => entries.map((e) => e.url), at: () => at };
}

describe("가격 체크의 방문 기록", () => {
  it("결과는 한 칸 쌓이고, 돌아온 입력 화면과 결과에서 모두 입력값을 안다", () => {
    const b = browser("/price-check", checkHref("a", REGION));
    expect(recallDraft("a", b.win)).toBeNull();
    openResult("a", REGION, DRAFT, b.win);
    expect(b.urls()).toEqual(["/price-check", "/price-check?product=a", "/price-check?product=a&step=result"]);
    expect(recallDraft("a", b.win)).toEqual(DRAFT);
    backToInput("a", REGION, b.win);
    expect([b.at(), recallDraft("a", b.win)]).toEqual([1, DRAFT]);
  });

  it("입력한 금액은 주소에도 방문 기록에도 남지 않는다", () => {
    const b = browser(checkHref("a", REGION));
    openResult("a", REGION, { amount: "7654321", quantity: "8.765", unit: "g" }, b.win);
    expect(JSON.stringify(b.entries)).not.toMatch(/7654321|8\.765/);
  });

  it("Next가 방문 기록에 둔 값을 지우지 않는다", () => {
    const b = browser(checkHref("a", REGION));
    openResult("a", REGION, DRAFT, b.win);
    expect(b.entries[0]!.state).toMatchObject({ __NA: true, priceCheck: { productId: "a" } });
  });

  it("다시 비교해도 기록이 늘지 않고 새 값으로 바뀐다", () => {
    const b = browser(checkHref("a", REGION));
    openResult("a", REGION, DRAFT, b.win);
    openResult("a", REGION, DRAFT, b.win); // 연타
    expect(b.urls()).toHaveLength(2);
    backToInput("a", REGION, b.win);
    openResult("a", REGION, { ...DRAFT, amount: "2980" }, b.win);
    expect([b.urls().length, recallDraft("a", b.win)?.amount]).toEqual([2, "2980"]);
  });

  it("다른 상품이나 새로 연 같은 상품에는 이어지지 않는다", () => {
    const b = browser(checkHref("a", REGION));
    openResult("a", REGION, DRAFT, b.win);
    expect(recallDraft("b", b.win)).toBeNull();
    expect(recallDraft("a", browser(checkHref("a", REGION)).win)).toBeNull();
    // 화면이 바뀌는 중이라 주소가 아직 앞 화면이다
    b.win.history.replaceState(b.win.history.state, "", "/products/a");
    expect(recallDraft("a", b.win)).toBeNull();
    // 상품 값이 같아도 가격 체크 화면이 아니면 읽지 않는다
    b.win.history.replaceState(b.win.history.state, "", "/price-check/scan?product=a");
    expect(recallDraft("a", b.win)).toBeNull();
  });

  it("결과 주소를 바로 열었으면 뒤로 가지 않고 입력 주소로 바꾼다", () => {
    const b = browser("/events", "/price-check?product=a&step=result");
    openResult("a", REGION, DRAFT, b.win);
    backToInput("a", REGION, b.win);
    expect([b.at(), b.urls()]).toEqual([1, ["/events", "/price-check?product=a"]]);
    expect(recallDraft("a", b.win)).toEqual(DRAFT);
  });

  it("다른 화면으로 떠난 뒤에는 쌓지 않는다", () => {
    const b = browser("/search");
    openResult("a", REGION, DRAFT, b.win);
    expect(b.urls()).toEqual(["/search"]);
  });

  it("지역을 이어 붙인다", () => {
    const b = browser(checkHref("a", "other"));
    openResult("a", "other", DRAFT, b.win);
    expect(b.urls()).toEqual(["/price-check?product=a&region=other", "/price-check?product=a&step=result&region=other"]);
    expect(scanHref("other")).toBe("/price-check/scan?for=check&region=other");
  });
});

it("검색창에서 연 스캔과 가격 체크에서 연 스캔을 구분한다", () => {
  expect(isScanForCheck(Object.fromEntries(new URL(scanHref(REGION), "http://web.test").searchParams))).toBe(true);
  expect(isScanForCheck({ region: "other" })).toBe(false);
});
