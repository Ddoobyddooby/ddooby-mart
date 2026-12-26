import { afterEach, expect, it, vi } from "vitest";

import { getInternalApiKey } from "./env";

afterEach(() => vi.unstubAllEnvs());

it("내부 경로 키는 32자부터 쓰고, 짧거나 없으면 없는 것으로 본다", () => {
  vi.stubEnv("INTERNAL_API_KEY", "k".repeat(32));
  expect(getInternalApiKey()).toBe("k".repeat(32));
  for (const value of ["k".repeat(31), "", undefined]) {
    vi.stubEnv("INTERNAL_API_KEY", value);
    expect(getInternalApiKey()).toBeNull();
  }
});
