import { describe, expect, it } from "vitest";

import { isIos } from "./install";

describe("isIos", () => {
  it("iPhone과 Mac이라고 알리는 iPad는 글로 안내하고, Mac과 Android는 아니다", () => {
    const mac = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/26.0 Safari/605.1.15";
    expect(isIos({ userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X)", maxTouchPoints: 5 })).toBe(true);
    expect(isIos({ userAgent: mac, maxTouchPoints: 5 })).toBe(true);
    expect(isIos({ userAgent: mac, maxTouchPoints: 0 })).toBe(false);
    expect(isIos({ userAgent: "Mozilla/5.0 (Linux; Android 16; Pixel 9)", maxTouchPoints: 5 })).toBe(false);
  });
});
