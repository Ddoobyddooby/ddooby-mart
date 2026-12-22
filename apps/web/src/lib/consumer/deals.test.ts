import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createDealsFeed, fetchHomeDeals, parseOfferPage, type DealsResult, type DealsState, type Offer } from "./deals";

const T0 = Date.parse("2026-12-22T03:00:00Z");
const HOUR = 3_600_000;
const iso = (ms: number) => new Date(ms).toISOString();

function offer(extra: Partial<Offer> = {}): Offer {
  return {
    price_id: "p1", price_type: "PROMOTION", sale_price: "990",
    unit_price: { value: "99.00", base_quantity: "100", base_unit: "g" },
    buy_count: null, free_count: null,
    conditions: { description: null, card_issuer: null, bundle_quantity: null, purchase_limit: null },
    valid_from: iso(T0 - HOUR), valid_until: iso(T0 + 24 * HOUR), display_until: iso(T0 + 24 * HOUR), observed_at: iso(T0 - HOUR),
    source_type: "FLYER", promotion: { id: "m", title: "행사" }, store: { id: "s", name: "합성마트" },
    product: { id: "x", name: "상품", brand: null, origin: null, category_code: "milk", quantity: "1", quantity_unit: "kg", pack_count: 1 },
    ...extra,
  };
}
const page = (items: unknown[], asOf = T0) => ({ as_of: iso(asOf), items, next_cursor: null });
const endsIn = (id: string, ms: number, asOf = T0) => offer({ price_id: id, display_until: iso(asOf + ms) });

describe("응답 검사", () => {
  const terms = (c: Partial<Offer["conditions"]>) => ({ ...offer().conditions, ...c });

  it("완전한 응답과 빈 목록은 통과한다", () => {
    expect(parseOfferPage(page([]))?.items).toEqual([]);
    const ok = [
      offer(),
      offer({ unit_price: null }),
      offer({ price_type: "MEMBER", conditions: terms({ description: "회원" }) }),
      offer({ price_type: "CARD", conditions: terms({ description: "결제", card_issuer: "가카드", purchase_limit: 1 }) }),
      offer({ price_type: "BULK", conditions: terms({ bundle_quantity: 2 }) }),
      offer({ price_type: "MULTIBUY", buy_count: 2, free_count: 1 }),
      offer({ price_type: "CLEARANCE", display_until: iso(T0) }),
    ];
    expect(parseOfferPage(page(ok))?.items).toHaveLength(ok.length);
  });

  it("0.01원에 못 미쳐 0.00으로 반올림된 단가도 정상이다(재리뷰 S2-R1-1)", () => {
    const unit = (value: string) => ({ value, base_quantity: "100", base_unit: "g" as const });
    const items = [offer({ price_type: "CLEARANCE", sale_price: "1", unit_price: unit("0.00") }), offer({ unit_price: unit("0.01") }), offer()];
    expect(parseOfferPage(page(items))?.items).toHaveLength(3);
  });

  const { store, product } = offer();
  it.each<[string, Record<string, unknown>]>([
    ["빈 단위가격", { unit_price: {} }],
    ["숫자 아닌 단위가격", { unit_price: { value: "NaN", base_quantity: "1", base_unit: "g" } }],
    ["단위가격 누락", { unit_price: undefined }],
    ["음수 단위가격", { unit_price: { value: "-0.01", base_quantity: "1", base_unit: "g" } }],
    ["소수 두 자리가 아닌 단위가격", { unit_price: { value: "0", base_quantity: "1", base_unit: "g" } }],
    ["숫자형 단위가격", { unit_price: { value: 0, base_quantity: "1", base_unit: "g" } }],
    ["기준 수량 0", { unit_price: { value: "0.00", base_quantity: "0", base_unit: "g" } }],
    ["단가 0.00에 판매가 0원", { sale_price: "0", unit_price: { value: "0.00", base_quantity: "100", base_unit: "g" } }],
    ["모르는 단위", { unit_price: { value: "1.00", base_quantity: "1", base_unit: "constructor" } }],
    ["숫자형 금액", { sale_price: 990 }],
    ["0원", { sale_price: "0" }],
    ["음수", { sale_price: "-1" }],
    ["소수 금액", { sale_price: "1.5" }],
    ["모르는 유형", { price_type: "REGULAR" }],
    ["모르는 출처", { source_type: "X" }],
    ["조건 없음", { conditions: null }],
    ["설명 없는 회원가", { price_type: "MEMBER" }],
    ["수량 없는 묶음", { price_type: "BULK" }],
    ["개수 없는 N+M", { price_type: "MULTIBUY" }],
    ["다른 유형에 붙은 카드사", { conditions: { ...offer().conditions, card_issuer: "가카드" } }],
    ["빈 매장", { store: {} }],
    ["빈 상품", { product: {} }],
    ["빈 상품 이름", { store, product: { ...product, name: " " } }],
    ["규격 없음", { product: { ...product, quantity: null } }],
    ["시간대 없는 시각", { observed_at: "2026-12-22T03:00:00" }],
    ["읽을 수 없는 시각", { valid_until: "2026-99-99T00:00:00Z" }],
    ["뒤집힌 기간", { valid_from: iso(T0 + 48 * HOUR) }],
    ["이미 지난 표시 기한", { display_until: iso(T0 - 1) }],
    ["행사 종료보다 늦은 표시 기한", { display_until: iso(T0 + 25 * HOUR) }],
    ["표시 기한 누락", { display_until: undefined }],
  ])("%s → 전체 실패", (_, broken) => {
    expect(parseOfferPage(page([offer(), { ...offer(), ...broken }]))).toBeNull();
  });

  it("껍데기가 다르면 실패", () => {
    for (const data of [null, [], {}, { items: [] }, { as_of: iso(T0) }, { as_of: "x", items: [] }, page([null])]) {
      expect(parseOfferPage(data)).toBeNull();
    }
  });

  it("같은 출처로 지역·3건을 보내고 캐시·쿠키를 쓰지 않는다", async () => {
    const fetcher = vi.fn<typeof fetch>().mockImplementation(async () => Response.json(page([offer()])));
    expect((await fetchHomeDeals("a&b", { fetcher })).kind).toBe("ok");
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toBe("/api/v1/promotions?region=a%26b&limit=3");
    expect(init).toMatchObject({ cache: "no-store", credentials: "omit" });
  });

  it("404는 지역이 없어진 것, 그 밖은 실패", async () => {
    const status = (code: number) => ({ fetcher: vi.fn().mockResolvedValue(Response.json({}, { status: code })) });
    expect(await fetchHomeDeals("a", status(404))).toEqual({ kind: "region-gone" });
    expect(await fetchHomeDeals("a", status(503))).toEqual({ kind: "error" });
    expect(await fetchHomeDeals("a", status(200))).toEqual({ kind: "error" });
  });
});

describe("갱신", () => {
  beforeEach(() => vi.useFakeTimers({ now: T0 }));
  afterEach(() => vi.useRealTimers());

  /** 요청마다 직접 응답을 주는 가짜 서버 */
  function setup() {
    const states: DealsState[] = [];
    const calls: { signal: AbortSignal; reply: (r: DealsResult) => Promise<void>; fail: () => Promise<void> }[] = [];
    const gone = vi.fn();
    const feed = createDealsFeed({
      load: (signal) =>
        new Promise((resolve, reject) => {
          const settle = async (f: () => void) => { f(); await vi.advanceTimersByTimeAsync(0); };
          calls.push({ signal, reply: (r) => settle(() => resolve(r)), fail: () => settle(() => reject(new TypeError("down"))) });
        }),
      onState: (s) => states.push(s),
      onRegionGone: gone,
    });
    const ok = (items: Offer[]): DealsResult => ({ kind: "ok", page: page(items, Date.now()) as never });
    const shown = () => { const s = states.at(-1)!; return s.kind === "ok" ? s.page.items.map((o) => o.price_id) : s.kind; };
    return { feed, calls, gone, ok, shown };
  }
  const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);

  it("두 번째 행이 먼저 만료돼도 그 시각에 숨기고 다시 묻는다", async () => {
    const { feed, calls, ok, shown } = setup();
    feed.start();
    await calls[0]!.reply(ok([endsIn("a", 10_000), endsIn("b", 3_000)]));
    await pass(2_999);
    expect(shown()).toEqual(["a", "b"]);
    await pass(1);
    expect(shown()).toBe("loading");
    expect(calls).toHaveLength(2);
    await calls[1]!.reply(ok([endsIn("a", 7_000, Date.now())]));
    expect(shown()).toEqual(["a"]);
  });

  it("갱신이 실패하거나 늦으면 앞 가격을 다시 내지 않는다", async () => {
    const { feed, calls, ok, shown } = setup();
    feed.start();
    await calls[0]!.reply(ok([endsIn("a", 1_000), endsIn("b", 9_999_999)]));
    await pass(1_000);
    await calls[1]!.fail();
    expect(shown()).toBe("error");
    feed.start(); // 다시 시도
    await pass(7_999);
    expect(shown()).toBe("loading");
    await pass(1);
    expect(shown()).toBe("error"); // 8초 제한
    await calls[2]!.reply(ok([endsIn("late", 9_999)]));
    expect(shown()).toBe("error"); // 제한 뒤에 온 응답은 버린다
  });

  it("오는 데 걸린 시간도 남은 시간에서 뺀다", async () => {
    const { feed, calls, shown } = setup();
    feed.start();
    await pass(2_000);
    // 서버는 요청 직후 판정했고 응답이 2초 늦었다
    await calls[0]!.reply({ kind: "ok", page: page([endsIn("a", 5_000)], T0) as never });
    await pass(2_999);
    expect(shown()).toEqual(["a"]);
    await pass(1);
    expect(shown()).toBe("loading");
  });

  it("오는 동안 기한이 지난 응답은 한 번도 보여 주지 않고, 쉬었다 다시 묻는다", async () => {
    const { feed, calls, shown } = setup();
    feed.start();
    await pass(2_000);
    await calls[0]!.reply({ kind: "ok", page: page([endsIn("a", 1_500)], T0) as never });
    expect(shown()).toBe("loading");
    expect(calls).toHaveLength(1);
    await pass(1_000);
    expect(calls).toHaveLength(2);
  });

  it("먼저 보낸 요청이 나중에 와도 새 결과를 덮지 않는다", async () => {
    const { feed, calls, ok, shown } = setup();
    feed.start();
    feed.start();
    expect(calls[0]!.signal.aborted).toBe(true);
    await calls[1]!.reply(ok([endsIn("new", 9_000)]));
    await calls[0]!.reply(ok([endsIn("old", 9_000)]));
    expect(shown()).toEqual(["new"]);
  });

  it("보관되기 전에 가격을 지우고, 되살아나면 다시 묻는다", async () => {
    const { feed, calls, ok, shown } = setup();
    feed.start();
    await calls[0]!.reply(ok([endsIn("a", 9_000)]));
    feed.suspend();
    expect(shown()).toBe("loading");
    await pass(HOUR);
    expect(calls).toHaveLength(1);
    feed.resume();
    expect(calls).toHaveLength(2);
    await calls[1]!.fail();
    expect(shown()).toBe("error");
  });

  it("돌아왔을 때: 방금 받은 결과는 두고, 1분이 지났거나 실패했으면 다시 묻는다", async () => {
    const { feed, calls, ok, shown } = setup();
    feed.start();
    feed.resume(); // 읽는 중이면 그대로
    expect(calls).toHaveLength(1);
    await calls[0]!.reply(ok([endsIn("a", HOUR)]));
    await pass(59_000);
    feed.resume();
    expect(calls).toHaveLength(1);
    await pass(1_000);
    feed.resume();
    expect(shown()).toBe("loading");
    await calls[1]!.fail();
    feed.resume();
    expect(calls).toHaveLength(3);
  });

  it("절전으로 타이머가 멈췄어도 돌아온 즉시 기한을 본다", async () => {
    const { feed, calls, ok, shown } = setup();
    feed.start();
    await calls[0]!.reply(ok([endsIn("a", 30_000)]));
    vi.setSystemTime(T0 + 30_000); // 타이머는 돌지 않고 시계만 흘렀다
    feed.resume();
    expect(shown()).toBe("loading");
  });

  it("빈 목록은 정상이고, 지역이 없어지면 알린다", async () => {
    const { feed, calls, ok, gone, shown } = setup();
    feed.start();
    await calls[0]!.reply(ok([]));
    expect(shown()).toEqual([]);
    await pass(24 * HOUR);
    await calls[1]!.reply({ kind: "region-gone" });
    expect(shown()).toBe("error");
    expect(gone).toHaveBeenCalledTimes(1);
  });

  it("화면을 떠나면 요청을 끊고 아무것도 내보내지 않는다", async () => {
    const { feed, calls, ok, shown } = setup();
    feed.start();
    feed.stop();
    expect(calls[0]!.signal.aborted).toBe(true);
    await calls[0]!.reply(ok([endsIn("a", 9_000)]));
    feed.resume();
    feed.suspend();
    feed.start();
    expect(shown()).toBe("loading");
    expect(calls).toHaveLength(1);
  });
});
