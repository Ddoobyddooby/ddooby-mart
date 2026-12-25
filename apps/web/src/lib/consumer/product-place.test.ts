import { describe, expect, it } from "vitest";

import { keepOpened, openDetail } from "./events";
import { backThrough, openProduct, openScannedProduct, readProductPlace, saveProductPlace } from "./product-place";

const at = (productId: string, state: object = { __NA: true }) => {
  const win = {
    location: { pathname: `/products/${productId}` },
    history: { state: state as unknown, replaceState(next: unknown) { win.history.state = structuredClone(next); } },
  };
  return win;
};

describe("들어온 화면으로 돌아갈 자리", () => {
  it("검색에서 연 상품은 새로고침해도 돌아갈 곳을 안다", () => {
    openProduct("a", 1);
    const win = at("a");
    saveProductPlace("a", {}, win);
    expect(win.history.state).toMatchObject({ __NA: true });
    openProduct("z", 0); // 앞 이동의 값이 없어져도
    expect(readProductPlace("a", win)).toEqual({ back: 1, tab: null });
  });
  it("링크가 따로 정하지 않으면 누른 화면으로 돌아간다", () => {
    openProduct("k");
    expect(readProductPlace("k", at("k")).back).toBe(1);
  });
  it("앱 안에서 연 스캔은 스캔을 연 화면으로, 주소로 연 스캔은 돌아갈 곳이 없다", () => {
    const scan = () => ({ ...at(""), location: { pathname: "/price-check/scan" } });
    openScannedProduct("l", scan());
    expect(readProductPlace("l", at("l")).back).toBe(0);
    const history = { state: null as unknown, replaceState: (next: unknown) => void (history.state = next) };
    const opened = { ...scan(), history };
    openDetail("/price-check/scan?region=other");
    keepOpened(opened);
    openScannedProduct("l", opened);
    expect(readProductPlace("l", at("l")).back).toBe(1);
  });
  it("주소로 직접 열면 돌아갈 곳이 없다", () => expect(readProductPlace("b", at("b")).back).toBe(0));
  it("취소한 이동은 다음에 다른 곳에서 연 상품에 섞이지 않는다", () => {
    openProduct("c", 1);
    openProduct("c", 0);
    expect(readProductPlace("c", at("c")).back).toBe(0);
    openProduct("c", 1);
    expect(readProductPlace("d", at("d")).back).toBe(0);
  });
  it("관련 상품을 여러 번 거쳐도 처음 들어온 화면까지 센다. 새로고침해도 같다", () => {
    openProduct("p1", 1);
    const first = at("p1");
    saveProductPlace("p1", {}, first);
    openProduct("p2", backThrough("p1", first));
    const second = at("p2");
    saveProductPlace("p2", {}, second);
    openProduct("p3", backThrough("p2", at("p2", second.history.state as object))); // 새로고침한 화면
    expect(readProductPlace("p3", at("p3")).back).toBe(3);
  });
  it("직접 연 상품에서 관련 상품을 열어도 돌아갈 곳을 지어내지 않는다", () => {
    openProduct("q2", backThrough("q1", at("q1")));
    expect(readProductPlace("q2", at("q2")).back).toBe(0);
  });
  it("보던 탭을 바꿔도 돌아갈 곳은 그대로다", () => {
    openProduct("e", 2);
    const win = at("e");
    saveProductPlace("e", { tab: "others" }, win);
    expect(readProductPlace("e", win)).toEqual({ back: 2, tab: "others" });
  });
  it("가격 이력에서 고른 기간과 마트를 탭과 함께 되살린다", () => {
    openProduct("m", 1);
    const win = at("m");
    saveProductPlace("m", { tab: "history" }, win);
    saveProductPlace("m", { history: { period: "1y", store: "s1" } }, win);
    expect(readProductPlace("m", win)).toEqual({ back: 1, tab: "history", history: { period: "1y", store: "s1" } });
  });
  it("다른 주소에서는 읽지 않고, 남의 상품 값은 쓰지 않는다", () => {
    const saved = { productPlace: { productId: "h", back: 3, tab: "deals" } };
    expect(readProductPlace("h", at("h", saved)).back).toBe(3);
    expect(readProductPlace("h", at("i", saved))).toEqual({ back: 0, tab: null });
    expect(readProductPlace("i", at("i", saved))).toEqual({ back: 0, tab: null });
  });
  it("검색에서 연 기록은 한 번만 쓴다. 같은 상품을 나중에 직접 열면 돌아갈 곳이 없다", () => {
    openProduct("j", 1);
    saveProductPlace("j", {}, at("j"));
    expect(readProductPlace("j", at("j")).back).toBe(0);
  });
  it("화면이 이미 다른 주소면 쓰지 않는다", () => {
    const win = at("g");
    saveProductPlace("f", { tab: "deals" }, win);
    expect(win.history.state).toEqual({ __NA: true });
  });
});
