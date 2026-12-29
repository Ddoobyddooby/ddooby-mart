import { describe, expect, it, vi } from "vitest";

import {
  MEASURES,
  amountText,
  caretAfter,
  checkTitle,
  cleanAmount,
  differenceText,
  loadPriceCheck,
  parsePriceCheck,
  ratioText,
  readDraft,
  wonText,
  type CheckInput,
} from "./price-check";
import { createRateLimit } from "./rate-limit";

const AS_OF = "2026-12-24T03:00:00Z";
const LATER = "2026-12-24T04:00:00Z";
const NO_TERMS = { description: null, card_issuer: null, bundle_quantity: null, purchase_limit: null };
const price = (id: string, sale_price: string, extra: object = {}) => ({
  price_id: id, store_id: `s-${id}`, store_name: `마트 ${id}`, price_type: "REGULAR", sale_price, regular_price: null, discount_rate: null,
  value: "298.00", quantity: "1", quantity_unit: "L", pack_count: 1, buy_count: null, free_count: null, conditions: NO_TERMS,
  observed_at: "2026-12-23T03:00:00Z", freshness: "RECENT", valid_from: null, valid_until: null, source_type: "RECEIPT", representative: true, ...extra,
});
const deal = (id: string, extra: object = {}) =>
  price(id, "2680", { price_type: "PROMOTION", valid_from: "2026-12-20T15:00:00Z", valid_until: "2026-12-25T15:00:00Z", ...extra });

/** 3곳(2,980 · 3,180 · 3,380), 입력 3,080원 */
const body = (extra: object = {}) => ({
  as_of: AS_OF, refresh_at: LATER, mode: "AMOUNT", value_kind: "UNIT_PRICE", base_quantity: "100", base_unit: "mL",
  input: "3080", sample: "OK", store_count: 3, value: null, lowest: "2980", highest: "3380", average: "3180.00", ratio_percent: "-3.1",
  judgement: "BELOW_AVERAGE", difference: "100", prices: [price("a", "2980"), price("b", "3180"), price("c", "3380")], deals: [], ...extra,
});
const NO_STATS = { lowest: null, highest: null, average: null, ratio_percent: null, judgement: null };
const one = (extra: object = {}) => body({ ...NO_STATS, sample: "SINGLE", store_count: 1, value: "2980", prices: [price("a", "2980")], ...extra });
const none = (extra: object = {}) => body({ ...NO_STATS, sample: "NONE", store_count: 0, difference: null, prices: [], refresh_at: null, ...extra });
/** 100g당 180 · 210 · 240원, 입력 1.5kg 3,000원 = 200원 */
const KILO = { quantity: "1", quantity_unit: "kg" };
const unit = (extra: object = {}) =>
  body({
    mode: "UNIT_PRICE", base_unit: "g", input: "200.00", lowest: "180.00", highest: "240.00", average: "210.00", ratio_percent: "-4.8", difference: "20.00",
    prices: [price("a", "1800", { ...KILO, value: "180.00" }), price("b", "2100", { ...KILO, value: "210.00" }), price("c", "2400", { ...KILO, value: "240.00" })],
    ...extra,
  });
const AMOUNT: CheckInput = { amount: "3080" };
const WEIGHED: CheckInput = { amount: "3000", quantity: "1.5", quantity_unit: "kg" };
const read = (data: unknown, input = AMOUNT) => parsePriceCheck(data, input)?.page ?? null;
const must = (data: unknown, input = AMOUNT) => {
  const page = read(data, input);
  if (!page) throw new Error("응답 전체가 거부됨");
  return page;
};
const texts = (data: unknown, input = AMOUNT) => {
  const page = must(data, input);
  return [checkTitle(page), differenceText(page), ratioText(page)];
};

describe("입력", () => {
  it.each([
    ["3080", "3080", "3,080"],
    ["3,080원", "3080", "3,080"],
    [" 3 080 ", "3080", "3,080"],
    ["３０８０", "3080", "3,080"],
    ["0500", "500", "500"],
    ["000", "0", "0"],
    ["", "", ""],
    // 지우면 뜻이 달라지는 글자는 남긴다
    ["-500", "-500", "-500"],
    ["12.5", "12.5", "12.5"],
    ["삼천", "삼천", "삼천"],
  ])("%s → %s, 화면 %s", (typed, amount, shown) => {
    expect(cleanAmount(typed)).toBe(amount);
    expect(amountText(amount)).toBe(shown);
  });

  it("쉼표가 바뀌어도 커서는 같은 숫자 뒤에 있다", () => {
    expect([0, 1, 2, 4].map((n) => caretAfter("1,234", n))).toEqual([0, 1, 3, 5]);
    expect(caretAfter("12", 5)).toBe(2);
  });

  const draft = (amount: string, quantity = "", unitOf: "kg" | "g" = "kg") => ({ amount, quantity, unit: unitOf });
  it.each([
    ["", "가격표 금액을 입력해 주세요."],
    ["0", "1원부터 99,999,999원까지 입력해 주세요."],
    ["-500", "1원부터 99,999,999원까지 입력해 주세요."],
    ["100000000", "1원부터 99,999,999원까지 입력해 주세요."],
    ["12.5", "금액은 숫자로만 입력해 주세요."],
    ["삼천", "금액은 숫자로만 입력해 주세요."],
  ])("금액 '%s'은 보내지 않는다", (amount, error) => expect(readDraft(draft(amount), null)).toEqual({ errors: { amount: error } }));

  it("경계 금액은 보낸다. 규격 있는 상품은 금액만 보낸다", () => {
    expect(readDraft(draft("1", "3"), null)).toEqual({ input: { amount: "1" } });
    expect(readDraft(draft("99999999"), null)).toEqual({ input: { amount: "99999999" } });
  });

  it("규격 없는 상품은 양과 단위를 함께 보내고, 오류는 칸마다 알린다", () => {
    expect(readDraft(draft("3000", " 1.5 "), MEASURES.g)).toEqual({ input: WEIGHED });
    expect(readDraft(draft("", ""), MEASURES.g)).toEqual({ errors: { amount: "가격표 금액을 입력해 주세요.", quantity: "무게를 입력해 주세요." } });
    for (const quantity of ["0", "0.000", "-1", "1,5", ".5", "1.2345", "1e3", "1234567890"]) {
      expect(readDraft(draft("3000", quantity), MEASURES.g)).toEqual({ errors: { quantity: "0보다 큰 숫자로, 소수점 아래 3자리까지 입력해 주세요." } });
    }
  });

  it("단위는 기준 단위와 같은 종류만 고른다", () => {
    expect(Object.entries(MEASURES).map(([base, { units }]) => [base, units])).toEqual([["g", ["kg", "g"]], ["mL", ["L", "mL"]], ["ea", ["ea"]]]);
  });
});

describe("판단 문구(contract 5.18)", () => {
  const amount = (input: string, judgement: string, difference: string, ratio_percent: string) =>
    texts(body({ input, judgement, difference, ratio_percent }), { amount: input });
  it("서버의 판단과 부호를 그대로 읽는다", () => {
    expect(amount("2880", "LOWEST", "-100", "-9.4")).toEqual(["최저가보다 싸요", "100원 싸요", "9.4% 싸요"]);
    expect(amount("2980", "LOWEST", "0", "-6.3")).toEqual(["최저가와 같아요", "같아요", "6.3% 싸요"]);
    expect(amount("3080", "BELOW_AVERAGE", "100", "-3.1")).toEqual(["평균보다 싸요", "100원 비싸요", "3.1% 싸요"]);
    expect(amount("3180", "AVERAGE", "200", "0.0")).toEqual(["평균과 같아요", "200원 비싸요", "같아요"]);
    expect(amount("3280", "ABOVE_AVERAGE", "300", "3.1")).toEqual(["평균보다 비싸요", "300원 비싸요", "3.1% 비싸요"]);
    expect(amount("6360", "HIGHEST", "3380", "100.0")).toEqual(["최고가보다 비싸요", "3,380원 비싸요", "100% 비싸요"]);
  });

  it("비율이 0.0인데 평균이 아니면 0.1% 미만이라고 한다", () => {
    expect(amount("3179", "BELOW_AVERAGE", "199", "0.0")[2]).toBe("0.1% 미만 싸요");
    expect(amount("3181", "ABOVE_AVERAGE", "201", "0.0")[2]).toBe("0.1% 미만 비싸요");
  });

  it("모든 마트와 입력이 같으면 평균과도 같다", () => {
    const same = { lowest: "3000", highest: "3000", average: "3000.00", ratio_percent: "0.0", judgement: "LOWEST", difference: "0", prices: ["a", "b", "c"].map((id) => price(id, "3000")) };
    expect(texts(body({ ...same, input: "3000" }), { amount: "3000" })).toEqual(["최저가와 같아요", "같아요", "같아요"]);
    const flat = { ...same, input: "2999", difference: "-1" };
    expect(texts(body(flat), { amount: "2999" })).toEqual(["최저가보다 싸요", "1원 싸요", "0.1% 미만 싸요"]);
  });

  it("마트마다 가격이 다르면 비율이 0.0이어도 평균과 같다고 하지 않는다(T25 재리뷰 R3)", () => {
    const near = { lowest: "3000", highest: "3001", average: "3000.33", ratio_percent: "0.0", judgement: "LOWEST", difference: "0", prices: ["3000", "3000", "3001"].map((won, i) => price(`s${i}`, won)) };
    expect(texts(body({ ...near, input: "3000" }), { amount: "3000" })).toEqual(["최저가와 같아요", "같아요", "0.1% 미만 싸요"]);
  });

  it("반올림해서 같아 보일 뿐인 값은 평균과 같다고 하지 않는다(리뷰 S2-1)", () => {
    const rounded = (value: string, extra: object) =>
      texts(unit({
        input: value, lowest: value, highest: value, average: value, difference: "0.00", ratio_percent: "0.0",
        prices: ["a", "b", "c"].map((id) => price(id, "2000", { ...KILO, value })), ...extra,
      }), WEIGHED);
    expect(rounded("333.33", { judgement: "ABOVE_AVERAGE" })).toEqual(["평균보다 비싸요", "0.01원 미만 비싸요", "0.1% 미만 비싸요"]);
    expect(rounded("333.33", { judgement: "HIGHEST" })).toEqual(["최고가보다 비싸요", "0.01원 미만 비싸요", "0.1% 미만 비싸요"]);
    expect(rounded("0.00", { judgement: "LOWEST", ratio_percent: "-50.0" })).toEqual(["최저가와 같아요", "같아요", "50% 싸요"]);
    expect(rounded("333.33", { judgement: "LOWEST" })).toEqual(["최저가와 같아요", "같아요", "같아요"]);
  });

  it("무게로 비교하면 기준량당 값을 쓴다. 반올림해 0이어도 판단이 다르면 같다고 하지 않는다", () => {
    expect(texts(unit(), WEIGHED)).toEqual(["평균보다 싸요", "20원 비싸요", "4.8% 싸요"]);
    expect(texts(unit({ input: "180.00", difference: "0.00", ratio_percent: "-14.3" }), WEIGHED)[1]).toBe("0.01원 미만 비싸요");
    expect(texts(unit({ input: "180.00", difference: "0.00", ratio_percent: "-14.3", judgement: "LOWEST" }), WEIGHED)[1]).toBe("같아요");
  });

  it("1곳은 차액만, 0곳은 값이 없다", () => {
    const single = must(one());
    expect([checkTitle(single), differenceText(single), single.stats]).toEqual(["한 곳만 확인됐어요", "100원 비싸요", null]);
    expect(differenceText(must(one({ input: "2980", difference: "0" }), { amount: "2980" }))).toBe("같아요");
    const empty = must(none({ refresh_at: LATER, deals: [deal("d")] }));
    expect([checkTitle(empty), empty.prices.items, empty.deals.items.length]).toEqual(["비교할 일반가가 없어요", [], 1]);
  });

  it("금액은 소수부가 0뿐이면 뗀다", () => {
    expect(["2980", "3180.00", "3180.50", "0.00", "NaN"].map(wonText)).toEqual(["2,980원", "3,180원", "3,180.50원", "0.01원 미만", "확인할 수 없음"]);
  });
});

describe("응답 검사", () => {
  it.each([
    ["모르는 판단", { judgement: "CHEAP" }],
    ["판단 없음", { judgement: null }],
    ["판단과 어긋난 차액", { difference: "-100" }],
    ["판단과 어긋난 비율", { ratio_percent: "3.1" }],
    ["평균 이하라면서 최저가와 같은 금액", { difference: "0" }],
    ["빈 차액", { difference: "" }],
    ["숫자형 차액", { difference: 100 }],
    ["소수인 원 차액", { difference: "100.00" }],
    ["NaN 평균", { average: "NaN" }],
    ["0원 최저가", { lowest: "0" }],
    ["최고보다 큰 평균", { average: "3400.00" }],
    ["읽을 수 없는 비율", { ratio_percent: "-3.10" }],
    ["내가 보낸 것과 다른 금액", { input: "3000" }],
    ["보낸 것과 다른 비교 방식", { mode: "UNIT_PRICE" }],
    ["목록과 다른 마트 수", { store_count: 2, sample: "LOW_SAMPLE" }],
    ["마트 수와 다른 표본 상태", { sample: "SINGLE" }],
    ["2곳 이상인데 1곳의 값", { value: "2980" }],
    ["목록과 다른 최저가", { lowest: "2900" }],
    ["목록과 다른 최고가", { highest: "3400" }],
    ["읽을 수 없는 기준량", { base_quantity: "0" }],
    ["표시 기한 없음", { refresh_at: null }],
    ["이미 지난 표시 기한", { refresh_at: "2026-12-24T02:00:00Z" }],
    ["목록이 아닌 행사", { deals: null }],
  ])("%s이면 전체를 실패로 본다", (_, broken) => expect(read(body(broken))).toBeNull());

  it("1곳·0곳에 없어야 할 값이 있거나 있어야 할 값이 없으면 실패로 본다", () => {
    expect(read(one({ value: null }))).toBeNull();
    expect(read(one({ value: "2900" }))).toBeNull();
    expect(read(one({ judgement: "LOWEST" }))).toBeNull();
    expect(read(one({ difference: null }))).toBeNull();
    expect(read(none({ difference: "0" }))).toBeNull();
    expect(read(none({ value: "2980" }))).toBeNull();
  });

  it("목록의 한 행만 이상하면 그 행만 뺀다. 마트 수와 판단은 서버 값 그대로다", () => {
    const page = must(body({
      prices: [price("a", "NaN"), price("b", "3180"), price("c", "3380")],
      deals: [deal("d"), deal("e", { sale_price: "0" }), deal("f", { price_type: "REGULAR" }), deal("g", { price_type: "MEMBER" }), null],
    }));
    expect(page.prices).toMatchObject({ items: [{ price_id: "b" }, { price_id: "c" }], incomplete: true });
    expect(page.deals).toMatchObject({ items: [{ price_id: "d" }], incomplete: true });
    expect(page).toMatchObject({ store_count: 3, stats: { lowest: "2980" } });
  });

  it("비교 값을 낼 수 없는 행사도 참고로 남긴다", () => {
    expect(must(body({ deals: [deal("d", { value: null, quantity_unit: "net" })] })).deals).toMatchObject({ items: [{ value: null }], incomplete: false });
  });

  it("표시할 수 있는 시간은 서버 시각의 차이다. 가격이 없으면 기한이 없다", () => {
    expect(parsePriceCheck(body(), AMOUNT)!.ttl).toBe(3_600_000);
    expect(parsePriceCheck(none(), AMOUNT)!.ttl).toBe(Infinity);
  });
});

it("입력한 가격은 본문에만 싣고, 404·422·장애·이상한 응답을 구분한다", async () => {
  const fetcher = vi.fn<typeof fetch>();
  const load = (response: Response, input = AMOUNT) => {
    fetcher.mockResolvedValueOnce(response);
    return loadPriceCheck("p1", "dasan", input, { fetcher });
  };
  expect(await load(Response.json(body()))).toMatchObject({ kind: "ok", ttl: 3_600_000 });
  const [url, init] = fetcher.mock.calls[0]!;
  expect(url).toBe("/api/v1/price-check");
  expect(init).toMatchObject({ method: "POST", cache: "no-store", credentials: "omit" });
  expect(JSON.parse(init!.body as string)).toEqual({ region: "dasan", product_id: "p1", amount: "3080" });
  await load(Response.json(unit()), WEIGHED);
  expect(JSON.parse(fetcher.mock.calls[1]![1]!.body as string)).toEqual({ region: "dasan", product_id: "p1", ...WEIGHED });
  expect(await load(new Response(null, { status: 404 }))).toEqual({ kind: "region-gone" });
  expect(await load(new Response(null, { status: 422 }))).toEqual({ kind: "rejected" });
  expect(await load(new Response(null, { status: 503 }))).toEqual({ kind: "error" });
  expect(await load(Response.json({}))).toEqual({ kind: "error" });
});

it("429면 기다릴 때를 알리고 그때까지 다시 부르지 않는다", async () => {
  const limit = createRateLimit();
  const fetcher = vi.fn<typeof fetch>(async () => Response.json({}, { status: 429, headers: { "retry-after": "12" } }));
  expect(await loadPriceCheck("p1", "dasan", AMOUNT, { fetcher, limit })).toMatchObject({ kind: "busy", wait: { seconds: 12 } });
  expect((await loadPriceCheck("p2", "dasan", { amount: "1" }, { fetcher, limit })).kind).toBe("busy");
  expect(fetcher).toHaveBeenCalledTimes(1);
});
