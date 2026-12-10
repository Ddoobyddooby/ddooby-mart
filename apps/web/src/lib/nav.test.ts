import { describe, expect, it } from "vitest";
import { isTabActive } from "./nav";

describe("isTabActive", () => {
  it("홈은 / 에서만 선택된다", () => {
    expect(isTabActive("/", "/")).toBe(true);
    expect(isTabActive("/", "/search")).toBe(false);
  });

  it("다른 탭은 하위 경로까지 선택된다", () => {
    expect(isTabActive("/events", "/events")).toBe(true);
    expect(isTabActive("/events", "/events/abc")).toBe(true);
    expect(isTabActive("/stores", "/stores-other")).toBe(false);
  });
});
