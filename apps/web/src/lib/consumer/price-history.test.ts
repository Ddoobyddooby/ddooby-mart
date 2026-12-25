import { describe, expect, it, vi } from "vitest";

import { createPriceFeed, type FeedResult } from "./price-feed";
import { historyNotice, loadPriceHistory, narrow, parsePriceHistory, recordSpec, recordText, shownHistory, unitValue, yearStart, type HistoryRecord, type PriceHistory } from "./price-history";

const AS_OF = "2026-12-25T03:00:00Z";
const HOUR = 3_600_000;
const NO_TERMS = { description: null, card_issuer: null, bundle_quantity: null, purchase_limit: null };
const record = (id: string, extra: object = {}) => ({
  price_id: id, store_id: "s1", store_name: "솔방울마트", price_type: "REGULAR", sale_price: "2980", value: "2980", on_chart: true,
  observed_at: "2026-12-24T03:00:00Z", observed_on: "2026-12-24", source_type: "RECEIPT", quantity: "1", quantity_unit: "L", pack_count: 1,
  buy_count: null, free_count: null, conditions: NO_TERMS, valid_from: null, valid_until: null, ...extra,
});
const deal = (id: string, extra: object = {}) =>
  record(id, { price_type: "PROMOTION", value: null, on_chart: false, valid_from: "2026-12-20T15:00:00Z", valid_until: "2026-12-24T15:00:00Z", ...extra });
const body = (records: unknown[] = [], extra: object = {}) => ({
  as_of: AS_OF, period: "3m", from: "2026-09-26", to: "2026-12-25", mode: "AMOUNT", base_quantity: null, base_unit: null,
  records, truncated: false, latest_before: null, ...extra,
});
const UNIT = { mode: "UNIT_PRICE", base_quantity: "100", base_unit: "g" };
const parse = (records: unknown[] = [], extra: object = {}) => parsePriceHistory(body(records, extra), (extra as { period?: "1y" }).period ?? "3m")!.page;
const only = (o: object) => parse([o]).records[0]!;

describe("응답 검사", () => {
  it("모든 유형의 정상 기록을 받아들인다", () => {
    const page = parse([
      record("a"),
      record("no-value", { value: null, on_chart: false, quantity: "1", quantity_unit: "net" }),
      deal("ended"),
      deal("unknown", { valid_from: null, valid_until: null }),
      deal("open", { valid_until: null }),
      deal("member", { price_type: "MEMBER", conditions: { ...NO_TERMS, description: "앱 회원" } }),
      deal("card", { price_type: "CARD", conditions: { ...NO_TERMS, description: "3만원 이상", card_issuer: "새봄카드" } }),
      deal("bulk", { price_type: "BULK", conditions: { ...NO_TERMS, bundle_quantity: 2 } }),
      deal("multi", { price_type: "MULTIBUY", buy_count: 1, free_count: 1 }),
      deal("clearance", { price_type: "CLEARANCE" }),
      deal("disjoint", { valid_from: "2026-12-21T15:00:00Z", valid_until: "2026-12-10T15:00:00Z" }),
    ]);
    expect(page).toMatchObject({ incomplete: false, received: 11 });
    expect(page.records).toHaveLength(11);
  });
  it("단위가격은 0.00도 정상이다", () => {
    expect(parse([record("a", { value: "0.00" })], UNIT)).toMatchObject({ incomplete: false, basis: { base_quantity: "100", base_unit: "g" } });
  });
  it.each([
    ["0원", { sale_price: "0" }],
    ["원이 아닌 비교 값", { value: "2980.50" }],
    ["값 없이 그래프에 넣은 기록", { value: null }],
    ["기간 밖 날짜", { observed_on: "2026-09-25" }],
    ["없는 날짜", { observed_on: "2026-11-31" }],
    ["모르는 유형", { price_type: "X" }],
    ["비교 값이 있는 행사가", { price_type: "PROMOTION" }],
    ["모르는 출처", { source_type: "X" }],
    ["규격 없음", { quantity: null }],
    ["대상을 모르는 회원가", { price_type: "MEMBER", value: null, on_chart: false }],
    ["개수를 모르는 묶음", { price_type: "BULK", value: null, on_chart: false }],
    ["읽을 수 없는 조건이 붙은 행사가", { price_type: "PROMOTION", value: null, on_chart: false, conditions: { ...NO_TERMS, card_issuer: "새봄카드" } }],
  ])("%s인 행만 빠진다", (_, broken) => {
    expect(parse([record("a", broken), record("b")])).toMatchObject({ incomplete: true, received: 2, records: [{ price_id: "b" }] });
  });
  it.each([
    ["다른 기간의 응답", { period: "1y" }],
    ["모르는 비교 방식", { mode: "X" }],
    ["기준 없는 단위가격", { mode: "UNIT_PRICE" }],
    ["뒤집힌 기간", { from: "2026-12-26" }],
    ["읽을 수 없는 마지막 날", { latest_before: "어제" }],
    ["목록 없음", { records: null }],
  ])("%s은 전체를 실패로 본다", (_, broken) => expect(parsePriceHistory(body([], broken), "3m")).toBeNull());
  it("KST 자정까지만 보여 준다", () => expect(parsePriceHistory(body(), "3m")!.ttl).toBe(12 * HOUR));
  it("그 전에 끝나는 가격이 있으면 그때까지, 이미 끝난 행사는 세지 않는다", () => {
    const running = deal("a", { valid_until: "2026-12-25T05:00:00Z" });
    expect(parsePriceHistory(body([running, deal("b")]), "3m")!.ttl).toBe(2 * HOUR);
    expect(parsePriceHistory(body([record("c", { valid_until: "2026-12-25T04:00:00Z" }), running]), "3m")!.ttl).toBe(HOUR);
  });
});

describe("조회", () => {
  const answer = (status: number, data: unknown = {}) => vi.fn<typeof fetch>(async () => Response.json(data, { status }));
  it("지역과 기간을 보낸다", async () => {
    const fetcher = answer(200, body());
    expect((await loadPriceHistory("p1", "other", "3m", { fetcher })).kind).toBe("ok");
    expect(fetcher.mock.calls[0]![0]).toBe("/api/v1/products/p1/history?region=other&period=3m");
  });
  it("404는 지역이 사라진 것, 나머지는 실패다", async () => {
    expect((await loadPriceHistory("p", "r", "3m", { fetcher: answer(404) })).kind).toBe("region-gone");
    expect((await loadPriceHistory("p", "r", "3m", { fetcher: answer(503) })).kind).toBe("error");
    expect((await loadPriceHistory("p", "r", "1y", { fetcher: answer(200, body()) })).kind).toBe("error");
  });
});

describe("다시 읽는 동안", () => {
  const first = parse([record("a")]);
  const next = parse([record("b")]);
  const run = async (second: FeedResult<PriceHistory>) => {
    const shown: (string | null)[] = [];
    const answers: FeedResult<PriceHistory>[] = [{ kind: "ok", page: first, ttl: HOUR }, second];
    const feed = createPriceFeed<PriceHistory, PriceHistory>({
      outlineOf: (p) => p, load: async () => answers.shift()!, onState: (s) => shown.push(shownHistory(s)?.records[0]!.price_id ?? null),
    });
    for (let i = 0; i < 2; i++) {
      feed.start();
      await new Promise((resolve) => setTimeout(resolve));
    }
    feed.stop();
    return shown;
  };
  it("앞 응답을 두었다가 새 응답으로 바꾼다", async () => expect(await run({ kind: "ok", page: next, ttl: HOUR })).toEqual([null, "a", "a", "b"]));
  it("다시 읽지 못하면 옛 응답을 남기지 않는다", async () => expect(await run({ kind: "error" })).toEqual([null, "a", "a", null]));
});

describe("마트로 좁히기", () => {
  const page = parse([record("a"), record("b", { store_id: "s2", store_name: "구름마트" }), record("c", { on_chart: false })]);
  it("마트는 최근에 확인한 순이다", () => expect(page.stores.map((s) => s.id)).toEqual(["s1", "s2"]));
  it("고른 마트의 기록만 남긴다", () => expect(narrow(page, "s1").records.map((r) => r.price_id)).toEqual(["a", "c"]));
  it("고르지 않았거나 이 기간에 없는 마트면 전체다", () => {
    for (const id of [null, "gone"]) expect(narrow(page, id)).toEqual({ store: null, records: page.records });
  });
});

describe("그래프에 없는 일반가", () => {
  const off = (extra: object = {}) => record("off", { on_chart: false, sale_price: "3080", value: "3080", ...extra });
  const reason = (...records: object[]) => parse(records).records.find((r) => r.price_id === "off")!.off_chart;
  it("그날 더 낮은 가격이 있다", () => expect(reason(record("a"), off())).toBe("lower"));
  it("같은 가격이면 더 낮다고 하지 않는다", () => expect(reason(record("a"), off({ value: "2980" }))).toBe("same"));
  it("다른 마트나 다른 날의 점과 견주지 않는다", () => {
    expect(reason(record("a", { store_id: "s2" }), record("b", { observed_on: "2026-12-23" }), off())).toBe("other");
  });
  it("환산할 수 없다", () => expect(reason(record("a"), off({ value: null }))).toBe("no-value"));
  it("그래프에 있는 일반가와 행사가에는 이유가 없다", () => expect(parse([record("a"), deal("b")]).records.map((r) => r.off_chart)).toEqual([null, null]));
});

describe("빈 상태", () => {
  const title = (records: unknown[], extra: object = {}) => historyNotice(parse(records, extra));
  it("점이 하나라도 있으면 안내가 없다", () => expect(title([record("a")])).toBeNull());
  it("기록이 전혀 없다", () => expect(title([])).toMatchObject({ title: "아직 가격 기록이 없어요", widen: false }));
  it("1년 안의 기록이 있으면 1년 보기를 권한다", () => {
    expect(title([], { latest_before: "2025-12-26" })).toMatchObject({ title: "최근 3개월 동안 기록이 없어요", widen: true });
  });
  it("더 오래됐으면 마지막 날짜만 알린다", () => {
    expect(title([], { latest_before: "2025-12-25" })).toEqual({ title: "최근 3개월 동안 기록이 없어요", body: "마지막 확인일 2025.12.25", widen: false });
    expect(title([], { period: "1y", from: "2025-12-26", latest_before: "2025-12-01" })).toMatchObject({ title: "최근 1년 동안 기록이 없어요", widen: false });
  });
  it("일반가만 없다", () => expect(title([deal("a")])).toMatchObject({ title: "일반가 기록이 없어요" }));
  it("환산할 수 없는 일반가뿐이면 없다고 하지 않는다", () => {
    expect(title([record("a", { value: null, on_chart: false })])).toMatchObject({ title: "그래프로 비교할 일반가가 없어요" });
  });
  it("읽지 못한 기록이 있으면 없다고 하지 않는다", () => {
    for (const rows of [[record("a", { sale_price: "0" })], [record("a", { sale_price: "0" }), deal("b")]]) {
      expect(title(rows)).toMatchObject({ title: "일반가를 확인할 수 없어요" });
    }
  });
  it("1년 조회의 첫날은 서버와 같다", () => {
    expect(["2026-12-25", "2028-02-29", "2026-12-31", "2025-02-28"].map(yearStart)).toEqual(["2025-12-26", "2027-03-01", "2026-01-01", "2024-02-29"]);
  });
});

describe("기록의 문구", () => {
  const text = (o: object, asOf = AS_OF) => recordText(only(o), asOf);
  it("끝난 행사와 진행 중인 행사를 종료 시각으로 가른다", () => {
    expect(text(deal("a"))).toMatchObject({ label: "행사가", period: "행사 기간 2026.12.21–12.24", ended: "끝난 행사" });
    expect(text(deal("a"), "2026-12-24T14:59:59Z").ended).toBeNull();
    expect(text(deal("a"), "2026-12-24T15:00:00Z").ended).toBe("끝난 행사");
  });
  it("해가 바뀌는 기간에 연도를 두 번 붙이지 않는다", () => {
    expect(text(deal("a", { valid_from: "2025-12-29T15:00:00Z", valid_until: "2026-01-02T15:00:00Z" })).period).toBe("행사 기간 2025.12.30–2026.01.02");
  });
  it("모르는 기간을 지어내지 않는다", () => {
    expect(text(deal("a", { valid_from: null, valid_until: null }))).toMatchObject({ period: "행사 기간 확인 안 됨", ended: null });
    expect(text(deal("a", { valid_until: null })).period).toBe("행사 기간 2026.12.21부터 · 종료일 확인 안 됨");
    expect(text(deal("a", { valid_from: "2026-12-21T15:00:00Z", valid_until: "2026-12-10T15:00:00Z" }))).toMatchObject({ period: "행사 기간 확인 안 됨", ended: "끝난 행사" });
  });
  it("조건을 빠뜨리지 않는다", () => {
    const card = text(deal("a", { price_type: "CARD", conditions: { ...NO_TERMS, description: "3만원 이상", card_issuer: "새봄카드" } }));
    expect(card).toMatchObject({ label: "카드가", details: ["새봄카드 결제", "3만원 이상"] });
    expect(text(deal("a", { price_type: "BULK", conditions: { ...NO_TERMS, bundle_quantity: 2 } }))).toMatchObject({ label: "2개 묶음", details: ["묶음 전체 가격"] });
    expect(text(deal("a", { price_type: "MULTIBUY", buy_count: 1, free_count: 1 }))).toMatchObject({ label: "1+1", details: ["1개 값"] });
  });
  it("행사가 아닌 조건부 가격은 행사가 끝났다고 하지 않는다", () => {
    for (const [price_type, terms] of [["CLEARANCE", {}], ["BULK", { conditions: { ...NO_TERMS, bundle_quantity: 2 } }]] as const) {
      expect(text(deal("a", { price_type, ...terms }))).toMatchObject({ period: "적용 기간 2026.12.21–12.24", ended: "적용 끝남" });
    }
  });
  it("일반가는 적용이 끝난 때만 언제까지였는지 적는다", () => {
    expect(text(record("a", { valid_until: "2026-12-24T15:00:00Z" }))).toMatchObject({ label: "일반가", period: "2026.12.24까지 적용된 가격이에요", ended: null });
    expect(text(record("a", { valid_until: "2026-12-25T02:25:00Z" })).period).toBe("2026.12.25 11:25까지 적용된 가격이에요");
    for (const valid_until of [null, "2026-12-25T03:00:01Z"]) expect(text(record("a", { valid_until })).period).toBeNull();
  });
  it("양은 단위가격 상품과 환산하지 못한 일반가에만 적는다", () => {
    const off = only(record("a", { value: null, on_chart: false, quantity_unit: "net" })) as HistoryRecord;
    expect([recordSpec(only(record("a")), { mode: "AMOUNT" }), recordSpec(off, { mode: "AMOUNT" }), recordSpec(off, { mode: "UNIT_PRICE" })]).toEqual([null, "1망", "1망"]);
  });
  it("단위가격의 기준과 금액을 나눈다", () => {
    const basis = { base_quantity: "100", base_unit: "g" } as const;
    expect(unitValue("298.00", basis)).toEqual({ per: "100g", amount: "298원" });
    expect(unitValue("0.00", basis)).toEqual({ per: "100g", amount: "0.01원 미만" });
    expect([unitValue(null, basis), unitValue("2980", null)]).toEqual([null, null]);
  });
});
