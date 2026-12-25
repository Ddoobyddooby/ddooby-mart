import { describe, expect, it } from "vitest";

import { dayRatio, dayTicks, dotsAt, markOf, priceScale } from "./history-chart";

const labels = (values: number[], minStep = 1) => priceScale(values, minStep).ticks.map((t) => t.label);

describe("금액 축", () => {
  it("시안의 값이면 200원 간격이고 모든 값이 축 안에 있다", () => {
    expect(labels([2780, 3560, 2980])).toEqual(["2,600", "2,800", "3,000", "3,200", "3,400", "3,600"]);
  });
  it("값이 하나거나 모두 같아도 위아래에 눈금이 있다", () => {
    for (const values of [[2980], [2980, 2980]]) {
      const { lo, hi, ticks } = priceScale(values, 1);
      expect(lo).toBeLessThan(2980);
      expect(hi).toBeGreaterThan(2980);
      expect(ticks.length).toBeGreaterThanOrEqual(3);
    }
  });
  it("작은 차이를 크게 벌리지 않는다", () => {
    const { lo, hi } = priceScale([2980, 2990], 1);
    expect(hi - lo).toBeGreaterThanOrEqual(299);
  });
  it("아주 큰 차이도 눈금이 몇 개뿐이고 0 아래로 가지 않는다", () => {
    expect(labels([100, 1_000_000])).toEqual(["0", "500,000", "1,000,000"]);
  });
  it("단위가격의 소수 눈금은 자릿수가 고르고 서로 다르다", () => {
    expect(labels([0.31, 0.52], 0.01)).toEqual(["0.3", "0.4", "0.5", "0.6"]);
    expect(labels([12.25, 12.31], 0.01)).toEqual(["11.5", "12.0", "12.5", "13.0"]);
  });
  it("0.00뿐이어도 축을 만든다", () => expect(labels([0], 0.01)).toEqual(["0.00", "0.01"]));
  it("원 단위보다 잘게 나누지 않는다", () => expect(labels([1, 2])).toEqual(["1", "2"]));
  it.each([1, 7, 99, 1290, 45_900, 9_999_999])("%i원도 눈금이 겹치지 않는다", (v) => {
    const ticks = labels([v]);
    expect(new Set(ticks).size).toBe(ticks.length);
    expect(ticks.length).toBeLessThanOrEqual(7);
  });
});

describe("날짜 자리", () => {
  it("양끝이 0과 1이고 실제 날짜 수에 비례한다", () => {
    const at = (day: string) => dayRatio(day, "2026-09-26", "2026-12-25");
    expect([at("2026-09-26"), at("2026-12-25")]).toEqual([0, 1]);
    expect(at("2026-10-26")).toBeCloseTo(30 / 90);
  });
  it("1년에서도 마지막 날이 오른쪽 끝이다", () => {
    const at = (day: string) => dayRatio(day, "2025-12-26", "2026-12-25");
    expect(at("2026-12-25")).toBe(1);
    expect(at("2026-06-26")).toBeCloseTo(182 / 364);
  });
  it("눈금은 기간의 첫날과 마지막 날을 포함한다", () => {
    expect(dayTicks("2026-09-26", "2026-12-25")).toEqual(["2026-09-26", "2026-10-26", "2026-11-25", "2026-12-25"]);
    expect(dayTicks("2025-12-26", "2026-12-25")).toEqual(["2025-12-26", "2026-04-26", "2026-08-26", "2026-12-25"]);
  });
});

describe("마트 표시", () => {
  it("16곳까지 색을 못 봐도 모양이 다르고 48곳까지 짝이 겹치지 않는다", () => {
    const marks = Array.from({ length: 48 }, (_, i) => markOf(i));
    expect(new Set(marks.slice(0, 16).map((m) => `${m.path}${m.hollow}`)).size).toBe(16);
    expect(new Set(marks.map((m) => JSON.stringify(m))).size).toBe(48);
  });
});

describe("누른 자리의 점", () => {
  const dots = [{ id: "a", x: 100, y: 100 }, { id: "b", x: 104, y: 100 }, { id: "c", x: 118, y: 100 }];
  it("먼 점은 고르지 않는다", () => expect(dotsAt(dots, 50, 100)).toEqual([]));
  it("뚜렷이 가까운 점 하나면 바로 고른다", () => expect(dotsAt(dots, 120, 100)).toEqual(["c"]));
  it("겹친 점은 후보를 가까운 순으로 돌려준다", () => expect(dotsAt(dots, 103, 100)).toEqual(["b", "a"]));
  it("같은 자리의 점이 모두 후보다", () => expect(dotsAt([dots[0]!, { ...dots[0]!, id: "z" }], 100, 100)).toEqual(["a", "z"]));
});
