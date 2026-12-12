import { describe, expect, it } from "vitest";

import { parseErrorBody, type AdminApiResult } from "@/lib/admin/api";
import {
  formatKstDateTime,
  formatPeriod,
  isValidDate,
  kstDateOf,
  kstEndAfterLastDay,
  kstLocalNow,
  kstLocalOf,
  kstLocalToOffset,
  kstStartOf,
  lastDayOf,
  startDayOf,
} from "@/lib/admin/kst";
import {
  PRICE_CONFLICT,
  PRICE_MESSAGES,
  cleanWon,
  fieldsFor,
  formatConditions,
  mapPriceFailure,
  mapPromotionFailure,
  mapSourceFailure,
  messageByType,
  SOURCE_STORE_MISMATCH,
  newIdempotencyKey,
  parseConfirmPeriod,
  parsePriceDetail,
  parsePriceRecord,
  parsePromotion,
  parsePriceSource,
  priceLabels,
  priceSummary,
  PROMOTION_ACTIVE_RANGE,
  validateConfirmPeriod,
  validatePriceInput,
  validatePromotionCreate,
  validatePromotionPatch,
  validateRevoke,
  validateSourceCreate,
  IDEMPOTENCY_KEY_PATTERN,
} from "@/lib/admin/prices";

const SP = "11111111-1111-4111-8111-111111111111";
const SRC = "22222222-2222-4222-8222-222222222222";
const PROMO = "33333333-3333-4333-8333-333333333333";
const STORE = "44444444-4444-4444-8444-444444444444";
const OTHER = "55555555-5555-4555-8555-555555555555";
const KEY = "web-0b9f1c2e-1111-4111-8111-111111111111";

function failed(status: number, details: unknown[] = []): Extract<AdminApiResult, { ok: false }> {
  return { ok: false, status, error: parseErrorBody({ error: { code: "X", message: "m", details } }) };
}

describe("KST 변환(시작 포함·종료 제외)", () => {
  it("시작일 → 그날 00:00+09:00, 마지막 날 → 다음 날 00:00+09:00", () => {
    expect(kstStartOf("2026-12-01")).toBe("2026-12-01T00:00:00+09:00");
    expect(kstEndAfterLastDay("2026-12-13")).toBe("2026-12-14T00:00:00+09:00");
  });

  it("월말·연말·윤년 경계", () => {
    expect(kstEndAfterLastDay("2026-12-31")).toBe("2027-01-01T00:00:00+09:00");
    expect(kstEndAfterLastDay("2028-02-28")).toBe("2028-02-29T00:00:00+09:00");
    expect(kstEndAfterLastDay("2027-02-28")).toBe("2027-03-01T00:00:00+09:00");
    expect(kstEndAfterLastDay("2026-04-30")).toBe("2026-05-01T00:00:00+09:00");
  });

  it("없는 날짜·형식 오류는 null", () => {
    expect(isValidDate("2027-02-29")).toBe(false);
    expect(kstStartOf("2026-13-01")).toBeNull();
    expect(kstEndAfterLastDay("2026-1-1")).toBeNull();
  });

  it("UTC 응답 → KST 날짜·마지막 날(왕복)", () => {
    // 14일 00:00 KST = 13일 15:00 UTC → 마지막 날 13일
    expect(lastDayOf("2026-12-13T15:00:00Z")).toBe("2026-12-13");
    expect(startDayOf("2026-11-30T15:00:00Z")).toBe("2026-12-01");
    expect(kstDateOf("2026-12-12T15:30:00Z")).toBe("2026-12-13");
    // 자정이 아니면 날짜로 되돌리지 않는다
    expect(lastDayOf("2026-12-13T16:00:00Z")).toBeNull();
    for (const day of ["2026-12-31", "2028-02-28", "2026-03-01"]) {
      const until = kstEndAfterLastDay(day) as string;
      expect(lastDayOf(new Date(until).toISOString())).toBe(day);
    }
  });

  it("관측 일시(datetime-local) ↔ 오프셋", () => {
    expect(kstLocalToOffset("2026-12-12T09:05")).toBe("2026-12-12T09:05:00+09:00");
    expect(kstLocalToOffset("2026-12-12T24:00")).toBeNull();
    expect(kstLocalToOffset("2026-12-12 09:05")).toBeNull();
    expect(kstLocalNow(new Date("2026-12-12T15:30:00Z"))).toBe("2026-12-13T00:30");
    expect(kstLocalOf("2026-12-12T00:05:00Z")).toBe("2026-12-12T09:05");
  });

  it("표시", () => {
    expect(formatKstDateTime("2026-12-12T05:05:00Z")).toBe("2026년 12월 12일 14:05");
    expect(formatPeriod("2026-11-30T15:00:00Z", "2026-12-13T15:00:00Z")).toBe("2026년 12월 1일부터 ~ 2026년 12월 13일까지");
    expect(formatPeriod(null, null)).toBe("기간 모름");
    expect(formatPeriod(null, "2026-12-13T15:00:00Z")).toBe("시작일 미상 ~ 2026년 12월 13일까지");
    expect(formatPeriod("2026-11-30T15:00:00Z", null)).toBe("2026년 12월 1일부터 ~ 종료일 미상");
  });
});

describe("금액 입력 정리(산술 없음)", () => {
  it("쉼표·공백·원 제거, 앞의 0 제거", () => {
    expect(cleanWon(" 1,290원 ")).toEqual({ ok: true, value: "1290" });
    expect(cleanWon("0012 900")).toEqual({ ok: true, value: "12900" });
    expect(cleanWon("99,999,999")).toEqual({ ok: true, value: "99999999" });
  });
  it("거부: 빈 값·숫자 아님·0·1억 이상", () => {
    expect(cleanWon("  ")).toEqual({ ok: false, reason: "empty" });
    expect(cleanWon("1.5")).toEqual({ ok: false, reason: "format" });
    expect(cleanWon("-100")).toEqual({ ok: false, reason: "format" });
    expect(cleanWon("０")).toEqual({ ok: false, reason: "format" });
    expect(cleanWon("000")).toEqual({ ok: false, reason: "zero" });
    expect(cleanWon("100,000,000")).toEqual({ ok: false, reason: "tooLarge" });
  });
});

describe("유형별 칸", () => {
  it("계약 보완 1 표", () => {
    expect(fieldsFor("PROMOTION")).toMatchObject({ promotion: true, period: false, description: "optional", bundle: false });
    expect(fieldsFor("REGULAR")).toMatchObject({ promotion: false, period: true, description: "none", cardIssuer: false });
    expect(fieldsFor("MEMBER")).toMatchObject({ description: "required", cardIssuer: false });
    expect(fieldsFor("CARD")).toMatchObject({ description: "required", cardIssuer: true });
    expect(fieldsFor("BULK")).toMatchObject({ bundle: true, buyFree: false, description: "optional" });
    expect(fieldsFor("MULTIBUY")).toMatchObject({ buyFree: true, bundle: false });
    expect(fieldsFor("CLEARANCE")).toMatchObject({ description: "optional", purchaseLimit: true });
  });
  it("판매가 레이블", () => {
    expect(priceLabels("MULTIBUY", "2")).toEqual({ sale: "판매가(2개 값)", regular: "정상가(2개 값)" });
    expect(priceLabels("BULK", undefined, "3").sale).toBe("판매가(3개 묶음 총액)");
    expect(priceLabels("REGULAR").sale).toBe("판매가");
  });
});

describe("멱등 키", () => {
  it("T04 형식", () => {
    const key = newIdempotencyKey();
    expect(key).toMatch(IDEMPOTENCY_KEY_PATTERN);
    expect(newIdempotencyKey(() => "abc")).toBe("web-abc");
    expect(newIdempotencyKey()).not.toBe(key);
  });
});

const base = {
  store_product_id: SP,
  price_type: "REGULAR",
  sale_price: "1,290",
  regular_price: "",
  source_id: SRC,
  observed_at: "2026-12-12T09:05",
  valid_from: "",
  valid_until: "",
  idempotency_key: KEY,
};

describe("가격 입력 검증", () => {
  it("일반가: 최소 본문", () => {
    expect(validatePriceInput(base, { mode: "create", needsQuantity: false })).toEqual({
      ok: true,
      value: {
        store_product_id: SP,
        price_type: "REGULAR",
        sale_price: "1290",
        regular_price: null,
        promotion_id: null,
        source_id: SRC,
        conditions: {},
        observed_at: "2026-12-12T09:05:00+09:00",
        valid_from: null,
        valid_until: null,
        idempotency_key: KEY,
      },
    });
  });

  it("기간: 마지막 날(포함) → 다음 날 00:00 KST, 한쪽만도 허용", () => {
    const result = validatePriceInput({ ...base, valid_from: "2026-12-01", valid_until: "2026-12-13" }, { mode: "create", needsQuantity: false });
    expect(result).toMatchObject({ ok: true, value: { valid_from: "2026-12-01T00:00:00+09:00", valid_until: "2026-12-14T00:00:00+09:00" } });
    const onlyEnd = validatePriceInput({ ...base, valid_until: "2026-12-13" }, { mode: "create", needsQuantity: false });
    expect(onlyEnd).toMatchObject({ ok: true, value: { valid_from: null, valid_until: "2026-12-14T00:00:00+09:00" } });
  });

  it("행사가: 행사 필수, 기간은 보내지 않음(서버가 행사 기간 복사)", () => {
    const missing = validatePriceInput({ ...base, price_type: "PROMOTION", valid_from: "2026-12-01" }, { mode: "create", needsQuantity: false });
    expect(missing).toMatchObject({ ok: false, fieldErrors: { promotion_id: PRICE_MESSAGES.promotionRequired } });
    const ok = validatePriceInput({ ...base, price_type: "PROMOTION", promotion_id: PROMO, valid_from: "2026-12-01" }, { mode: "create", needsQuantity: false });
    expect(ok.ok && ok.value).toMatchObject({ promotion_id: PROMO });
    expect(ok.ok && "valid_from" in ok.value).toBe(false);
  });

  it("다른 유형은 행사를 보내지 않음(남은 선택값 무시)", () => {
    const result = validatePriceInput({ ...base, promotion_id: PROMO }, { mode: "create", needsQuantity: false });
    expect(result.ok && result.value.promotion_id).toBeNull();
  });

  it("N+M: 사는·더 주는 개수 필수, 조건 설명 선택", () => {
    const missing = validatePriceInput({ ...base, price_type: "MULTIBUY" }, { mode: "create", needsQuantity: false });
    expect(missing).toMatchObject({ ok: false, fieldErrors: { buy_count: PRICE_MESSAGES.buyCount, free_count: PRICE_MESSAGES.freeCount } });
    const ok = validatePriceInput({ ...base, price_type: "MULTIBUY", buy_count: "1", free_count: "1", purchase_limit: "2" }, { mode: "create", needsQuantity: false });
    expect(ok).toMatchObject({ ok: true, value: { buy_count: 1, free_count: 1, conditions: { purchase_limit: 2 } } });
    expect(validatePriceInput({ ...base, price_type: "MULTIBUY", buy_count: "100", free_count: "0" }, { mode: "create", needsQuantity: false })).toMatchObject({
      ok: false,
      fieldErrors: { buy_count: PRICE_MESSAGES.buyCount, free_count: PRICE_MESSAGES.freeCount },
    });
  });

  it("묶음: 묶음 수량 2~99 필수", () => {
    expect(validatePriceInput({ ...base, price_type: "BULK", bundle_quantity: "1" }, { mode: "create", needsQuantity: false })).toMatchObject({
      ok: false,
      fieldErrors: { bundle_quantity: PRICE_MESSAGES.bundle },
    });
    expect(validatePriceInput({ ...base, price_type: "BULK", bundle_quantity: "3" }, { mode: "create", needsQuantity: false })).toMatchObject({
      ok: true,
      value: { conditions: { bundle_quantity: 3 } },
    });
  });

  it("회원·카드: 조건 설명 필수, 카드사는 카드만, 일반가는 설명을 보내지 않음", () => {
    expect(validatePriceInput({ ...base, price_type: "MEMBER", description: "  " }, { mode: "create", needsQuantity: false })).toMatchObject({
      ok: false,
      fieldErrors: { description: PRICE_MESSAGES.descriptionRequired },
    });
    expect(
      validatePriceInput({ ...base, price_type: "CARD", description: " OO카드  결제 ", card_issuer: "OO카드" }, { mode: "create", needsQuantity: false }),
    ).toMatchObject({ ok: true, value: { conditions: { description: "OO카드 결제", card_issuer: "OO카드" } } });
    expect(
      validatePriceInput({ ...base, price_type: "MEMBER", description: "멤버십", card_issuer: "무시" }, { mode: "create", needsQuantity: false }),
    ).toMatchObject({ ok: true, value: { conditions: { description: "멤버십" } } });
    const regular = validatePriceInput({ ...base, description: "남은 값" }, { mode: "create", needsQuantity: false });
    expect(regular.ok && regular.value.conditions).toEqual({});
  });

  it("금액 형식 오류는 필드 옆", () => {
    expect(validatePriceInput({ ...base, sale_price: "", regular_price: "abc" }, { mode: "create", needsQuantity: false })).toMatchObject({
      ok: false,
      fieldErrors: { sale_price: PRICE_MESSAGES.saleRequired, regular_price: PRICE_MESSAGES.wonFormat },
    });
    expect(validatePriceInput({ ...base, sale_price: "0" }, { mode: "create", needsQuantity: false })).toMatchObject({
      ok: false,
      fieldErrors: { sale_price: PRICE_MESSAGES.wonZero },
    });
  });

  it("정상가 < 판매가는 웹이 판정하지 않는다(API 422)", () => {
    expect(validatePriceInput({ ...base, sale_price: "2000", regular_price: "1000" }, { mode: "create", needsQuantity: false }).ok).toBe(true);
  });

  it("무규격 신선 상품: 용량·단위 필수, 입수 기본 1", () => {
    expect(validatePriceInput(base, { mode: "create", needsQuantity: true })).toMatchObject({
      ok: false,
      fieldErrors: { quantity: PRICE_MESSAGES.quantityFormat, quantity_unit: PRICE_MESSAGES.unitRequired },
    });
    expect(validatePriceInput({ ...base, quantity: "0.000", quantity_unit: "g" }, { mode: "create", needsQuantity: true })).toMatchObject({
      ok: false,
      fieldErrors: { quantity: PRICE_MESSAGES.quantityFormat },
    });
    expect(validatePriceInput({ ...base, quantity: "453.5", quantity_unit: "g" }, { mode: "create", needsQuantity: true })).toMatchObject({
      ok: true,
      value: { quantity: "453.5", quantity_unit: "g", pack_count: 1 },
    });
    // 규격 있는 상품이면 용량을 보내지 않는다(서버가 상품 규격 복사)
    const spec = validatePriceInput({ ...base, quantity: "120", quantity_unit: "g" }, { mode: "create", needsQuantity: false });
    expect(spec.ok && "quantity" in spec.value).toBe(false);
  });

  it("관측 일시 필수·형식, 정정은 store_product_id 없음", () => {
    expect(validatePriceInput({ ...base, observed_at: "2026-12-12T00:05:07.123Z" }, { mode: "correct", needsQuantity: false })).toMatchObject({
      ok: true,
      value: { observed_at: "2026-12-12T00:05:07.123Z" },
    });
    expect(validatePriceInput({ ...base, observed_at: "2026-12-12T00:05:07" }, { mode: "correct", needsQuantity: false }).ok).toBe(false);
    expect(validatePriceInput({ ...base, observed_at: "" }, { mode: "create", needsQuantity: false })).toMatchObject({
      ok: false,
      fieldErrors: { observed_at: PRICE_MESSAGES.observedRequired },
    });
    const correct = validatePriceInput({ ...base, store_product_id: "" }, { mode: "correct", needsQuantity: false });
    expect(correct.ok && "store_product_id" in correct.value).toBe(false);
    expect(validatePriceInput({ ...base, store_product_id: "" }, { mode: "create", needsQuantity: false })).toMatchObject({
      ok: false,
      fieldErrors: { store_product_id: PRICE_MESSAGES.storeProductRequired },
    });
  });

  it("멱등 키 형식이 틀리면 폼 오류", () => {
    expect(validatePriceInput({ ...base, idempotency_key: "짧음" }, { mode: "create", needsQuantity: false })).toMatchObject({ ok: false, fieldErrors: { _form: expect.any(String) } });
  });
});

describe("철회·출처·행사 입력", () => {
  it("철회 사유 1~500", () => {
    expect(validateRevoke({ reason: "  가격 잘못  입력 " })).toEqual({ ok: true, value: { reason: "가격 잘못 입력" } });
    expect(validateRevoke({ reason: " " })).toMatchObject({ ok: false, fieldErrors: { reason: PRICE_MESSAGES.reasonRequired } });
    expect(validateRevoke({ reason: "가".repeat(501) })).toMatchObject({ ok: false, fieldErrors: { reason: PRICE_MESSAGES.reasonTooLong } });
  });

  it("출처: 전단지·영수증·가격표는 마트 필수, 직접 확인은 공유 가능", () => {
    expect(validateSourceCreate({ source_type: "FLYER", label: "12월 전단", shared: "true", store_id: STORE })).toMatchObject({
      ok: false,
      fieldErrors: { store_id: PRICE_MESSAGES.sourceStoreRequired },
    });
    expect(validateSourceCreate({ source_type: "MANUAL", label: "매장 방문", shared: "true", store_id: STORE })).toEqual({
      ok: true,
      value: { source_type: "MANUAL", label: "매장 방문", store_id: null },
    });
    expect(validateSourceCreate({ source_type: "BULK_IMPORT", label: "x" })).toMatchObject({ ok: false, fieldErrors: { source_type: PRICE_MESSAGES.sourceTypeRequired } });
  });

  it("행사: 기간 모름은 둘 다 null, 날짜는 KST 경계", () => {
    const common = { store_id: STORE, source_id: SRC, title: " 연말  행사 ", description: "" };
    expect(validatePromotionCreate({ ...common, period_unknown: "true", valid_from: "2026-12-01" })).toEqual({
      ok: true,
      value: { store_id: STORE, source_id: SRC, title: "연말 행사", description: null, valid_from: null, valid_until: null },
    });
    expect(validatePromotionCreate({ ...common, valid_from: "2026-12-01", valid_until: "2026-12-13" })).toMatchObject({
      ok: true,
      value: { valid_from: "2026-12-01T00:00:00+09:00", valid_until: "2026-12-14T00:00:00+09:00" },
    });
  });

  it("행사 수정·기간 확정", () => {
    expect(validatePromotionPatch({ title: " 새 이름 ", description: null })).toEqual({ ok: true, value: { title: "새 이름", description: null } });
    expect(validatePromotionPatch({ store_id: STORE })).toMatchObject({ ok: false });
    expect(validatePromotionPatch({})).toMatchObject({ ok: false, fieldErrors: { _form: PRICE_MESSAGES.noChanges } });
    expect(validateConfirmPeriod({ valid_from: "2026-12-01", valid_until: "", idempotency_key: KEY })).toMatchObject({
      ok: false,
      fieldErrors: { valid_until: PRICE_MESSAGES.periodBothRequired },
    });
    expect(validateConfirmPeriod({ valid_from: "2026-12-01", valid_until: "2026-12-13", idempotency_key: KEY })).toEqual({
      ok: true,
      value: { valid_from: "2026-12-01T00:00:00+09:00", valid_until: "2026-12-14T00:00:00+09:00", idempotency_key: KEY },
    });
  });
});

const rawRecord = {
  id: OTHER,
  store_id: STORE,
  store_name: "행복마트",
  store_product_id: SP,
  product_id: PROMO,
  product_name: "신라면",
  price_type: "MULTIBUY",
  sale_price: "4980",
  regular_price: null,
  promotion_id: null,
  promotion_title: null,
  source_id: SRC,
  source_type: "FLYER",
  source_label: "12월 전단",
  buy_count: 1,
  free_count: 1,
  conditions: { purchase_limit: 2 },
  quantity: "120",
  quantity_unit: "g",
  pack_count: 5,
  observed_at: "2026-12-12T00:05:00Z",
  valid_from: null,
  valid_until: "2026-12-13T15:00:00Z",
  published_at: "2026-12-12T00:06:00Z",
  supersedes_id: null,
  superseded_at: null,
  revoked_at: null,
  revoke_reason: null,
  created_by_name: "운영자",
  state: "CURRENT",
};

describe("응답 파싱", () => {
  it("가격 기록·상세·조건 요약", () => {
    const record = parsePriceRecord(rawRecord);
    expect(record).toMatchObject({ priceType: "MULTIBUY", salePrice: "4980", regularPrice: null, buyCount: 1, state: "CURRENT" });
    expect(record && formatConditions(record)).toBe("1+1 · 1회 2개 한도");
    expect(parsePriceRecord({ ...rawRecord, sale_price: 4980 })).toBeNull();
    expect(parsePriceRecord({ ...rawRecord, conditions: { unknown: 1 } })).toBeNull();
    expect(parsePriceRecord({ ...rawRecord, state: "ACTIVE" })).toBeNull();
    expect(parsePriceDetail({ ...rawRecord, chain: [rawRecord] })?.chain).toHaveLength(1);
    expect(parsePriceDetail(rawRecord)).toBeNull();
  });

  it("행사·출처·기간 확정", () => {
    const promotion = {
      id: PROMO,
      store_id: STORE,
      store_name: "행복마트",
      source_id: SRC,
      source_type: "FLYER",
      source_label: "전단",
      title: "연말",
      description: null,
      valid_from: null,
      valid_until: null,
      active: true,
      current_price_count: 3,
      replaces_id: null,
      replaced_by_id: OTHER,
      created_at: "2026-12-12T00:00:00Z",
      updated_at: "2026-12-12T00:00:00Z",
    };
    expect(parsePromotion(promotion)).toMatchObject({ currentPriceCount: 3, replacedById: OTHER });
    expect(parsePromotion({ ...promotion, current_price_count: -1 })).toBeNull();
    expect(parseConfirmPeriod({ promotion, corrected_count: 3 })).toMatchObject({ correctedCount: 3 });
    expect(
      parsePriceSource({ id: SRC, source_type: "MANUAL", label: "방문", store_id: null, store_name: null, created_by_name: "운영자", created_at: "2026-12-12T00:00:00Z" }),
    ).toMatchObject({ storeId: null });
  });
});

describe("오류 매핑(계약 보완 1·2)", () => {
  it("409 duplicate_price → 판매가 옆 + 기존 기록 id", () => {
    const failure = mapPriceFailure(failed(409, [{ loc: ["body", "sale_price"], type: "duplicate_price", message: "", existing_price_id: OTHER }]));
    expect(failure).toMatchObject({ kind: "conflict", fieldErrors: { sale_price: PRICE_CONFLICT.duplicate }, existingPriceId: OTHER });
  });

  it("409 retry·idempotency_mismatch·no_change·revoked·superseded·already_revoked", () => {
    expect(mapPriceFailure(failed(409, [{ loc: ["body"], type: "retry", message: "" }])).formError).toBe(PRICE_CONFLICT.retry);
    expect(mapPriceFailure(failed(409, [{ loc: ["body", "idempotency_key"], type: "idempotency_mismatch", message: "" }]))).toMatchObject({
      formError: PRICE_CONFLICT.mismatch,
      renewKey: true,
    });
    expect(mapPriceFailure(failed(409, [{ loc: ["body"], type: "no_change", message: "" }])).formError).toBe(PRICE_CONFLICT.noChange);
    expect(mapPriceFailure(failed(409, [{ loc: ["path", "id"], type: "revoked", message: "" }])).formError).toBe(PRICE_CONFLICT.revoked);
    expect(mapPriceFailure(failed(409, [{ loc: ["path", "id"], type: "superseded", message: "", latest_price_id: OTHER }]))).toMatchObject({
      formError: PRICE_CONFLICT.superseded,
      latestPriceId: OTHER,
    });
    expect(mapPriceFailure(failed(409, [{ loc: ["path", "id"], type: "already_revoked", message: "" }])).formError).toBe(PRICE_CONFLICT.alreadyRevoked);
  });

  it("422 필드·조건 키·inactive", () => {
    const failure = mapPriceFailure(
      failed(422, [
        { loc: ["body", "store_product_id"], type: "inactive", message: "" },
        { loc: ["body", "conditions", "description"], type: "missing", message: "" },
        { loc: ["body", "conditions", "weird"], type: "extra_forbidden", message: "" },
        { loc: ["body", "quantity"], type: "spec_mismatch", message: "" },
        { loc: ["body", "regular_price"], type: "regular_below_sale", message: "" },
      ]),
    );
    expect(Object.keys(failure.fieldErrors).sort()).toEqual(["conditions", "description", "quantity", "regular_price", "store_product_id"]);
    expect(failure.fieldErrors.quantity).toContain("다른 규격이면 다른 상품");
  });

  it("422 source_store_mismatch(계약 보완 3) → 출처 옆", () => {
    const mismatch = [{ loc: ["body", "source_id"], type: "source_store_mismatch", message: "" }];
    expect(mapPriceFailure(failed(422, mismatch)).fieldErrors).toEqual({ source_id: SOURCE_STORE_MISMATCH });
    expect(mapPromotionFailure(failed(422, mismatch)).fieldErrors.source_id).toBe(SOURCE_STORE_MISMATCH);
    expect(mapSourceFailure(failed(422, [{ loc: ["body", "store_id"], type: "inactive", message: "" }])).fieldErrors.store_id).toContain("비활성 마트");
  });

  it("행사: already_confirmed·inactive 가격 목록", () => {
    expect(mapPromotionFailure(failed(409, [{ loc: ["path", "id"], type: "already_confirmed", message: "", new_promotion_id: OTHER }]))).toMatchObject({
      newPromotionId: OTHER,
      formError: PRICE_CONFLICT.alreadyConfirmed,
    });
    const inactive = mapPromotionFailure(
      failed(422, [
        { loc: ["body"], type: "inactive", message: "", price_ids: [SP, OTHER, "not-a-uuid"] },
      ]),
    );
    expect(inactive.inactivePriceIds).toEqual([SP, OTHER]);
    expect(mapPromotionFailure(failed(422, [{ loc: ["body", "store_id"], type: "inactive", message: "" }])).fieldErrors.store_id).toContain("비활성 마트");
  });

  it("contract.md 5.3 422 type 문구", () => {
    const one = (loc: (string | number)[], type: string) => mapPriceFailure(failed(422, [{ loc, type, message: "" }]));
    expect(one(["body", "regular_price"], "below_sale").fieldErrors.regular_price).toBe(messageByType("regular_price", "below_sale"));
    expect(one(["body", "observed_at"], "future").fieldErrors.observed_at).toContain("미래");
    expect(one(["body", "observed_at"], "range").fieldErrors.observed_at).toContain("2020년");
    expect(one(["body", "valid_until"], "range").fieldErrors.valid_until).toContain("마지막 날");
    expect(one(["body", "promotion_id"], "other_store").fieldErrors.promotion_id).toContain("같은 마트");
    expect(one(["body", "promotion_id"], "missing").fieldErrors.promotion_id).toContain("찾을 수 없어요");
    expect(one(["body", "valid_from"], "promotion_period").fieldErrors.valid_from).toContain("행사");
    expect(one(["body", "quantity"], "spec_mismatch").fieldErrors.quantity).toContain("다른 규격이면 다른 상품");
    expect(one(["body", "quantity_unit"], "incompatible_unit").fieldErrors.quantity_unit).toContain("단·망·팩");
    expect(one(["body", "buy_count"], "not_allowed").fieldErrors.buy_count).toContain("쓸 수 없는");
    expect(one(["body", "conditions", "description"], "missing").fieldErrors.description).toBe(PRICE_MESSAGES.descriptionRequired);
    // 정정 대상 비활성: 폼 위
    expect(one(["path", "id"], "inactive")).toMatchObject({ formError: expect.stringContaining("철회는 할 수 있어요"), fieldErrors: {} });
    // 행사: has_period·replaced
    expect(mapPromotionFailure(failed(422, [{ loc: ["path", "id"], type: "has_period", message: "" }])).formError).toContain("기간 모름 행사만");
    expect(mapPromotionFailure(failed(422, [{ loc: ["body", "active"], type: "replaced", message: "" }])).formError).toContain("다시 활성화할 수 없어요");
    expect(mapPromotionFailure(failed(422, [{ loc: ["body", "valid_until"], type: "range", message: "" }])).fieldErrors.valid_until).toContain("마지막 날");
    expect(mapSourceFailure(failed(422, [{ loc: ["body", "store_id"], type: "missing", message: "" }])).fieldErrors.store_id).toBe(PRICE_MESSAGES.sourceStoreRequired);
  });

  it("401·404", () => {
    expect(mapPriceFailure(failed(401)).kind).toBe("unauthenticated");
    expect(mapPriceFailure(failed(404)).formError).toContain("찾을 수 없어요");
  });
});

describe("정정: 손대지 않은 원본 기간 보존 (T08 리뷰 S1-2)", () => {
  const correct = (from: string, until: string) => validatePriceInput({ ...base, valid_from: from, valid_until: until }, { mode: "correct", needsQuantity: false });
  it.each([
    ["비자정 양쪽", "2026-12-10T12:00:00+09:00", "2026-12-15T18:00:00+09:00"],
    ["시작만", "2026-12-10T12:00:00+09:00", ""],
    ["끝만", "", "2026-12-15T18:00:00+09:00"],
    ["초·소수초·UTC", "2026-12-10T03:00:07.123456Z", "2026-12-15T09:00:00.5Z"],
    ["자정 경계도 그대로", "2026-12-14T00:00:00+09:00", "2026-12-21T00:00:00+09:00"],
  ])("%s: 금액만 고치면 본문 기간이 원본과 바이트 단위로 같다", (_name, from, until) => {
    const result = validatePriceInput({ ...base, sale_price: "990", valid_from: from, valid_until: until }, { mode: "correct", needsQuantity: false });
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.value.valid_from).toBe(from === "" ? null : from);
    expect(result.value.valid_until).toBe(until === "" ? null : until);
    expect(result.value.sale_price).toBe("990");
  });
  it("명시적 지우기(빈칸) → null, 날짜 변경 → KST 00:00 경계", () => {
    expect(correct("", "")).toMatchObject({ ok: true, value: { valid_from: null, valid_until: null } });
    expect(correct("2026-12-14", "2026-12-20")).toMatchObject({
      ok: true,
      value: { valid_from: "2026-12-14T00:00:00+09:00", valid_until: "2026-12-21T00:00:00+09:00" },
    });
  });
  it("새 입력은 날짜만 받는다(시각 문자열·오프셋 없는 시각은 거부)", () => {
    expect(validatePriceInput({ ...base, valid_from: "2026-12-10T12:00:00+09:00" }, { mode: "create", needsQuantity: false })).toMatchObject({
      ok: false,
      fieldErrors: { valid_from: PRICE_MESSAGES.dateFormat },
    });
    expect(correct("2026-12-10T12:00:00", "")).toMatchObject({ ok: false, fieldErrors: { valid_from: PRICE_MESSAGES.dateFormat } });
  });
  it("자정이 아닌 원본은 표시에 KST 시각까지 나온다", () => {
    expect(formatPeriod("2026-12-10T12:00:00+09:00", "2026-12-15T18:00:00+09:00")).toBe("2026년 12월 10일 12:00부터 ~ 2026년 12월 15일 18:00 전까지");
  });
});

describe("확인 요약 = 실제 제출 본문 (T08 리뷰 S2-3)", () => {
  const source = { sourceType: "PRICE_TAG" as const, label: "매장 가격표" };
  const summarize = (input: Record<string, string>) => {
    const result = validatePriceInput({ ...base, ...input }, { mode: "create", needsQuantity: false });
    if (!result.ok) throw new Error(JSON.stringify(result.fieldErrors));
    return { body: result.value, rows: Object.fromEntries(priceSummary(result.value, { source }).map((row) => [row.label, row.value])) };
  };
  it("카드가: 카드사·조건 설명·구매 한도", () => {
    const { body, rows } = summarize({ price_type: "CARD", sale_price: "2,580", regular_price: "2,980", description: "두비카드 결제 시", card_issuer: "두비카드", purchase_limit: "2" });
    expect(body.conditions).toEqual({ description: "두비카드 결제 시", card_issuer: "두비카드", purchase_limit: 2 });
    expect(rows).toMatchObject({ 유형: "카드 할인가", 조건: body.conditions.description, 카드사: body.conditions.card_issuer, "1회 구매 한도": "2개", 출처: "가격표 · 매장 가격표" });
  });
  it("회원가: 조건 설명", () => {
    const { body, rows } = summarize({ price_type: "MEMBER", sale_price: "2,680", description: "행복 멤버십" });
    expect(rows.조건).toBe(body.conditions.description);
    expect(rows.카드사).toBeUndefined();
  });
  it("구매 한도만 있는 일반가", () => {
    const { body, rows } = summarize({ purchase_limit: "3" });
    expect(body.conditions).toEqual({ purchase_limit: 3 });
    expect(rows["1회 구매 한도"]).toBe("3개");
    expect(rows.조건).toBeUndefined();
    expect(rows.기간).toBe("정하지 않음");
  });
  it("N+M·묶음 수량, 숨은 칸 값은 요약에도 없다", () => {
    const multibuy = summarize({ price_type: "MULTIBUY", buy_count: "2", free_count: "1", bundle_quantity: "5", card_issuer: "숨은 값" });
    expect(multibuy.rows.유형).toBe(`N+M 증정 ${multibuy.body.buy_count}+${multibuy.body.free_count}`);
    expect(multibuy.rows["묶음 수량"]).toBeUndefined();
    expect(multibuy.rows.카드사).toBeUndefined();
    const bulk = summarize({ price_type: "BULK", sale_price: "8,400", bundle_quantity: "3" });
    expect(bulk.rows["묶음 수량"]).toBe(`${bulk.body.conditions.bundle_quantity}개`);
  });
});

describe("range 오류 문구는 필드별로 다르다", () => {
  it("관측 시각·시작일·마지막 날", () => {
    const messages = ["observed_at", "valid_from", "valid_until"].map((field) => messageByType(field, "range"));
    expect(new Set(messages).size).toBe(3);
    expect(messages.every(Boolean)).toBe(true);
  });
});

describe("timestamp_format (계약 5.3, 리뷰 1차)", () => {
  it("시각 필드별 문구, 가격 실패 매핑에서 필드 옆에", () => {
    for (const field of ["observed_at", "valid_from", "valid_until"]) expect(messageByType(field, "timestamp_format")).toBeTruthy();
    const mapped = mapPriceFailure(failed(422, [{ loc: ["body", "observed_at"], msg: "x", type: "timestamp_format" }]));
    expect(mapped.fieldErrors.observed_at).toBe(messageByType("observed_at", "timestamp_format"));
  });
  it("웹이 보내는 시각은 모두 API 형식 규칙을 지킨다", () => {
    const API = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|[+-]\d{2}:\d{2})$/;
    for (const value of [kstStartOf("2026-12-14"), kstEndAfterLastDay("2026-12-31"), kstLocalToOffset("2026-12-12T09:05"), kstLocalToOffset(kstLocalNow())]) expect(value).toMatch(API);
  });
});

describe("마이크로초 자정 판정 (T08 리뷰 S3-R1)", () => {
  it("정확한 자정은 날짜, 자정 + 1µs는 시각", () => {
    expect(lastDayOf("2026-12-15T15:00:00.000000Z")).toBe("2026-12-15");
    expect(lastDayOf("2026-12-15T15:00:00Z")).toBe("2026-12-15");
    expect(lastDayOf("2026-12-15T15:00:00.000001Z")).toBeNull();
    expect(startDayOf("2026-12-13T15:00:00.000001Z")).toBeNull();
    expect(startDayOf("2026-12-13T15:00:00.000000Z")).toBe("2026-12-14");
    expect(formatPeriod(null, "2026-12-15T15:00:00.000001Z")).toBe("시작일 미상 ~ 2026년 12월 16일 00:00 전까지");
    expect(formatPeriod(null, "2026-12-15T15:00:00.000000Z")).toBe("시작일 미상 ~ 2026년 12월 15일까지");
  });
});

describe("정정 원본 시각의 오프셋 범위", () => {
  it("+08:60·+24:00 같은 오프셋은 원본으로 받지 않는다", () => {
    const correct = (value: string) => validatePriceInput({ ...base, observed_at: value }, { mode: "correct", needsQuantity: false }).ok;
    expect(correct("2026-12-12T08:35:00+09:00")).toBe(true);
    expect(correct("2026-12-12T08:35:00-23:59")).toBe(true);
    expect(correct("2026-12-12T08:35:00+08:60")).toBe(false);
    expect(correct("2026-12-12T08:35:00+24:00")).toBe(false);
  });
});

describe("범위 밖 행사 재활성화 (API 수정 2차)", () => {
  it("422 [body, active] range → 폼 위 문구", () => {
    expect(mapPromotionFailure(failed(422, [{ loc: ["body", "active"], msg: "x", type: "range" }]))).toMatchObject({ formError: PROMOTION_ACTIVE_RANGE, fieldErrors: {} });
    // 기간 칸의 range는 그대로 필드 옆
    expect(mapPromotionFailure(failed(422, [{ loc: ["body", "valid_until"], msg: "x", type: "range" }])).fieldErrors.valid_until).toBe(messageByType("valid_until", "range"));
  });
});
