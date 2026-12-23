import { describe, expect, it } from "vitest";

import { DEFAULT_REGION_CODE } from "./region";
import { NO_CONDITIONS } from "./search";
import { PLACE_MAX, placeKey, readPlace, savePlace } from "./search-place";

/** 방문 기록 흉내: 항목마다 주소와 state를 따로 둔다 */
function browser(url: string) {
  const entries = [{ url, state: { __NA: true } as unknown }];
  let at = 0;
  return {
    location: {
      get pathname() { return entries[at]!.url.split("?")[0]!; },
      get search() { const q = entries[at]!.url.split("?")[1]; return q ? `?${q}` : ""; },
    },
    history: {
      get state() { return entries[at]!.state; },
      replaceState(state: unknown) { entries[at]!.state = structuredClone(state); },
    },
    push(next: string) { entries.splice(at + 1, Infinity, { url: next, state: { __NA: true } }); at += 1; },
    back() { at -= 1; },
  };
}
const milk = placeKey({ ...NO_CONDITIONS, category: "milk" }, DEFAULT_REGION_CODE);

describe("보던 자리", () => {
  it("상품을 열었다 뒤로 오면 개수와 연 상품을 되찾는다", () => {
    const win = browser("/search?category=milk");
    savePlace(milk, { count: 40, opened: "p31" }, win);
    win.push("/products/p31");
    expect(readPlace(milk, win)).toBeNull();
    win.back();
    expect(readPlace(milk, win)).toEqual({ count: 40, opened: "p31" });
    expect(win.history.state).toMatchObject({ __NA: true }); // Next의 값은 그대로
  });

  it("새 검색에는 남지 않는다. 같은 조건을 새로 열어도 처음부터", () => {
    const win = browser("/search?category=milk");
    savePlace(milk, { count: 40, opened: null }, win);
    win.push("/search?q=a");
    expect(readPlace(placeKey({ ...NO_CONDITIONS, q: "a" }, DEFAULT_REGION_CODE), win)).toBeNull();
    win.push("/search?category=milk");
    expect(readPlace(milk, win)).toBeNull();
  });

  it("주소가 이미 다른 조건·지역이면 쓰지도 읽지도 않는다", () => {
    const win = browser("/search?category=milk&region=other");
    savePlace(milk, { count: 40, opened: null }, win);
    expect(win.history.state).toEqual({ __NA: true });
    win.history.replaceState({ searchPlace: { key: milk, count: 40, opened: null } });
    expect(readPlace(milk, win)).toBeNull();
  });

  it("주소 표기가 달라도 같은 조건이면 같은 자리다", () => {
    const win = browser("/search?category=milk&q=%20a%20b");
    const key = placeKey({ q: "a b", category: "milk", group: "" }, DEFAULT_REGION_CODE);
    savePlace(key, { count: 40, opened: null }, win);
    expect(readPlace(key, win)?.count).toBe(40);
  });

  it("상한을 넘기지 않고, 이상한 값은 버린다", () => {
    const win = browser("/search?category=milk");
    savePlace(milk, { count: 5000, opened: null }, win);
    expect(readPlace(milk, win)?.count).toBe(PLACE_MAX);
    for (const count of [0, -1, 1.5, "40", null]) {
      win.history.replaceState({ searchPlace: { key: milk, count } });
      expect(readPlace(milk, win)).toBeNull();
    }
    win.history.replaceState({ searchPlace: { key: milk, count: 9999, opened: 3 } });
    expect(readPlace(milk, win)).toEqual({ count: PLACE_MAX, opened: null });
  });

  it("가격은 남기지 않는다", () => {
    const win = browser("/search?category=milk");
    savePlace(milk, { count: 40, opened: "p", regular: { sale_price: "990" } } as never, win);
    expect(JSON.stringify(win.history.state)).not.toContain("990");
  });
});
