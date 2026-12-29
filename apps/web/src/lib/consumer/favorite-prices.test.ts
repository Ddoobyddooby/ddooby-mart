import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createFavoriteFeed, loadFavoritePrices, nextAsked, parseFavoritePrices, priceIn, type FavoritePrices, type Unavailable } from "./favorite-prices";
import type { FeedState } from "./price-feed";

const id = (n: number) => `aaaaaaaa-0000-4000-8000-${String(n).padStart(12, "0")}`;
const regular = { sale_price: "9502", unit_price: { value: "1900.40", base_quantity: "100", base_unit: "g" }, quantity: "500", quantity_unit: "g", pack_count: 1, store_count: 2, observed_at: "2026-12-28T00:00:00Z", source_type: "RECEIPT" };
const product = (n: number, extra: object = {}) => ({ id: id(n), name: `상품${n}`, brand: null, origin: null, group_id: "g", group_name: "g", category_code: "vegetables", quantity: null, quantity_unit: null, pack_count: 1, regular, on_deal: false, ...extra });
const ok = (n: number, extra?: object) => ({ product_id: id(n), status: "OK", product: product(n, extra) });
const gone = (n: number) => ({ product_id: id(n), status: "UNAVAILABLE", product: null });
const body = (items: unknown[], extra: object = {}) => ({ as_of: "2026-12-29T00:00:00Z", refresh_at: "2026-12-29T00:01:00Z", items, ...extra });

describe("응답 검사", () => {
  it("상품마다 가격·볼 수 없음·읽을 수 없음을 구분한다", () => {
    const parsed = parseFavoritePrices(body([ok(1), gone(2), ok(3, { regular: null }), ok(4, { on_deal: "?" })]), [1, 2, 3, 4].map(id));
    expect(parsed?.ttl).toBe(60_000);
    expect([...parsed!.page.items.values()]).toEqual([
      expect.objectContaining({ quantity: null, regular: expect.objectContaining({ sale_price: "9502", quantity: "500" }) }),
      "unavailable",
      expect.objectContaining({ regular: null }),
      "unreadable",
    ]);
  });

  it.each([
    ["순서가 다르다", body([ok(2), ok(1)])],
    ["하나가 빠졌다", body([ok(1)])],
    ["다른 상품의 가격이 왔다", body([ok(1), { ...ok(2), product: product(1) }])],
    ["모르는 상태", body([ok(1), { ...ok(2), status: "NEW" }])],
    ["볼 수 없다는 답이 다른 상품의 것이다", body([ok(1), gone(3)])],
    ["볼 수 없다면서 상품이 왔다", body([ok(1), { ...ok(2), status: "UNAVAILABLE" }])],
    ["가격이 있는데 언제까지인지 없다", body([ok(1), ok(2)], { refresh_at: null })],
    ["기한이 기준 시각보다 앞이다", body([ok(1), ok(2)], { refresh_at: "2026-12-28T00:00:00Z" })],
  ])("%s: 전체를 실패로 본다", (_, data) => expect(parseFavoritePrices(data, [id(1), id(2)])).toBeNull());

  it("가격이 하나도 없으면 기한이 없어도 된다", () => {
    expect(parseFavoritePrices(body([ok(1, { regular: null }), gone(2)], { refresh_at: null }), [id(1), id(2)])?.ttl).toBe(Infinity);
  });
});

it("상품 id를 주소가 아니라 본문으로 보내고, 실패의 뜻을 구분한다", async () => {
  const reply = (status: number) => vi.fn<typeof fetch>(async () => Response.json(body([ok(1)]), { status }));
  const fetcher = reply(200);
  expect(await loadFavoritePrices("r", [id(1)], { fetcher })).toMatchObject({ kind: "ok", ttl: 60_000 });
  const [url, init] = fetcher.mock.calls[0]!;
  expect(url).toBe("/api/v1/products/lookup");
  expect(init).toMatchObject({ method: "POST", cache: "no-store", credentials: "omit", body: JSON.stringify({ region: "r", product_ids: [id(1)] }) });
  for (const [status, kind] of [[404, "region-gone"], [422, "rejected"], [503, "error"]] as const) {
    expect((await loadFavoritePrices("r", [id(1)], { fetcher: reply(status) })).kind).toBe(kind);
  }
});

it("조회에 실패했거나 읽을 수 없으면 볼 수 없는 상품이 아니라 확인 불가다", () => {
  const { page } = parseFavoritePrices(body([ok(1), gone(2), ok(3, { on_deal: "?" })]), [1, 2, 3].map(id))!;
  const row = (state: FeedState<FavoritePrices, Unavailable>) => [1, 2, 3, 4].map((n) => priceIn(state, id(n)));
  expect(row({ kind: "ok", page, more: "idle" })).toEqual([expect.objectContaining({ id: id(1) }), "unavailable", "unknown", "unknown"]);
  expect(row({ kind: "error", rejected: false })).toEqual(Array(4).fill("unknown"));
  expect(row({ kind: "loading", outline: null })).toEqual(Array(4).fill("loading"));
  expect(row({ kind: "loading", outline: new Set([id(2)]) })).toEqual(["loading", "unavailable", "loading", "loading"]);
});

it("빼거나 순서가 바뀐 것으로는 다시 묻지 않고, 새 상품이 있으면 묻는다", () => {
  const asked = [id(1), id(2)];
  expect(nextAsked(asked, [id(2)])).toBe(asked);
  expect(nextAsked(asked, [id(2), id(1)])).toBe(asked);
  expect(nextAsked(asked, [])).toBe(asked);
  expect(nextAsked(asked, [id(3), id(1)])).toEqual([id(3), id(1)]);
});

describe("갱신", () => {
  beforeEach(() => void vi.useFakeTimers({ now: Date.parse("2026-12-29T00:00:00Z") }));
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });
  const start = (ids: string[]) => {
    const states: FeedState<FavoritePrices, Unavailable>[] = [];
    const onLoaded = vi.fn();
    const feed = createFavoriteFeed("r", ids, onLoaded, { onState: (s) => states.push(s) });
    feed.start();
    return { feed, states, onLoaded };
  };

  it("기한(refresh_at)이 되면 가격을 먼저 지우고 다시 묻는다. 볼 수 없는 상품은 그동안에도 알린다", async () => {
    let answer: (r: Response) => void = () => undefined;
    const fetcher = vi.fn<typeof fetch>().mockImplementationOnce(async () => Response.json(body([ok(1), gone(2)]))).mockImplementation(() => new Promise((r) => (answer = r)));
    vi.stubGlobal("fetch", fetcher);
    const { feed, states, onLoaded } = start([id(1), id(2)]);
    await vi.advanceTimersByTimeAsync(0);
    expect(states.at(-1)?.kind).toBe("ok");
    expect(onLoaded).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(states.at(-1)).toEqual({ kind: "loading", outline: new Set([id(2)]) });
    // 화면을 떠난 뒤에 온 답은 어디에도 쓰지 않는다
    feed.stop();
    const before = states.length;
    answer(Response.json(body([ok(1), gone(2)])));
    await vi.advanceTimersByTimeAsync(0);
    expect(states.length).toBe(before);
    expect(onLoaded).toHaveBeenCalledTimes(1);
  });

  it("물을 상품이 없으면 부르지 않는다(1개 이상이어야 한다)", async () => {
    const fetcher = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetcher);
    const { feed, states } = start([]);
    feed.resume();
    await vi.advanceTimersByTimeAsync(0);
    expect(fetcher).not.toHaveBeenCalled();
    expect(states).toEqual([]);
  });
});
