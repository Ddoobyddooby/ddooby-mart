import { describe, expect, it } from "vitest";

import { openProduct, readProductPlace, saveProductPlace } from "./product-place";

const at = (productId: string, state: object = { __NA: true }) => {
  const win = {
    location: { pathname: `/products/${productId}` },
    history: { state: state as unknown, replaceState(next: unknown) { win.history.state = structuredClone(next); } },
  };
  return win;
};

describe("검색으로 돌아갈 자리", () => {
  it("검색에서 연 상품은 새로고침해도 돌아갈 곳을 안다", () => {
    openProduct("a", 1);
    const win = at("a");
    saveProductPlace("a", {}, win);
    expect(win.history.state).toMatchObject({ __NA: true });
    openProduct("z", 0); // 앞 이동의 값이 없어져도
    expect(readProductPlace("a", win)).toEqual({ back: 1, tab: null });
  });
  it("주소로 직접 열면 돌아갈 곳이 없다", () => expect(readProductPlace("b", at("b")).back).toBe(0));
  it("취소한 이동은 다음에 다른 곳에서 연 상품에 섞이지 않는다", () => {
    openProduct("c", 1);
    openProduct("c", 0);
    expect(readProductPlace("c", at("c")).back).toBe(0);
    openProduct("c", 1);
    expect(readProductPlace("d", at("d")).back).toBe(0);
  });
  it("보던 탭을 바꿔도 돌아갈 곳은 그대로다", () => {
    openProduct("e", 2);
    const win = at("e");
    saveProductPlace("e", { tab: "others" }, win);
    expect(readProductPlace("e", win)).toEqual({ back: 2, tab: "others" });
  });
  it("화면이 이미 다른 주소면 쓰지 않는다", () => {
    const win = at("g");
    saveProductPlace("f", { tab: "deals" }, win);
    expect(win.history.state).toEqual({ __NA: true });
  });
});
