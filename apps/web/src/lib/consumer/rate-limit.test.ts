import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { createRateLimit, retrySeconds } from "./rate-limit";

beforeEach(() => vi.useFakeTimers({ now: Date.parse("2026-12-29T03:00:00Z") }));
afterEach(() => vi.useRealTimers());

const answer = (retryAfter?: string) => new Response(null, { status: 429, headers: retryAfter === undefined ? {} : { "retry-after": retryAfter } });

it.each([
  ["1", 1], ["60", 60], [" 12 ", 12], ["600", 600],
  ["0", null], ["-3", null], ["1.5", null], ["601", null], ["99999999999", null], ["Wed, 21 Oct 2026 07:28:00 GMT", null], ["x", null], ["", null], [null, null],
])("Retry-After %j → %j", (value, seconds) => expect(retrySeconds(value)).toBe(seconds));

it("알려 준 시간이 지나면 풀린다", () => {
  const limit = createRateLimit();
  expect(limit.current()).toBeNull();
  const wait = limit.block(answer("12"));
  expect(wait.seconds).toBe(12);
  vi.advanceTimersByTime(11_999);
  expect(limit.current()).toBe(wait);
  expect(wait.left()).toBe(1);
  vi.advanceTimersByTime(1);
  expect(limit.current()).toBeNull();
  expect(wait.left()).toBe(0);
});

it("언제인지 모르면 그렇다고 하고, 한도를 세는 1분 동안 저절로 부르지 않는다. 사용자가 누르면 푼다", () => {
  const limit = createRateLimit();
  expect(limit.block(answer()).seconds).toBeNull();
  vi.advanceTimersByTime(59_999);
  expect(limit.current()).not.toBeNull();
  limit.clear();
  expect(limit.current()).toBeNull();
});
