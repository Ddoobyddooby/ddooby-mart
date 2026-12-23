import { afterEach, expect, it, vi } from "vitest";

import { NO_CONDITIONS } from "./search";
import { createSearchFeed } from "./search-feed";
import { placeKey, savePlace } from "./search-place";

afterEach(() => vi.unstubAllGlobals());

/** T22 넘김: 저장한 개수가 실제 첫 요청까지 이어지는지 */
it.each([
  ["저장한 개수가 있으면 그만큼", 60, "60"],
  ["처음 열면 한 쪽만", null, "20"],
])("%s 읽는다", async (_, saved, limit) => {
  const conditions = { ...NO_CONDITIONS, category: "milk" };
  const win = {
    location: { pathname: "/search", search: "?category=milk" },
    history: { state: null as unknown, replaceState(next: unknown) { win.history.state = next; } },
  };
  const fetcher = vi.fn<typeof fetch>(async () => new Response(null, { status: 503 }));
  vi.stubGlobal("window", win);
  vi.stubGlobal("fetch", fetcher);
  if (saved) savePlace(placeKey(conditions, "dasan-jigeum"), { count: saved, opened: null });
  const feed = createSearchFeed(conditions, "dasan-jigeum", { onState: () => {} });
  feed.start();
  await vi.waitFor(() => expect(fetcher).toHaveBeenCalled());
  feed.stop();
  expect(new URL(String(fetcher.mock.calls[0]![0]), "http://web.test").searchParams.get("limit")).toBe(limit);
});
