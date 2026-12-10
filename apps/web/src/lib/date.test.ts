import { describe, expect, it } from "vitest";
import { formatDateLabel } from "./date";

describe("formatDateLabel", () => {
  it("YYYY-MM-DD를 점 구분으로 바꾼다", () => {
    expect(formatDateLabel("2026-12-10")).toBe("2026.12.10");
  });

  it.each(["", "2026-12-1", "2026/12/10", "2026-12-10T00:00:00+09:00"])("형식이 틀리면 null (%j)", (input) => {
    expect(formatDateLabel(input)).toBeNull();
  });
});
