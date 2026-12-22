import { describe, expect, it } from "vitest";

import { DEFAULT_REGION_CODE, regionCodeOf, requestedRegion, resolveRegion, withRegion } from "./region";

const REGIONS = [{ code: DEFAULT_REGION_CODE, name: "다산동 지금지구" }, { code: "other", name: "다른 동네" }];

describe("지역 판정", () => {
  it("매개변수가 없거나 비었으면 기본 지역", () => {
    for (const param of [undefined, null, ""]) expect(requestedRegion(param)).toBe(DEFAULT_REGION_CODE);
    expect(requestedRegion(["other", "x"])).toBe("other");
  });

  it("명시한 미지원 지역을 기본 지역으로 바꾸지 않는다", () => {
    expect(resolveRegion("nowhere", REGIONS)).toEqual({ kind: "unsupported", code: "nowhere" });
    expect(resolveRegion("other", REGIONS)).toEqual({ kind: "ok", region: REGIONS[1] });
  });

  it("목록을 읽지 못한 것과 목록에 없는 것을 구분한다", () => {
    expect(resolveRegion("other", null).kind).toBe("error");
    expect(resolveRegion(DEFAULT_REGION_CODE, []).kind).toBe("unsupported");
    expect(regionCodeOf(resolveRegion("other", null))).toBe("other");
  });

  it("링크에 지역을 이어 붙인다", () => {
    expect(withRegion("/events", DEFAULT_REGION_CODE)).toBe("/events");
    expect(withRegion("/events", "other")).toBe("/events?region=other");
    expect(withRegion("/search?category=meat", "a&b")).toBe("/search?category=meat&region=a%26b");
  });
});
