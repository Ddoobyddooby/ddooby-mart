import { describe, expect, it, vi } from "vitest";

import { parseErrorBody } from "./api";
import { COLLECTION_STATUSES } from "./collections";
import {
  EMPTY_DRAFT,
  REVIEW_FILTERS,
  approvalBlockers,
  approvalProductId,
  buildPatch,
  canApprove,
  canBulkSelect,
  canStartExtraction,
  errorText,
  failureView,
  fieldApplies,
  fieldChanged,
  inFilter,
  isDirty,
  keepChecks,
  mapReviewFailure,
  matchOf,
  openDecision,
  parseExtraction,
  parseMatches,
  preselectedId,
  extractionFailureText,
  reviewCounts,
  rowKeyAction,
  withCheck,
  type FailureReason,
  type ItemMatch,
  type ProductRef,
  type ReviewItem,
} from "./review";
import { createReviewApi } from "./review-client";

const uuid = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const C = uuid(900);
const P = uuid(500);
const product: ProductRef = { id: P, name: "상품", brand: null, quantity: "1", quantity_unit: "L", pack_count: 1, active: true };
const NO_PRODUCT = { field: "matched_product_id", type: "missing" };

function item(n: number, over: Partial<ReviewItem> = {}): ReviewItem {
  return {
    id: uuid(n), item_no: n, status: "PENDING_REVIEW", version: 1, product_name: `품목 ${n}`, brand: null, quantity: "1", quantity_unit: "L", pack_count: 1, barcode: null,
    price_type: "REGULAR", sale_price: "1000", regular_price: null, buy_count: null, free_count: null, bundle_quantity: null, condition_description: null,
    evidence_images: [1], uncertain_fields: [], matched_product: null, review_errors: [], approval_errors: [NO_PRODUCT], ...over,
  };
}
function match(n: number, decision: ItemMatch["decision"], over: Partial<ItemMatch> = {}): ItemMatch {
  return { item_id: uuid(n), item_no: n, item_version: 1, decision, preselected_product_id: decision === "PRESELECTED" ? P : null, hold_reasons: [], barcode_excluded: null, candidates: [], ...over };
}
const filtersOf = (target: ReviewItem, recommendation?: ItemMatch) => REVIEW_FILTERS.filter((name) => inFilter(name, target, recommendation));
const conflict = (...details: unknown[]) => ({ status: 409, error: parseErrorBody({ error: { code: "CONFLICT", details } }) });

describe("필터", () => {
  it("매칭 판정별로 나누고 검수 오류와 겹칠 수 있다", () => {
    expect(filtersOf(item(1), match(1, "PRESELECTED"))).toEqual(["all", "preselected"]);
    expect(filtersOf(item(1), match(1, "CANDIDATES"))).toEqual(["all", "candidates"]);
    expect(filtersOf(item(1), match(1, "NO_MATCH"))).toEqual(["all", "no_match"]);
    expect(filtersOf(item(1, { review_errors: [{ field: "sale_price", type: "missing" }] }), match(1, "HOLD"))).toEqual(["all", "held", "error"]);
  });

  it("관리자가 보류한 품목도 '보류'에 들고, 확정·승인·반려한 품목은 매칭 할 일에서 빠진다", () => {
    expect(filtersOf(item(1, { status: "HELD" }), match(1, "CANDIDATES"))).toEqual(["all", "candidates", "held"]);
    expect(filtersOf(item(1, { matched_product: product }), match(1, "HOLD"))).toEqual(["all"]);
    expect(filtersOf(item(1, { status: "REJECTED", review_errors: [{ field: "sale_price", type: "missing" }] }), match(1, "NO_MATCH"))).toEqual(["all"]);
  });

  it("추천을 못 받았으면 매칭 필터는 비고 품목은 그대로 보인다", () => {
    expect(filtersOf(item(1))).toEqual(["all"]);
    expect(openDecision(item(1), undefined)).toBeNull();
  });

  it("남은 항목에는 보류가 들어가고 승인·반려는 빠진다", () => {
    expect(reviewCounts([item(1), item(2, { status: "HELD" }), item(3, { status: "REJECTED" }), item(4, { status: "APPROVED" })])).toEqual({ open: 2, held: 1, rejected: 1, approved: 1 });
  });
});

describe("승인 가능 여부", () => {
  it("미리 선택 상품이 있으면 '확정 상품 없음'만 풀린다", () => {
    expect(canApprove(item(1), match(1, "PRESELECTED"), false)).toBe(true);
    expect(canApprove(item(1), match(1, "CANDIDATES"), false)).toBe(false);
    const wrongPrice = item(1, { approval_errors: [NO_PRODUCT, { field: "sale_price", type: "missing" }] });
    expect(approvalBlockers(wrongPrice, match(1, "PRESELECTED"))).toEqual([{ field: "sale_price", type: "missing" }]);
    expect(canApprove(wrongPrice, match(1, "PRESELECTED"), false)).toBe(false);
  });

  it("비활성으로 바뀐 확정 상품은 추천이 있어도 막는다", () => {
    const inactive = item(1, { matched_product: { ...product, active: false }, approval_errors: [{ field: "matched_product_id", type: "inactive" }] });
    expect(preselectedId(inactive, match(1, "PRESELECTED"))).toBeNull();
    expect(canApprove(inactive, match(1, "PRESELECTED"), false)).toBe(false);
  });

  it("적용하지 않은 수정이 있거나 이미 결정한 품목은 고를 수 없다", () => {
    const ready = item(1, { matched_product: product, approval_errors: [] });
    expect(canApprove(ready, undefined, false)).toBe(true);
    expect(canApprove(ready, undefined, true)).toBe(false);
    expect(canApprove({ ...ready, status: "HELD" }, undefined, false)).toBe(true);
    expect(canApprove({ ...ready, status: "APPROVED" }, undefined, false)).toBe(false);
    expect(canApprove({ ...ready, status: "REJECTED" }, undefined, false)).toBe(false);
  });
});

describe("모두 선택", () => {
  it("검수 대기이고 확실한 품목만 고른다. 보류·불확실 품목은 하나씩만 체크할 수 있다", () => {
    const ready = item(1, { matched_product: product, approval_errors: [] });
    const held = { ...ready, status: "HELD" as const };
    const uncertain = item(1, { uncertain_fields: ["sale_price"] });
    expect(canBulkSelect(ready, undefined, false)).toBe(true);
    expect(canBulkSelect(item(1), match(1, "PRESELECTED"), false)).toBe(true);
    expect([canBulkSelect(held, undefined, false), canApprove(held, undefined, false)]).toEqual([false, true]);
    expect([canBulkSelect(uncertain, match(1, "PRESELECTED"), false), canApprove(uncertain, match(1, "PRESELECTED"), false)]).toEqual([false, true]);
    expect(canBulkSelect(ready, undefined, true)).toBe(false);
  });
});

describe("추천과 품목의 version (리뷰 S1-1)", () => {
  it("늦게 온 옛 추천은 새 품목에 쓰지 않고, 다시 받은 추천만 쓴다", async () => {
    // 추천은 v1에서 계산됐지만 응답이 늦고, 그 사이 품목은 v2로 바뀌어 먼저 도착한다
    let current = match(1, "PRESELECTED", { item_version: 1 });
    let release = () => {};
    const delayed = new Promise<void>((resolve) => (release = resolve));
    const api = createReviewApi(async (url) => {
      if (!url.endsWith("/matches")) return new Response(JSON.stringify({ collection_id: C, status: "PENDING_REVIEW", attempts_used: 1, attempts_limit: 3, current_attempt_id: null, items: [item(1, { version: 2 })] }));
      const body = JSON.stringify({ items: [current] });
      await delayed;
      return new Response(body);
    });
    const load = async () => {
      const [extraction, matches] = await Promise.all([api.extraction(C).finally(release), api.matches(C)]);
      if (!extraction.ok || !matches.ok) throw new Error("응답 모양이 다르다");
      return { target: extraction.data.items[0]!, matches: matches.data };
    };

    const stale = await load();
    expect(matchOf(stale.target, stale.matches)).toBeUndefined();
    expect(canApprove(stale.target, matchOf(stale.target, stale.matches), false)).toBe(false);
    expect(withCheck({}, stale.target, matchOf(stale.target, stale.matches), true)).toEqual({});

    current = match(1, "PRESELECTED", { item_version: 2, preselected_product_id: uuid(501) });
    const fresh = await load();
    expect(approvalProductId(fresh.target, matchOf(fresh.target, fresh.matches))).toBe(uuid(501));
  });
});

describe("체크 유지 (리뷰 S1-2)", () => {
  const ready = (n: number, over: Partial<ReviewItem> = {}) => item(n, { matched_product: product, approval_errors: [], ...over });
  const preselect = (n: number, productId = P, version = 1) => match(n, "PRESELECTED", { preselected_product_id: productId, item_version: version });
  const checks = withCheck(withCheck(withCheck({}, ready(1), undefined, true), ready(2), undefined, true), item(3), preselect(3), true);
  const matches = { [uuid(3)]: preselect(3) };

  it("바뀐 것이 없으면 유지한다", () => {
    expect(keepChecks(checks, [ready(1), ready(2), item(3)], matches)).toEqual(checks);
  });

  it("가격·상태가 바뀌어 version이 오른 품목은 필터에 가려져 있어도 푼다(409 뒤 다시 승인해도 보내지 않는다)", () => {
    const changed = ready(1, { version: 2, sale_price: "9900" });
    expect(filtersOf(changed)).not.toContain("preselected");
    const next = keepChecks(checks, [changed, ready(2, { version: 2, status: "HELD" }), item(3)], matches);
    expect(Object.keys(next)).toEqual([uuid(3)]);
  });

  it("version이 같아도 추천 상품만 바뀌거나 추천을 잃으면 푼다", () => {
    const items = [ready(1), ready(2), item(3)];
    for (const next of [{ [uuid(3)]: preselect(3, uuid(501)) }, { [uuid(3)]: match(3, "CANDIDATES") }, null]) {
      expect(Object.keys(keepChecks(checks, items, next))).toEqual([uuid(1), uuid(2)]);
    }
  });

  it("한 번 풀린 체크는 값이 되돌아와도 살아나지 않고, 다시 체크하면 새 값을 보낸다", () => {
    const other = { [uuid(3)]: preselect(3, uuid(501)) };
    const dropped = keepChecks(checks, [item(3)], other);
    expect(keepChecks(dropped, [item(3)], matches)).toEqual({});
    expect(withCheck(dropped, item(3), other[uuid(3)], true)).toEqual({ [uuid(3)]: { item_id: uuid(3), version: 1, product_id: uuid(501) } });
    expect(withCheck(checks, ready(1), undefined, false)).not.toHaveProperty(uuid(1));
  });
});

describe("부분 승인 요청", () => {
  function server(respond: (url: string, body: Record<string, unknown>) => { status?: number; body: unknown }) {
    const calls: { method: string; url: string; body: Record<string, unknown> }[] = [];
    const api = createReviewApi(async (url, init) => {
      const body = JSON.parse(String(init.body)) as Record<string, unknown>;
      calls.push({ method: String(init.method), url, body });
      const reply = respond(url, body);
      return new Response(JSON.stringify(reply.body), { status: reply.status ?? 200 });
    });
    return { api, calls };
  }

  it("체크할 때 본 version·상품을 한 요청으로 보낸다", async () => {
    const confirmed = item(1, { matched_product: { ...product, id: uuid(501) }, approval_errors: [], version: 4 });
    const suggested = item(2, { version: 7 });
    const checks = withCheck(withCheck({}, confirmed, undefined, true), suggested, match(2, "PRESELECTED", { item_version: 7 }), true);
    const { api, calls } = server(() => ({ body: { items: [{ ...confirmed, status: "APPROVED", version: 5 }] } }));
    expect((await api.approve(C, Object.values(checks))).ok).toBe(true);
    expect(calls).toEqual([
      {
        method: "POST",
        url: `/api/v1/admin/collections/${C}/items/approve`,
        body: { items: [{ item_id: uuid(1), version: 4, product_id: uuid(501) }, { item_id: uuid(2), version: 7, product_id: P }] },
      },
    ]);
  });

  it("보류·반려·되돌리기는 본 version을, 재시도·되돌리기는 본 시도 id를 보낸다", async () => {
    const { api, calls } = server(() => ({ status: 409, body: {} }));
    await api.transition(C, item(3, { version: 6 }), "hold");
    await api.recover(C, "retry", uuid(77));
    await api.recover(C, "revert", null);
    expect(calls.map(({ url, body }) => [url.replace(`/api/v1/admin/collections/${C}`, ""), body])).toEqual([
      [`/items/${uuid(3)}/hold`, { version: 6 }],
      ["/extraction/retry", { attempt_id: uuid(77) }],
      ["/extraction/revert", { attempt_id: null }],
    ]);
  });

  it("UUID가 아닌 id로는 부르지 않는다", async () => {
    const fetchImpl = vi.fn();
    const result = await createReviewApi(fetchImpl).updateItem(C, "../approve", { version: 1 });
    expect(result.ok).toBe(false);
    expect(fetchImpl).not.toHaveBeenCalled();
  });
});

describe("요청 실패 처리", () => {
  it("승인 409는 품목마다 이유를 모두 알리고 품목을 다시 받는다", () => {
    const failure = mapReviewFailure(
      conflict({ loc: ["body", "items", 0, "sale_price"], type: "missing", item_id: uuid(1) }, { loc: ["body", "items", 1, "version"], type: "version_mismatch", item_id: uuid(2) }),
    );
    expect(failure.reload).toBe("items");
    expect(failure.itemErrors).toEqual([
      { itemId: uuid(1), text: "판매가(원): 값이 필요해요" },
      { itemId: uuid(2), text: "그 사이 다른 곳에서 바뀌었어요. 값을 다시 확인해 주세요" },
    ]);
  });

  it("품목 409는 다시 받고, 수집 상태가 바뀌었으면 화면을 다시 그린다", () => {
    const one = (type: string) => mapReviewFailure(conflict({ loc: ["body", "version"], type }));
    expect(one("version_mismatch")).toMatchObject({ reload: "items", itemErrors: [] });
    expect(one("version_mismatch").message).toContain("고치던 내용은 남아 있으니");
    expect(one("invalid_transition").reload).toBe("items");
    expect(one("retry").reload).toBe("items");
    expect(one("not_reviewable").reload).toBe("page");
  });

  it("422는 칸에 표시하고, 401은 로그인으로, 결과를 모르면 다시 받는다", () => {
    const invalid = mapReviewFailure({ status: 422, error: { code: "VALIDATION_ERROR", details: [{ loc: ["body", "matched_product_id"], message: "", type: "inactive" }] } });
    expect(invalid).toMatchObject({ reload: null, fieldErrors: { matched_product_id: expect.stringContaining("비활성") } });
    expect(mapReviewFailure({ status: 401, error: null }).reload).toBe("login");
    expect(mapReviewFailure({ status: null, error: null }).reload).toBe("items");
    expect(mapReviewFailure({ status: 503, error: null }).reload).toBe("items");
  });
});

describe("수정 본문", () => {
  it("바꾼 칸과 확인한 칸만, API 타입으로 보낸다", () => {
    const target = item(1, { version: 3, brand: "가", uncertain_fields: ["quantity"] });
    const patch = buildPatch(target, { values: { sale_price: " 1,900원 ", pack_count: "2", brand: "", product_name: "품목 1 " }, confirmed: ["quantity"], product });
    expect(patch).toEqual({ ok: true, body: { version: 3, sale_price: "1900", pack_count: 2, brand: null, quantity: "1", matched_product_id: P } });
  });

  it("확정 해제는 null, 상품을 건드리지 않으면 보내지 않는다", () => {
    const target = item(1, { matched_product: product });
    expect(buildPatch(target, { ...EMPTY_DRAFT, product: null })).toEqual({ ok: true, body: { version: 1, matched_product_id: null } });
    expect(buildPatch(target, EMPTY_DRAFT)).toEqual({ ok: true, body: { version: 1 } });
  });

  it("숫자·금액·단위가 틀리면 보내지 않고 칸에 알린다", () => {
    const patch = buildPatch(item(1), { values: { sale_price: "0", pack_count: "1.5", quantity_unit: "근" }, confirmed: [] });
    expect(patch.ok ? [] : Object.keys(patch.fieldErrors).sort()).toEqual(["pack_count", "quantity_unit", "sale_price"]);
  });

  it("되돌려 놓은 값은 수정이 아니다", () => {
    expect(isDirty(item(1), { values: { product_name: "품목 1" }, confirmed: [] })).toBe(false);
    expect(isDirty(item(1), { ...EMPTY_DRAFT, product: null })).toBe(false);
    expect(isDirty(item(1, { uncertain_fields: ["brand"] }), { ...EMPTY_DRAFT, confirmed: ["brand"] })).toBe(true);
    expect(isDirty(item(1), { ...EMPTY_DRAFT, product })).toBe(true);
  });

  it("409 뒤 다시 받은 값과 초안을 칸마다 비교하고, 이미 고쳐진 불확실 칸의 확인은 보내지 않는다", () => {
    const draft = { values: { sale_price: "3900" }, confirmed: ["brand" as const] };
    const reloaded = item(1, { version: 2, sale_price: "4100", brand: "다른 관리자가 고친 값" });
    expect([fieldChanged(reloaded, draft, "sale_price"), fieldChanged(reloaded, draft, "brand")]).toEqual([true, false]);
    expect(buildPatch(reloaded, draft)).toEqual({ ok: true, body: { version: 2, sale_price: "3900" } });
    expect(isDirty(item(1, { version: 2, sale_price: "3900" }), draft)).toBe(false);
  });

  it("유형에 맞는 칸만 쓴다", () => {
    expect([fieldApplies("buy_count", "MULTIBUY"), fieldApplies("buy_count", "BULK"), fieldApplies("bundle_quantity", "BULK"), fieldApplies("condition_description", "REGULAR")]).toEqual([true, false, true, false]);
  });
});

describe("추출 시작", () => {
  it("올림 완료 수집에서만 보인다", () => {
    expect(COLLECTION_STATUSES.filter(canStartExtraction)).toEqual(["UPLOADED"]);
  });

  it("기존 시작 경로를 본문 없이 부른다", async () => {
    const fetchImpl = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(async () => new Response("{}", { status: 409 }));
    await createReviewApi(fetchImpl).startExtraction(C);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    const [url, init] = fetchImpl.mock.calls[0]!;
    expect([init.method, url, init.body]).toEqual(["POST", `/api/v1/admin/collections/${C}/extraction`, undefined]);
  });

  it("서버가 거절한 이유를 보여 주고, 끊긴 응답은 실패로 단정하지 않는다", () => {
    const text = (type: string) => extractionFailureText(conflict({ loc: ["body"], type }));
    expect(text("not_ai_ready")).toContain("가림을 마치지 않은");
    expect(text("budget_exceeded")).toContain("한도를 넘어");
    expect(text("attempts_exhausted")).toContain("횟수를 모두");
    expect(text("not_extractable")).toContain("시작할 수 없는 상태");
    expect(extractionFailureText({ status: 503, error: { code: "AI_UNAVAILABLE", details: [] } })).toContain("설정이 없어");
    expect(extractionFailureText({ status: null, error: null })).toContain("이미 진행 중일 수 있으니");
  });
});

describe("추출 실패 화면", () => {
  const view = (failure_reason: FailureReason | null, attempts_used = 1) => failureView({ failure_reason, attempts_used, attempts_limit: 3 });

  it("사유마다 하나의 동작만 고른다", () => {
    expect(view("timeout")).toMatchObject({ action: "retry", remaining: 2 });
    expect(view("expired").action).toBe("retry");
    expect(view("redaction_required", 0).action).toBe("revert");
    expect(view("hash_mismatch", 0).action).toBe("revert");
    expect(view("refusal").action).toBe("list");
    expect(view(null).action).toBe("list");
  });

  it("횟수를 다 썼으면 사유와 상관없이 목록만", () => {
    expect(view("timeout", 3)).toMatchObject({ action: "list", remaining: 0 });
    expect(view("redaction_required", 3).action).toBe("list");
  });

  it("서버가 모르는 새 사유를 보내도 깨지지 않는다", () => {
    expect(view("brand_new" as FailureReason).action).toBe("list");
  });

  it("응답이 끊긴 재시도는 실패로 단정하지 않고, 409는 이유를 알린다", () => {
    expect(extractionFailureText({ status: 503, error: { code: "SERVICE_UNAVAILABLE", details: [] } })).toContain("이미 진행 중일 수 있으니");
    expect(extractionFailureText({ status: 503, error: { code: "AI_UNAVAILABLE", details: [] } })).toContain("설정이 없어");
    expect(extractionFailureText(conflict({ loc: ["body", "attempt_id"], type: "attempt_mismatch" }))).toContain("다른 시도");
  });
});

describe("응답 모양·문구·키보드", () => {
  const extraction = { collection_id: C, status: "PENDING_REVIEW", attempts_used: 1, attempts_limit: 3, current_attempt_id: null, items: [item(1)] };

  it("모양이 다르면 받지 않는다", () => {
    expect(parseExtraction(extraction)?.items).toHaveLength(1);
    expect(parseExtraction({ ...extraction, items: [{ ...item(1), status: "PUBLISHED" }] })).toBeNull();
    expect(parseExtraction({ ...extraction, items: [{ ...item(1), version: "1" }] })).toBeNull();
    expect(parseMatches({ items: [match(1, "HOLD")] })?.[uuid(1)]?.decision).toBe("HOLD");
    expect(parseMatches({ items: [{ item_id: "x" }] })).toBeNull();
    expect(parseMatches({ items: [{ ...match(1, "HOLD"), item_version: undefined }] })).toBeNull();
  });

  it("검수 오류를 칸 이름과 함께 풀어 쓴다", () => {
    expect(errorText({ field: "regular_price", type: "below_sale" })).toBe("정상가(원): 판매가보다 낮아요. 근거 이미지와 비교해 주세요");
    expect(errorText({ field: "promotion_end", type: "range" })).toContain("행사 끝");
    expect(errorText({ field: "brand", type: "새 오류" })).toBe("브랜드: 값을 확인해 주세요");
  });

  it("↑↓·Enter는 입력 중이거나 버튼 위에서는 그 칸의 몫이다", () => {
    const row = { editing: false, control: false };
    expect(["ArrowDown", "ArrowUp", "Enter", "a"].map((key) => rowKeyAction(key, row))).toEqual(["next", "previous", "toggle", null]);
    expect(["ArrowDown", "Enter"].map((key) => rowKeyAction(key, { editing: true, control: true }))).toEqual([null, null]);
    expect(["ArrowDown", "Enter"].map((key) => rowKeyAction(key, { editing: false, control: true }))).toEqual(["next", null]);
  });
});
