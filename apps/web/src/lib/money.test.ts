import { describe, expect, it } from "vitest";
import { formatPercent, formatWon } from "./money";

describe("formatWon", () => {
  it.each([
    ["0", "0"],
    ["5", "5"],
    ["990", "990"],
    ["1290", "1,290"],
    ["3990", "3,990"],
    ["1000000", "1,000,000"],
    ["-500", "-500"],
    ["-1290", "-1,290"],
  ])("%s → %s", (input, expected) => {
    expect(formatWon(input)).toBe(expected);
  });

  it("앞자리 0은 값으로 정규화한다", () => {
    expect(formatWon("0001290")).toBe("1,290");
    expect(formatWon("000")).toBe("0");
  });

  it("음수 0은 0으로 보인다", () => {
    expect(formatWon("-0")).toBe("0");
    expect(formatWon("-000")).toBe("0");
  });

  it("Number 정밀도를 넘는 큰 값도 자릿수를 잃지 않는다", () => {
    expect(formatWon("12345678901234567890")).toBe("12,345,678,901,234,567,890");
  });

  it.each([
    ["빈 문자열", ""],
    ["쉼표", "1,290"],
    ["소수", "1290.00"],
    ["지수 표기", "1E+3"],
    ["NaN", "NaN"],
    ["Infinity", "Infinity"],
    ["앞 공백", " 1290"],
    ["뒤 공백", "1290 "],
    ["개행", "1290\n"],
    ["+ 부호", "+1290"],
    ["전각 숫자", "１２９０"],
    ["아라비아-인도 숫자", "١٢٩٠"],
    ["원 단위 포함", "1290원"],
    ["부호만", "-"],
    ["40자 초과", "1".repeat(41)],
  ])("형식이 틀리면 null (%s)", (_label, input) => {
    expect(formatWon(input)).toBeNull();
  });

  it("문자열이 아닌 값은 null (런타임 방어)", () => {
    expect(formatWon(1290 as unknown as string)).toBeNull();
    expect(formatWon(null as unknown as string)).toBeNull();
    expect(formatWon(undefined as unknown as string)).toBeNull();
  });

  it("40자 정확히는 허용한다", () => {
    expect(formatWon("1".repeat(40))).not.toBeNull();
  });
});

describe("formatPercent", () => {
  it.each([
    ["20", "20"],
    ["0.15", "0.15"],
    ["-3.25", "-3.25"],
    ["1000", "1,000"],
    ["007.50", "7.50"],
    ["-0.00", "0.00"],
  ])("%s → %s", (input, expected) => {
    expect(formatPercent(input)).toBe(expected);
  });

  it.each([["", ".5", "5.", "1,000", "1e2", "NaN", " 20", "２０", "20%"]].flat())(
    "형식이 틀리면 null (%j)",
    (input) => {
      expect(formatPercent(input)).toBeNull();
    },
  );
});
