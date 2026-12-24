import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Offer } from "./deals";
import { createListPlace } from "./list-place";
import {
  createPriceListFeed,
  dealKey,
  eventList,
  loadPriceList,
  offerList,
  parseEvent,
  parseOffers,
  parseStorePrices,
  storePriceList,
  type EventHead,
  type PriceListState,
  type StoreRegularPrice,
} from "./price-list";

const T0 = Date.parse("2026-12-22T03:00:00Z");
const HOUR = 3_600_000;
const iso = (ms: number) => new Date(ms).toISOString();
const product: Offer["product"] = { id: "x", name: "상품", brand: null, origin: null, category_code: "milk", quantity: "1", quantity_unit: "kg", pack_count: 1 };
const unit_price = { value: "99.00", base_quantity: "100", base_unit: "g" } as const;

const offer = (id = "p1", extra: Partial<Offer> = {}): Offer => ({
  price_id: id, price_type: "PROMOTION", sale_price: "990", unit_price, buy_count: null, free_count: null,
  conditions: { description: null, card_issuer: null, bundle_quantity: null, purchase_limit: null },
  valid_from: iso(T0 - HOUR), valid_until: iso(T0 + 24 * HOUR), display_until: iso(T0 + 24 * HOUR), observed_at: iso(T0 - HOUR),
  source_type: "FLYER", promotion: { id: "m", title: "행사" }, store: { id: "s", name: "합성마트" }, product: { ...product, id: `x-${id}` }, ...extra,
});
const regular = (id = "r1", extra: Partial<StoreRegularPrice> = {}): StoreRegularPrice => ({
  price_id: id, sale_price: "2980", unit_price, observed_at: iso(T0 - HOUR), display_until: iso(T0 + 100 * HOUR), source_type: "RECEIPT", product, ...extra,
});
const head: EventHead = { id: "m", title: "행사", valid_from: iso(T0 - HOUR), valid_until: iso(T0 + 24 * HOUR), store: { id: "s", name: "합성마트" } };
const page = (items: unknown[], next_cursor: string | null = null, extra: object = {}) => ({ as_of: iso(T0), items, next_cursor, ...extra });

describe("응답 검사", () => {
  it("표시 기한은 모든 행 가운데 가장 빠른 것이다", () => {
    const parsed = parseOffers(page([offer("a"), offer("b", { display_until: iso(T0 + 3_000) })]));
    expect(parsed?.ttl).toBe(3_000);
    expect(parseStorePrices(page([regular("a"), regular("b", { display_until: iso(T0 + 5_000) })]))?.ttl).toBe(5_000);
    expect(parseOffers(page([]))?.ttl).toBe(Infinity);
  });

  it("행사가 아닌 가격은 행사 이름이 없다. 이상한 행사는 링크로 내보내지 않는다", () => {
    expect(parseOffers(page([offer("a", { price_type: "CLEARANCE", promotion: null })]))).not.toBeNull();
    for (const promotion of [{}, { id: "m", title: " " }, { id: null, title: "행사" }, undefined]) {
      expect(parseOffers(page([offer("a", { promotion } as never)]))).toBeNull();
    }
  });

  it.each<[string, Record<string, unknown>]>([
    ["0원", { sale_price: "0" }],
    ["숫자 아닌 금액", { sale_price: "NaN" }],
    ["숫자형 금액", { sale_price: 2980 }],
    ["단위가격 없음", { unit_price: null }],
    ["숫자 아닌 단위가격", { unit_price: { ...unit_price, value: "NaN" } }],
    ["이미 지난 표시 기한", { display_until: iso(T0 - 1) }],
    ["모르는 출처", { source_type: "X" }],
    ["빈 상품 이름", { product: { ...product, name: " " } }],
    ["규격 없음", { product: { ...product, quantity: null } }],
    ["읽을 수 없는 확인 시각", { observed_at: "어제" }],
  ])("일반가: %s → 전체 실패", (_, broken) => {
    expect(parseStorePrices(page([regular(), { ...regular("r2"), ...broken }]))).toBeNull();
  });

  it("행사는 상품이 없어도 행사 종료에 숨긴다", () => {
    const parsed = parseEvent(page([], null, { promotion: { ...head, valid_until: iso(T0 + 9_000) } }));
    expect(parsed?.ttl).toBe(9_000);
    expect(parsed?.page.head.title).toBe("행사");
    const later = { display_until: iso(T0 + 2_000) };
    expect(parseEvent(page([offer("a", later)], null, { promotion: head }))?.ttl).toBe(2_000);
  });

  it.each<[string, unknown]>([
    ["없음", undefined],
    ["빈 제목", { ...head, title: "" }],
    ["마트 없음", { ...head, store: null }],
    ["마트 id 없음", { ...head, store: { name: "합성마트" } }],
    ["기간 한쪽 없음", { ...head, valid_from: null }],
    ["뒤집힌 기간", { ...head, valid_from: iso(T0 + 48 * HOUR) }],
    ["이미 끝난 행사", { ...head, valid_until: iso(T0 - 1) }],
  ])("행사 정보: %s → 실패", (_, promotion) => {
    expect(parseEvent(page([offer()], null, { promotion }))).toBeNull();
  });

  it("껍데기가 다르면 실패", () => {
    for (const data of [null, [], {}, { items: [] }, { as_of: "x", items: [] }, page([null]), page([], 3 as never)]) {
      for (const parse of [parseOffers, parseEvent, parseStorePrices]) expect(parse(data)).toBeNull();
    }
  });
});

describe("읽기", () => {
  const replies = (...list: (Response | object)[]) =>
    vi.fn<typeof fetch>().mockImplementation(async () => {
      const next = list.shift()!;
      return next instanceof Response ? next : Response.json(next);
    });
  const urls = (fetcher: ReturnType<typeof replies>) => fetcher.mock.calls.map(([url]) => url);
  const status = (code: number) => Response.json({}, { status: code });

  it("목록마다 맞는 주소로, 캐시·쿠키 없이 읽는다", async () => {
    const fetcher = replies(page([]), page([]), page([], null, { promotion: head }), page([]));
    await loadPriceList(offerList("a&b"), { fetcher });
    await loadPriceList(offerList("r", "s1"), { fetcher });
    await loadPriceList(eventList("m/1", "r"), { fetcher });
    await loadPriceList(storePriceList("s1"), { fetcher });
    expect(urls(fetcher)).toEqual([
      "/api/v1/promotions?region=a%26b&limit=20",
      "/api/v1/promotions?region=r&store=s1&limit=20",
      "/api/v1/promotions/m%2F1?region=r&limit=20",
      "/api/v1/stores/s1/prices?limit=20",
    ]);
    expect(fetcher.mock.calls[0]![1]).toMatchObject({ cache: "no-store", credentials: "omit" });
  });

  it("보던 개수가 찰 때까지 이어 읽는다", async () => {
    const many = (from: number, n: number) => Array.from({ length: n }, (_, i) => offer(`p${from + i}`));
    const fetcher = replies(page(many(0, 100), "c1"), page(many(100, 20), "c2"));
    const result = await loadPriceList(offerList("r"), { count: 120, fetcher });
    expect(urls(fetcher)).toEqual(["/api/v1/promotions?region=r&limit=100", "/api/v1/promotions?region=r&limit=20&cursor=c1"]);
    expect(result.kind === "ok" && [result.page.items.length, result.page.next_cursor]).toEqual([120, "c2"]);
  });

  it("더 보기는 price_id로 중복을 빼고 나중 값을 쓴다", async () => {
    const after = parseOffers(page([offer("a"), offer("b")], "c1"))!.page;
    const fetcher = replies(page([offer("b", { sale_price: "880", display_until: iso(T0 + 1_000) }), offer("c")]));
    const result = await loadPriceList(offerList("r"), { after, fetcher });
    if (result.kind !== "ok") throw new Error(result.kind);
    expect(result.page.items.map((o) => [o.price_id, o.sale_price])).toEqual([["a", "990"], ["b", "880"], ["c", "990"]]);
    expect(result.ttl).toBeLessThan(1_100);
  });

  it("더 보기에 같은 거래가 다른 가격 기록으로 오면, 늘어난 만큼 처음부터 다시 읽는다(T26 리뷰 S3-1)", async () => {
    const at = (id: string, extra: Partial<Offer> = {}) => offer(id, { product: { ...product, id: id[0]! }, ...extra });
    const fixed = at("a2", { sale_price: "777" });
    for (const [list, extra] of [[offerList("r"), {}], [eventList("m", "r"), { promotion: head }]] as const) {
      const after = list.parse(page([at("a1"), at("b1")], "c1", extra))!.page as never;
      const fetcher = replies(page([at("c1"), fixed], null, extra), page([at("b1"), at("c1"), fixed], null, extra));
      const result = await loadPriceList<Offer, unknown>(list as never, { after, fetcher });
      expect(urls(fetcher).map((u) => String(u).split("limit=")[1])).toEqual(["20&cursor=c1", "22"]);
      expect(result.kind === "ok" && result.page.items.map((o) => [o.price_id, o.sale_price])).toEqual([["b1", "990"], ["c1", "990"], ["a2", "777"]]);
    }
  });

  it("카드사가 다른 가격은 둘 다 보인다", async () => {
    const card = (id: string, card_issuer: string) =>
      offer(id, { product, price_type: "CARD", promotion: null, conditions: { description: "카드 결제", card_issuer, bundle_quantity: null, purchase_limit: null } });
    const after = parseOffers(page([card("a", "가카드")], "c1"))!.page;
    const fetcher = replies(page([card("b", "나카드")]));
    const result = await loadPriceList(offerList("r"), { after, fetcher });
    expect(result.kind === "ok" && result.page.items.map((o) => o.price_id)).toEqual(["a", "b"]);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it("같은 거래의 기준은 마트·상품·유형·규격, 조건이 뜻있는 유형은 조건과 수량까지다", () => {
    const terms = { description: "조건", card_issuer: null, bundle_quantity: null, purchase_limit: null };
    const same = (a: Partial<Offer>, b: Partial<Offer>) => dealKey(offer("1", { product, ...a })) === dealKey(offer("2", { product, ...b }));
    expect(same({}, { sale_price: "1", observed_at: iso(T0), valid_until: iso(T0 + HOUR), source_type: "RECEIPT", store: { id: "s", name: "새 이름" } })).toBe(true);
    expect(same({}, { conditions: { ...terms, purchase_limit: 2 } })).toBe(true); // 행사가의 조건은 설명일 뿐이다
    for (const other of [
      { store: { id: "s2", name: "합성마트" } }, { price_type: "CLEARANCE" }, { product: { ...product, id: "y" } },
      { product: { ...product, quantity: "2" } }, { product: { ...product, quantity_unit: "g" } }, { product: { ...product, pack_count: 2 } },
    ] satisfies Partial<Offer>[]) expect(same({}, other)).toBe(false);
    const deals: Partial<Offer>[] = [
      { price_type: "MEMBER", conditions: terms }, { price_type: "BULK", conditions: { ...terms, bundle_quantity: 2 } },
      { price_type: "MULTIBUY", conditions: terms, buy_count: 1, free_count: 1 },
    ];
    for (const deal of deals) {
      expect(same(deal, deal)).toBe(true);
      for (const change of [{ description: "다름" }, { bundle_quantity: 3 }, { purchase_limit: 1 }]) {
        expect(same(deal, { ...deal, conditions: { ...deal.conditions!, ...change } })).toBe(false);
      }
      expect(same(deal, { ...deal, buy_count: 5 })).toBe(false);
      expect(same(deal, { ...deal, free_count: 5 })).toBe(false);
    }
  });

  it("404: 할인·마트는 화면을 다시 읽고, 행사는 볼 수 없는 행사다", async () => {
    expect(await loadPriceList(offerList("r"), { fetcher: replies(status(404)) })).toEqual({ kind: "region-gone" });
    expect(await loadPriceList(storePriceList("s"), { fetcher: replies(status(404)) })).toEqual({ kind: "region-gone" });
    expect(await loadPriceList(eventList("m", "r"), { fetcher: replies(status(404)) })).toEqual({ kind: "rejected" });
    expect(await loadPriceList(eventList("이상한-id", "r"), { fetcher: replies(status(422)) })).toEqual({ kind: "rejected" });
    expect(await loadPriceList(eventList("m", "r"), { fetcher: replies(status(503)) })).toEqual({ kind: "error" });
  });

  it("이어 읽는 중에 행사가 끝났거나 커서가 맞지 않으면 처음부터 다시 읽는다", async () => {
    const after = parseEvent(page([offer()], "c1", { promotion: head }))!.page;
    for (const code of [404, 400]) {
      expect(await loadPriceList(eventList("m", "r"), { after, fetcher: replies(status(code)) })).toEqual({ kind: "restart" });
    }
    expect(await loadPriceList(eventList("m", "r"), { after, fetcher: replies(status(503)) })).toEqual({ kind: "error" });
  });
});

describe("갱신", () => {
  beforeEach(() => void vi.useFakeTimers({ now: T0 }));
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("다시 확인하는 동안 상품만 남기고 금액·기간·행사 이름은 지운다. 보던 만큼 다시 읽는다", async () => {
    const items = Array.from({ length: 30 }, (_, i) => offer(`p${i}`, { display_until: iso(T0 + 1_000) }));
    const fetcher = vi.fn<typeof fetch>().mockImplementation(async () => Response.json(page(items, null, { promotion: head })));
    vi.stubGlobal("fetch", fetcher);
    const place = { read: () => ({ count: 30, opened: null }), save: () => {} };
    const states: PriceListState<Offer, EventHead>[] = [];
    const feed = createPriceListFeed(eventList("m", "r"), place, "k", { onState: (s) => states.push(s) });
    feed.start();
    await vi.advanceTimersByTimeAsync(0);
    expect(fetcher.mock.calls[0]![0]).toContain("limit=30"); // 뒤로 왔을 때
    expect(states.at(-1)?.kind).toBe("ok");
    await vi.advanceTimersByTimeAsync(1_000);
    const hidden = states.findLast((s) => s.kind === "loading")!;
    expect(hidden.kind === "loading" && hidden.outline).toHaveLength(30);
    expect(JSON.stringify(hidden)).not.toMatch(/990|99\.00|행사|valid_|2026-/);
    expect(fetcher.mock.calls[1]![0]).toContain("limit=30");
    feed.stop();
  });
});

describe("처음 보일 개수", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("5건만 먼저 읽고, 더 보기는 20건씩, 뒤로 오면 펼친 만큼 읽는다", async () => {
    const all = Array.from({ length: 40 }, (_, i) => offer(`p${i}`, { display_until: iso(T0 + HOUR) }));
    const urls: string[] = [];
    vi.stubGlobal("fetch", async (url: string) => {
      urls.push(url);
      const query = new URL(url, "http://x").searchParams;
      const [from, limit] = [Number(query.get("cursor") ?? 0), Number(query.get("limit"))];
      return Response.json(page(all.slice(from, from + limit), from + limit < all.length ? String(from + limit) : null));
    });
    const counts: number[] = [];
    const open = (saved: number | null) => {
      const place = { read: () => (saved ? { count: saved, opened: null } : null), save: () => {} };
      return createPriceListFeed({ ...offerList("r", "s"), first: 5 }, place, "k", {
        onState: (s) => void (s.kind === "ok" && s.more === "idle" && counts.push(s.page.items.length)),
      });
    };
    const feed = open(null);
    feed.start();
    await vi.waitFor(() => expect(counts).toEqual([5]));
    feed.more();
    await vi.waitFor(() => expect(counts).toEqual([5, 25]));
    feed.stop();
    const back = open(25);
    back.start();
    await vi.waitFor(() => expect(counts).toEqual([5, 25, 25]));
    back.stop();
    expect(urls.map((u) => u.split("limit=")[1])).toEqual(["5", "20&cursor=5", "25"]);
  });
});

describe("한 화면의 두 목록", () => {
  it("보던 자리를 서로 덮지 않는다", () => {
    const win = { location: { pathname: "/stores/a", search: "" }, history: { state: { __NA: true } as unknown, replaceState(next: unknown) { win.history.state = next; } } };
    const [deals, prices] = ["d", "p"].map((field) => createListPlace(field, (l) => l.pathname));
    deals!.save("/stores/a", { count: 40, opened: null }, win);
    prices!.save("/stores/a", { count: 20, opened: "r9" }, win);
    expect(deals!.read("/stores/a", win)).toEqual({ count: 40, opened: null });
    expect(prices!.read("/stores/a", win)).toEqual({ count: 20, opened: "r9" });
    expect(win.history.state).toMatchObject({ __NA: true });
  });
});
