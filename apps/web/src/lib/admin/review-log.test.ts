import { describe, expect, it, vi } from "vitest";

import type { CallResult } from "./collections-client";
import { createReviewApi } from "./review-client";
import { actionText, changesOf, createHistoryFeed, parseReviewLogPage, targetText, type HistoryState, type ReviewLog, type ReviewLogPage } from "./review-log";

const id = (n: number) => `00000000-0000-4000-8000-00000000000${n}`;
const log = (extra: Partial<ReviewLog> = {}): ReviewLog => ({
  id: id(1), seq: 1, item_id: id(2), item_no: 3, item_name: "우유", admin_name: "관리자A", action: "EDIT",
  before_values: {}, after_values: {}, product_names: {}, created_at: "2026-12-23T01:00:00Z", ...extra,
});
const text = (entry: ReviewLog) => changesOf(entry).map((c) => `${c.label}: ${c.before} → ${c.after}`);

describe("검수 이력 표시", () => {
  it("한국어 칸 이름과 값으로 화면 순서대로 보여 준다", () => {
    const before_values = { uncertain_fields: ["sale_price", "brand"], sale_price: 1290, price_type: "REGULAR", quantity: null, quantity_unit: "ea", product_name: "우유" };
    const after_values = { uncertain_fields: [], sale_price: 12900, price_type: "CARD", quantity: 0.5, quantity_unit: "L", product_name: null };
    expect(text(log({ before_values, after_values }))).toEqual([
      "상품명 원문: 우유 → 없음", "용량: 없음 → 0.5", "단위: 개 → L", "가격 유형: 일반가 → 카드 할인가", "판매가(원): 1,290 → 12,900", "AI 불확실 표시: 판매가(원), 브랜드 → 없음",
    ]);
  });

  it("상품은 id 대신 이름, 이름을 모르면 id를 드러내지 않는다", () => {
    const entry = log({ action: "SELECT_PRODUCT", before_values: { matched_product_id: null }, after_values: { matched_product_id: id(5) } });
    expect(text({ ...entry, product_names: { [id(5)]: "서울우유 1L" } })).toEqual(["확정 상품: 없음 → 서울우유 1L"]);
    for (const product_names of [{}, { [id(5)]: null }]) expect(text({ ...entry, product_names })).toEqual(["확정 상품: 없음 → 이름을 확인할 수 없는 상품"]);
  });

  it("같은 상태 값도 품목과 수집의 말이 다르다", () => {
    const values = { before_values: { status: "PENDING_REVIEW" }, after_values: { status: "REJECTED" } };
    expect(text(log({ action: "REJECT", ...values }))).toEqual(["상태: 검수 대기 → 반려"]);
    // 수집 전체 이력은 수집 상태의 말을 쓴다(리뷰 S3-3)
    const whole = (action: ReviewLog["action"], status: string) => log({ action, item_id: null, item_no: null, item_name: null, ...values, after_values: { status } });
    expect(text(whole("COLLECTION_REJECT", "REJECTED"))).toEqual(["상태: 검수 대기 → 반려됨"]);
    expect(text(whole("COLLECTION_COMPLETE", "COMPLETED"))).toEqual(["상태: 검수 대기 → 검수 완료"]);
    expect(targetText(whole("COLLECTION_COMPLETE", "COMPLETED"))).toBe("수집 전체");
    expect(actionText("COLLECTION_COMPLETE")).toBe("검수 완료");
  });

  it("모르는 작업·열·구조도 내부 이름을 드러내지 않는다", () => {
    expect(actionText("SELECT_PRODUCT")).toBe("상품 확정");
    expect(actionText("toString")).toBe("알 수 없는 작업");
    expect(text(log({ before_values: { new_col: { a: 1 } }, after_values: { new_col: 1 } }))).toEqual(["그 밖의 값: 표시할 수 없는 값 → 1"]);
    expect(targetText(log({ item_name: null }))).toBe("3번 이름 없는 품목");
  });
});

describe("검수 이력 조회", () => {
  it("응답 모양이 다르면 거부한다", () => {
    expect(parseReviewLogPage({ items: [log({ product_names: { [id(5)]: null } })], next_cursor: "c" })?.next_cursor).toBe("c");
    for (const bad of [{ seq: "1" }, { before_values: null }, { product_names: [] }, { created_at: "x" }, { item_id: "x" }]) expect(parseReviewLogPage({ items: [{ ...log(), ...bad }], next_cursor: null })).toBeNull();
  });
  it("같은 출처로 커서를 인코딩해 읽고, id가 틀리면 부르지 않는다", async () => {
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({ items: [], next_cursor: null })));
    const api = createReviewApi(fetchImpl);
    expect((await api.reviewLogs(id(1), "a+b&c")).ok).toBe(true);
    expect(fetchImpl).toHaveBeenCalledWith(`/api/v1/admin/collections/${id(1)}/review-logs?limit=20&cursor=a%2Bb%26c`, expect.objectContaining({ method: "GET", cache: "no-store" }));
    expect((await api.reviewLogs("../x")).ok).toBe(false);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });
});

describe("검수 이력 불러오기", () => {
  const ok = (n: number, next_cursor: string | null): CallResult<ReviewLogPage> => ({ ok: true, status: 200, data: { items: [log({ id: id(n) })], next_cursor } });
  const failed: CallResult<ReviewLogPage> = { ok: false, status: 503, error: null };
  function setup() {
    const fetchPage = vi.fn<(cursor?: string) => Promise<CallResult<ReviewLogPage>>>();
    let state!: HistoryState;
    const feed = createHistoryFeed(fetchPage, (next) => (state = next));
    const run = async (action: () => void, result: CallResult<ReviewLogPage>) => {
      fetchPage.mockResolvedValueOnce(result);
      action();
      await vi.waitFor(() => expect(state.loading).toBe(false));
      return { cursor: fetchPage.mock.lastCall?.[0], ids: state.page?.items.map((item) => item.id), failure: state.failure };
    };
    return { feed, run, fetchPage, state: () => state };
  }

  it("새로고침이 실패하면 첫 쪽부터, 더 보기가 실패하면 그 쪽을 다시 읽는다", async () => {
    const { feed, run } = setup();
    await run(feed.reload, ok(1, "c1"));
    expect(await run(feed.reload, failed)).toEqual({ cursor: undefined, ids: [id(1)], failure: { status: 503 } });
    expect(await run(feed.retry, ok(2, "c2"))).toEqual({ cursor: undefined, ids: [id(2)], failure: null });
    expect(await run(feed.more, failed)).toMatchObject({ cursor: "c2", ids: [id(2)] });
    expect(await run(feed.retry, ok(3, null))).toEqual({ cursor: "c2", ids: [id(2), id(3)], failure: null });
  });

  it("닫은 뒤 늦게 온 응답은 버린다", async () => {
    const { feed, fetchPage, state } = setup();
    let answer!: (result: CallResult<ReviewLogPage>) => void;
    fetchPage.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)));
    feed.reload();
    feed.close();
    answer(ok(1, null));
    await Promise.resolve();
    expect(state()).toEqual({ page: null, loading: false, failure: null });
  });
});
