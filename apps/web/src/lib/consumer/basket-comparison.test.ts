import { describe, expect, it, vi } from "vitest";
import { excludedText, headline, loadComparison, offerText, parseComparison, partialText, pastText, settle, shortDay, type Asked, type Comparison, type Line, type LineOffer, type Store } from "./basket-comparison";
import { createPriceFeed, type FeedState } from "./price-feed";
import { createRateLimit } from "./rate-limit";

const id = (n: number) => `aaaaaaaa-0000-4000-8000-${String(n).padStart(12, "0")}`;
const AS_OF = "2026-12-28T03:00:00.123456Z";
const asked: Asked = [{ product_id: id(1), quantity: 2 }, { product_id: id(2), quantity: 1 }];
const product = { name: "우유", brand: null, origin: null, category_code: "milk", quantity: "1000", quantity_unit: "mL" as const, pack_count: 1 };
const terms = { description: null, card_issuer: null, bundle_quantity: null, purchase_limit: null };
const price = (sale: string, subtotal: string, type: "REGULAR" | "PROMOTION" = "REGULAR") => ({
  price_id: `p${sale}`, price_type: type, sale_price: sale, subtotal, observed_at: "2026-12-26T03:00:00Z", freshness: "FRESH" as const, valid_until: type === "REGULAR" ? null : "2026-12-30T15:00:00Z", source_type: "FLYER" as const,
});
const offer = (more: Partial<LineOffer> = {}): LineOffer => ({ price_id: "o1", price_type: "MEMBER", sale_price: "2700", buy_count: null, free_count: null, conditions: { ...terms, description: "앱 회원" }, valid_until: null, ...more });
const line = (n: 1 | 2, more: Partial<Line> = {}): Line => ({ product_id: id(n), quantity: n === 1 ? 2 : 1, price: n === 1 ? price("2890", "5780", "PROMOTION") : price("2990", "2990"), past: null, offers: [], ...more });
const store = (name: string, more: Partial<Store> = {}): Store => ({
  store_id: name, store_name: name, complete: true, priced_count: 2, total: "8770", lowest: true, difference: "0", oldest_observed_at: "2026-12-26T03:00:00Z", lines: [line(1), line(2)], ...more,
});
const missing = { price: null, past: { price_id: "x", sale_price: "3690", observed_at: "2026-12-18T03:00:00Z" } };
const partial = (name: string) => store(name, { complete: false, priced_count: 1, total: "5780", lowest: false, difference: null, lines: [line(1), line(2, missing)] });
const none = (name: string) => store(name, { complete: false, priced_count: 0, total: null, lowest: false, difference: null, oldest_observed_at: null, lines: [line(1, { price: null }), line(2, missing)] });
const body = (more: Partial<Comparison> = {}): Comparison => ({
  as_of: AS_OF, refresh_at: "2026-12-28T04:00:00.123456Z", item_count: 2,
  items: [{ product_id: id(1), status: "OK", product }, { product_id: id(2), status: "OK", product }],
  stores: [store("가"), store("나", { total: "9500", lowest: false, difference: "730" }), partial("다"), none("라")],
  stores_without_prices: 1, ...more,
});
const change = (edit: (b: Comparison) => void) => {
  const copy = structuredClone(body());
  edit(copy);
  return parseComparison(copy, asked);
};

describe("정상 응답을 거부하지 않는다", () => {
  const single = { lowest: false, difference: null };
  it.each<[string, Partial<Comparison>]>([
    ["2곳·부분·없음", {}],
    ["공동 최저", { stores: [store("가"), store("나")] }],
    ["공동 최저와 더 비싼 곳", { stores: [store("가"), store("나"), store("다", { total: "10000", lowest: false, difference: "1230" }), partial("라")] }],
    ["최저보다 싼 부분 합계", { stores: [store("가"), store("나"), partial("다"), partial("라")] }],
    ["1곳", { stores: [store("가", single), partial("다")] }],
    ["0곳", { stores: [partial("다")] }],
    ["가격이 하나도 없음", { stores: [], refresh_at: null, stores_without_prices: 4 }],
    ["지난 가격만 있어 기한이 없음", { stores: [none("라")], refresh_at: null }],
    ["없는 상품과 규격 없는 상품", {
      items: [{ product_id: id(1), status: "UNAVAILABLE", product: null }, { product_id: id(2), status: "NO_QUANTITY", product: { ...product, quantity: null, quantity_unit: null } }],
      stores: [], refresh_at: null,
    }],
    ["합계에서 뺀 모든 유형", {
      stores: [store("가", { ...single, lines: [line(1, { offers: [
        offer({ price_type: "REGULAR", conditions: { ...terms, purchase_limit: 1 } }),
        offer({ price_type: "PROMOTION", conditions: { ...terms, description: "3만원 이상", purchase_limit: 1 } }),
        offer(), offer({ price_type: "CARD", conditions: { ...terms, description: "제휴", card_issuer: "가나" } }),
        offer({ price_type: "BULK", conditions: { ...terms, bundle_quantity: 3 } }),
        offer({ price_type: "MULTIBUY", buy_count: 1, free_count: 1, conditions: terms }), offer({ price_type: "CLEARANCE", conditions: terms }),
      ] }), line(2)] })],
    }],
  ])("%s", (_, more) => expect(parseComparison(body(more), asked)?.page).toEqual(body(more)));
  it("기한은 서버의 두 시각 차이다", () => expect(parseComparison(body(), asked)?.ttl).toBe(3_600_000));
});

it.each<[string, (b: Comparison) => void]>([
  ["다른 수량의 답", (b) => (b.stores[0]!.lines[0]!.quantity = 3)],
  ["줄이 빠짐", (b) => b.stores[0]!.lines.pop()],
  ["줄 순서가 다름", (b) => b.stores[0]!.lines.reverse()],
  ["상품 수가 다름", (b) => (b.item_count = 3)],
  ["상품 순서가 다름", (b) => b.items.reverse()],
  ["가격이 빠졌는데 전체 확인", (b) => (b.stores[2]!.complete = true)],
  ["확인된 수가 틀림", (b) => (b.stores[2]!.priced_count = 2)],
  ["부분 합계에 최저", (b) => (b.stores[2]!.lowest = true)],
  ["부분 합계에 차액", (b) => (b.stores[2]!.difference = "0")],
  ["가격이 없는데 0원", (b) => (b.stores[3]!.total = "0")],
  ["최저인데 차액이 있음", (b) => (b.stores[0]!.difference = "10")],
  ["비싼 마트가 최저", (b) => {
    Object.assign(b.stores[0]!, { total: "9500" });
    Object.assign(b.stores[1]!, { total: "8770" });
  }],
  ["비싼 마트도 공동 최저", (b) => Object.assign(b.stores[1]!, { lowest: true, difference: "0" })],
  ["공동 최저인데 한 곳만 표시", (b) => Object.assign(b.stores[1]!, { total: "8770" })],
  ["차액이 틀림", (b) => (b.stores[1]!.difference = "729")],
  ["최저가 없음", (b) => Object.assign(b.stores[0]!, { lowest: false, difference: "1" })],
  ["총액이 높은 마트가 앞", (b) => b.stores.splice(0, 2, b.stores[1]!, b.stores[0]!)],
  ["부분 합계 마트가 앞", (b) => b.stores.unshift(...b.stores.splice(2, 1))],
  ["확인된 상품이 적은 마트가 앞", (b) => b.stores.splice(2, 2, b.stores[3]!, b.stores[2]!)],
  ["1곳인데 최저", (b) => (b.stores = [b.stores[0]!])],
  ["합계가 숫자가 아님", (b) => (b.stores[0]!.total = "8,770")],
  ["조건을 읽을 수 없는 회원가", (b) => (b.stores[0]!.lines[0]!.offers = [offer({ conditions: terms })])],
  ["가격이 있는데 기한을 모름", (b) => (b.refresh_at = null)],
  ["기한이 기준보다 앞섬", (b) => (b.refresh_at = "2026-12-28T02:00:00Z")],
])("거부: %s", (_, edit) => expect(change(edit)).toBeNull());

describe("조회", () => {
  const answer = (status: number, data: unknown = {}) => vi.fn<typeof fetch>(async () => Response.json(data, { status }));
  it("상품 id와 수량만 보낸다", async () => {
    const fetcher = answer(200, body());
    const items = asked.map((a) => ({ ...a, name: "우유", position: 1 }));
    expect((await loadComparison("dasan", items, { fetcher })).kind).toBe("ok");
    expect(JSON.parse(fetcher.mock.calls[0]![1]!.body as string)).toEqual({ region: "dasan", items: asked });
    expect(fetcher.mock.calls[0]![1]).toMatchObject({ method: "POST", cache: "no-store", credentials: "omit" });
  });
  it.each([[404, "region-gone"], [422, "rejected"], [503, "error"], [200, "error"]])("%i", async (status, kind) =>
    expect((await loadComparison("dasan", asked, { fetcher: answer(status) })).kind).toBe(kind));

  it("429면 기다릴 때를 알리고 그때까지 다시 부르지 않는다", async () => {
    const limit = createRateLimit();
    const fetcher = vi.fn<typeof fetch>(async () => Response.json({}, { status: 429, headers: { "retry-after": "12" } }));
    expect(await loadComparison("dasan", asked, { fetcher, limit })).toMatchObject({ kind: "busy", wait: { seconds: 12 } });
    expect((await loadComparison("dasan", [asked[0]!], { fetcher, limit })).kind).toBe("busy");
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it("수량을 바꾸면 옛 조회의 답이 늦게 와도 내보내지 않는다", async () => {
    const seen: string[] = [];
    const feed = (total: string, answered: Promise<void>) =>
      createPriceFeed<string>({ load: async () => (await answered, { kind: "ok", page: total, ttl: 1000 }), onState: (s: FeedState<string>) => void (s.kind === "ok" && seen.push(s.page)) });
    let late!: () => void;
    const old = feed("옛 합계", new Promise((r) => (late = r)));
    old.start();
    old.stop(); // 화면은 조건이 바뀌면 앞 피드를 멈추고 새로 만든다
    feed("새 합계", Promise.resolve()).start();
    await vi.waitFor(() => expect(seen).toEqual(["새 합계"]));
    late();
    await new Promise((r) => setTimeout(r, 5));
    expect(seen).toEqual(["새 합계"]);
  });
  it("기다리는 동안 또 바뀌면 묻지 않는다", async () => {
    const controller = new AbortController();
    const waiting = settle(10_000, controller.signal);
    controller.abort();
    await expect(waiting).rejects.toThrow("aborted");
  });
});

describe("문구", () => {
  const head = (more: Partial<Comparison>) => headline(body(more));
  const single = store("가", { lowest: false, difference: null });
  it("마트 수에 따라 순위를 말하거나 말하지 않는다", () => {
    expect(head({})).toEqual({ title: "2종 모두 비교 · 2곳", note: "확인된 두 곳만 비교했어요." });
    expect(head({ stores: [store("가"), store("나"), store("다")] })).toEqual({ title: "2종 모두 비교 · 3곳", note: null });
    expect(head({ item_count: 1 }).title).toBe("1종 비교 · 2곳");
    expect(head({ stores: [single] }).title).toBe("전체 가격 확인 · 1곳");
    expect(head({ stores: [single] }).note).not.toContain("최저");
    expect(head({ stores: [partial("다")] })).toEqual({ title: "전체 가격을 확인한 마트가 없어요", note: null });
    expect(head({ stores: [partial("다")], items: [{ product_id: id(1), status: "UNAVAILABLE", product: null }] }).note).toContain("빼야");
    expect(head({ stores: [] }).note).toContain("이 지역");
  });
  it("부분 합계는 몇 종인지와 함께 적고, 없으면 금액을 적지 않는다", () => {
    expect(partialText(partial("다"))).toBe("2종 중 1종 합계 5,780원 · 1종 가격 없음");
    expect(partialText(none("라"))).toBe("2종 모두 지금 가격 없음");
  });
  it("합계에 넣지 않은 가격은 까닭과 조건을 모두 적는다", () => {
    const text = (more: Partial<LineOffer>, quantity = 3) => Object.values(offerText(offer(more), quantity)).join(" | ");
    expect(text({})).toBe("회원가 2,700원 | 합계에 넣지 않음 · 앱 회원");
    expect(text({ price_type: "REGULAR", conditions: { ...terms, purchase_limit: 2 } })).toBe("일반가 2,700원 | 1회 최대 2개라 합계에 넣지 않음");
    expect(text({ price_type: "PROMOTION", conditions: { ...terms, purchase_limit: 2, description: "3만원 이상" }, valid_until: "2026-12-30T15:00:00Z" })).toBe(
      "행사 2,700원 | 1회 최대 2개라 합계에 넣지 않음 · 3만원 이상 · 2026.12.30까지",
    );
    expect(text({ price_type: "PROMOTION", conditions: { ...terms, purchase_limit: 5, description: "3만원 이상" } })).toBe("행사 2,700원 | 합계에 넣지 않음 · 3만원 이상 · 1회 최대 5개");
    expect(text({ price_type: "CARD", conditions: { ...terms, card_issuer: "가나", description: "결제 시" } })).toContain("가나 카드가 2,700원");
    expect(text({ price_type: "MULTIBUY", buy_count: 2, free_count: 1, conditions: terms })).toBe("2+1 2,700원 | 합계에 넣지 않음 · 2개 값");
    expect(text({ price_type: "BULK", conditions: { ...terms, bundle_quantity: 3 } })).toBe("3개 묶음 2,700원 | 합계에 넣지 않음 · 묶음 전체 가격");
    expect(excludedText({ lines: [line(1, { offers: [offer({ price_type: "CLEARANCE" }), offer()] })] })).toBe("회원가·마감 할인 제외");
    expect(excludedText({ lines: [line(1)] })).toBeNull();
  });
  it("지난 가격과 확인일은 KST 날짜로 센다", () => {
    expect(pastText(missing.past, AS_OF)).toBe("10일 전 가격 3,690원 · 재확인 필요");
    expect(pastText({ ...missing.past, observed_at: "2026-12-17T15:30:00Z" }, "2026-12-27T14:59:00Z")).toBe("9일 전 가격 3,690원 · 재확인 필요");
    expect(shortDay("2026-12-23T15:00:00Z", AS_OF)).toBe("12.24");
    expect(shortDay("2025-12-24T03:00:00Z", AS_OF)).toBe("2025.12.24");
  });
});
