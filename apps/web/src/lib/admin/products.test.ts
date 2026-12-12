import { describe, expect, it } from "vitest";

import { parseErrorBody, type AdminApiResult } from "@/lib/admin/api";
import { categoryLabels, withCategoryLabels, type Category, type ProductGroup } from "@/lib/admin/catalog";
import {
  BARCODE_MESSAGES,
  PRODUCT_MESSAGES,
  buildProductPatch,
  cleanBarcode,
  formatAttributes,
  formatEffectiveBase,
  formatSpec,
  gtinCheckDigitValid,
  deactivateBarcodeNote,
  groupOptionLabel,
  mapAliasFailure,
  mapBarcodeFailure,
  mapProductFailure,
  mapStoreProductFailure,
  parseItemsPage,
  parseProduct,
  parseProductDetail,
  parseQuery,
  parseStoreProduct,
  unitCompatible,
  unitsFor,
  validateAlias,
  validateBarcode,
  validateProductCreate,
  validateProductPatch,
  validateStoreProductCreate,
  validateStoreProductPatch,
  type Product,
} from "@/lib/admin/products";

const P = "11111111-1111-4111-8111-111111111111";
const G = "22222222-2222-4222-8222-222222222222";
const G2 = "22222222-2222-4222-8222-333333333333";
const C = "33333333-3333-4333-8333-333333333333";
const S = "44444444-4444-4444-8444-444444444444";
const OTHER = "55555555-5555-4555-8555-555555555555";

const rawProduct = {
  id: P,
  group_id: G,
  group_name: "라면",
  category_id: C,
  category_code: "noodle",
  product_type: "STANDARD",
  name: "신라면",
  brand: "농심",
  manufacturer: null,
  origin: null,
  quantity: "120",
  quantity_unit: "g",
  pack_count: 5,
  base_quantity: null,
  base_unit: null,
  effective_base_quantity: "100",
  effective_base_unit: "g",
  attributes: {},
  active: true,
  created_at: "2026-12-12T00:00:00Z",
  updated_at: "2026-12-12T00:00:00Z",
};

const product = parseProduct(rawProduct) as Product;

function failed(status: number, details: unknown[] = []): Extract<AdminApiResult, { ok: false }> {
  return { ok: false, status, error: parseErrorBody({ error: { code: "X", message: "m", details } }) };
}

describe("응답 파싱", () => {
  it("상품 관리자 항목을 화면 모양으로 바꾼다", () => {
    expect(product).toMatchObject({
      id: P,
      groupName: "라면",
      productType: "STANDARD",
      quantity: "120",
      quantityUnit: "g",
      packCount: 5,
      baseQuantity: null,
      effectiveBaseUnit: "g",
      attributes: {},
    });
  });

  it("계약과 다른 값(유형·단위·허용 밖 속성 키)은 거부", () => {
    expect(parseProduct({ ...rawProduct, product_type: "OTHER" })).toBeNull();
    expect(parseProduct({ ...rawProduct, quantity_unit: "lb" })).toBeNull();
    expect(parseProduct({ ...rawProduct, base_unit: "kg" })).toBeNull();
    expect(parseProduct({ ...rawProduct, attributes: { color: "red" } })).toBeNull();
    expect(parseProduct({ ...rawProduct, attributes: { storage: "HOT" } })).toBeNull();
    expect(parseProduct({ ...rawProduct, pack_count: "5" })).toBeNull();
  });

  it("속성은 허용 키만 그대로", () => {
    expect(parseProduct({ ...rawProduct, attributes: { grade: "1+", variety: "신동진", storage: "FROZEN" } })?.attributes).toEqual({
      grade: "1+",
      variety: "신동진",
      storage: "FROZEN",
    });
  });

  it("상세는 바코드·별칭 목록까지. 하나라도 틀리면 null", () => {
    const detail = parseProductDetail({
      ...rawProduct,
      barcodes: [{ id: OTHER, raw_code: "8801234567893", gtin: "08801234567893", created_at: "t" }],
      aliases: [{ id: S, alias: "辛라면", created_at: "t" }],
    });
    expect(detail?.barcodes[0]).toEqual({ id: OTHER, rawCode: "8801234567893", gtin: "08801234567893", createdAt: "t" });
    expect(detail?.aliases[0]?.alias).toBe("辛라면");
    expect(parseProductDetail({ ...rawProduct, barcodes: [{ id: OTHER }], aliases: [] })).toBeNull();
    expect(parseProductDetail({ ...rawProduct, aliases: [] })).toBeNull();
  });

  it("마트별 상품 항목과 페이지", () => {
    const raw = {
      id: OTHER,
      store_id: S,
      store_name: "행복마트",
      region_code: "mapo",
      store_effective_active: false,
      product_id: P,
      product_name: "신라면",
      store_label: null,
      active: true,
      effective_active: false,
      created_at: "t",
      updated_at: "t",
    };
    expect(parseStoreProduct(raw)).toMatchObject({ storeEffectiveActive: false, effectiveActive: false, storeLabel: null });
    expect(parseItemsPage({ items: [raw], next_cursor: "c" }, parseStoreProduct)?.nextCursor).toBe("c");
    expect(parseItemsPage({ items: [raw], next_cursor: "c".repeat(2049) }, parseStoreProduct)).toBeNull();
    expect(parseItemsPage({ items: [{ ...raw, active: "yes" }], next_cursor: null }, parseStoreProduct)).toBeNull();
  });
});

describe("규격 표시(산술 없음)", () => {
  it("낱개 용량 × 입수", () => {
    expect(formatSpec({ quantity: "120", quantityUnit: "g", packCount: 5 })).toBe("120g × 5");
    expect(formatSpec({ quantity: "1.5", quantityUnit: "L", packCount: 1 })).toBe("1.5L");
    expect(formatSpec({ quantity: "1000", quantityUnit: "g", packCount: 1 })).toBe("1,000g");
  });

  it("개·단·망·팩은 한글 단위", () => {
    expect(formatSpec({ quantity: "30", quantityUnit: "ea", packCount: 1 })).toBe("30개");
    expect(formatSpec({ quantity: "1", quantityUnit: "bunch", packCount: 1 })).toBe("1단");
    expect(formatSpec({ quantity: "2", quantityUnit: "net", packCount: 1 })).toBe("2망");
  });

  it("용량 없음(신선)·형식 오류", () => {
    expect(formatSpec({ quantity: null, quantityUnit: null, packCount: 1 })).toBe("규격 없음");
    expect(formatSpec({ quantity: "abc", quantityUnit: "g", packCount: 1 })).toBeNull();
  });

  it("실효 기준·속성", () => {
    expect(formatEffectiveBase(product)).toBe("100g당");
    expect(formatEffectiveBase({ effectiveBaseQuantity: "1", effectiveBaseUnit: "ea" })).toBe("1개당");
    expect(formatAttributes({ grade: "1+", storage: "REFRIGERATED" })).toEqual(["등급 1+", "냉장"]);
    expect(formatAttributes({})).toEqual([]);
  });
});

describe("단위 호환(화면 경고, 최종 판정은 API)", () => {
  it("g·kg ↔ g, mL·L ↔ mL, ea ↔ ea", () => {
    expect(unitCompatible("kg", "g")).toBe(true);
    expect(unitCompatible("L", "mL")).toBe(true);
    expect(unitCompatible("ea", "ea")).toBe(true);
    expect(unitCompatible("g", "mL")).toBe(false);
    expect(unitCompatible("ea", "g")).toBe(false);
  });

  it("단·망·팩·단위 없음은 검사하지 않는다", () => {
    expect(unitCompatible("bunch", "g")).toBe(true);
    expect(unitCompatible(null, "g")).toBe(true);
  });

  it("규격 상품은 단·망·팩을 고를 수 없다", () => {
    expect(unitsFor("STANDARD")).not.toContain("pack");
    expect(unitsFor("FRESH")).toContain("pack");
  });
});

describe("바코드 입력", () => {
  it("공백·하이픈을 빼고 읽는다", () => {
    expect(cleanBarcode(" 880-1234 567893\u3000")).toBe("8801234567893");
    expect(validateBarcode("880-1234-567893")).toEqual({ ok: true, value: { code: "8801234567893" } });
  });

  it("8·12·13·14자리 ASCII 숫자만", () => {
    expect(validateBarcode("96385074").ok).toBe(true);
    expect(validateBarcode("036000291452").ok).toBe(true);
    expect(validateBarcode("10012345678902").ok).toBe(true);
    for (const bad of ["1234567", "123456789", "880123456789312", "880123456789３", "", "abc"]) {
      expect(validateBarcode(bad)).toEqual({ ok: false, fieldErrors: { code: BARCODE_MESSAGES.format } });
    }
  });

  it("체크 숫자(GTIN-14 왼쪽 0 채움 기준)", () => {
    expect(gtinCheckDigitValid("08801234567893")).toBe(true);
    expect(validateBarcode("8801234567894")).toEqual({ ok: false, fieldErrors: { code: BARCODE_MESSAGES.checkDigit } });
  });

  it("매장 내 범위는 웹이 미리 거르지 않는다(API 판정, 422 restricted_barcode 문구로)", () => {
    expect(validateBarcode("2001234567893").ok).toBe(true);
  });
});

describe("상품 등록 검증", () => {
  const base = { group_id: G, product_type: "STANDARD", name: " 신라면 ", quantity: "120", quantity_unit: "g", pack_count: "5" };

  it("정리한 본문: 선택 필드는 null, 속성은 빈 객체", () => {
    expect(validateProductCreate(base)).toEqual({
      ok: true,
      value: {
        group_id: G,
        product_type: "STANDARD",
        name: "신라면",
        brand: null,
        manufacturer: null,
        origin: null,
        quantity: "120",
        quantity_unit: "g",
        pack_count: 5,
        base_quantity: null,
        base_unit: null,
        attributes: {},
      },
    });
  });

  it("입수 비우면 1, 범위·형식 밖이면 오류", () => {
    expect(validateProductCreate({ ...base, pack_count: "" }).ok && (validateProductCreate({ ...base, pack_count: "" }) as { value: { pack_count: number } }).value.pack_count).toBe(1);
    for (const bad of ["0", "1000", "1.5", "-1"]) {
      expect(validateProductCreate({ ...base, pack_count: bad })).toMatchObject({ ok: false, fieldErrors: { pack_count: PRODUCT_MESSAGES.packFormat } });
    }
  });

  it("개(ea)는 입수 1만", () => {
    expect(validateProductCreate({ ...base, quantity: "30", quantity_unit: "ea", pack_count: "30" })).toMatchObject({
      ok: false,
      fieldErrors: { pack_count: PRODUCT_MESSAGES.packEa },
    });
    expect(validateProductCreate({ ...base, quantity: "30", quantity_unit: "ea", pack_count: "1" }).ok).toBe(true);
  });

  it("규격 상품은 용량 필수, 단·망·팩 불가", () => {
    expect(validateProductCreate({ ...base, quantity: "", quantity_unit: "" })).toMatchObject({ ok: false, fieldErrors: { quantity: PRODUCT_MESSAGES.quantityRequired } });
    expect(validateProductCreate({ ...base, quantity_unit: "pack" })).toMatchObject({ ok: false, fieldErrors: { quantity_unit: PRODUCT_MESSAGES.unitNotAllowed } });
  });

  it("신선 상품은 용량 생략 가능, 단위만 있으면 오류, 단·망·팩 허용", () => {
    const fresh = { ...base, product_type: "FRESH", quantity: "", quantity_unit: "", pack_count: "" };
    expect(validateProductCreate(fresh)).toMatchObject({ ok: true, value: { quantity: null, quantity_unit: null, pack_count: 1 } });
    expect(validateProductCreate({ ...fresh, quantity_unit: "g" })).toMatchObject({ ok: false, fieldErrors: { quantity: PRODUCT_MESSAGES.quantityMissing } });
    expect(validateProductCreate({ ...fresh, quantity: "1", quantity_unit: "bunch" }).ok).toBe(true);
  });

  it("용량만 있고 단위가 없으면 오류, 용량 형식(0·소수 4자리) 오류", () => {
    expect(validateProductCreate({ ...base, quantity_unit: "" })).toMatchObject({ ok: false, fieldErrors: { quantity_unit: PRODUCT_MESSAGES.unitRequired } });
    expect(validateProductCreate({ ...base, quantity: "0" })).toMatchObject({ ok: false, fieldErrors: { quantity: PRODUCT_MESSAGES.quantityFormat } });
    expect(validateProductCreate({ ...base, quantity: "1.2345" })).toMatchObject({ ok: false, fieldErrors: { quantity: PRODUCT_MESSAGES.quantityFormat } });
  });

  it("기준 재정의는 짝으로만", () => {
    expect(validateProductCreate({ ...base, base_quantity: "100" })).toMatchObject({ ok: false, fieldErrors: { base_unit: PRODUCT_MESSAGES.basePair } });
    expect(validateProductCreate({ ...base, base_unit: "g" })).toMatchObject({ ok: false, fieldErrors: { base_unit: PRODUCT_MESSAGES.basePair } });
    expect(validateProductCreate({ ...base, base_quantity: "100", base_unit: "g" })).toMatchObject({ ok: true, value: { base_quantity: "100", base_unit: "g" } });
    expect(validateProductCreate({ ...base, base_quantity: "100", base_unit: "kg" })).toMatchObject({ ok: false, fieldErrors: { base_unit: PRODUCT_MESSAGES.baseUnitRequired } });
  });

  it("속성: 빈 값은 키 생략, 정리, 길이·보관 방식 검사", () => {
    expect(validateProductCreate({ ...base, grade: "  1+  ", variety: "", storage: "FROZEN" })).toMatchObject({
      ok: true,
      value: { attributes: { grade: "1+", storage: "FROZEN" } },
    });
    expect(validateProductCreate({ ...base, grade: "가".repeat(51) })).toMatchObject({ ok: false, fieldErrors: { grade: PRODUCT_MESSAGES.attributeTooLong } });
    expect(validateProductCreate({ ...base, storage: "HOT" })).toMatchObject({ ok: false, fieldErrors: { storage: PRODUCT_MESSAGES.storageInvalid } });
  });

  it("이름·글 필드: 공백 정리, 길이, 보이지 않는 문자(짝 없는 서로게이트 포함)", () => {
    expect(validateProductCreate({ ...base, brand: " 농심\t\t본사 " })).toMatchObject({ ok: true, value: { brand: "농심 본사" } });
    expect(validateProductCreate({ ...base, name: "가".repeat(201) })).toMatchObject({ ok: false, fieldErrors: { name: PRODUCT_MESSAGES.nameTooLong } });
    expect(validateProductCreate({ ...base, name: "가".repeat(200) }).ok).toBe(true);
    expect(validateProductCreate({ ...base, origin: "국\u200b산" })).toMatchObject({ ok: false, fieldErrors: { origin: PRODUCT_MESSAGES.invisibleChars } });
    expect(validateProductCreate({ ...base, name: "라면\ud800" })).toMatchObject({ ok: false, fieldErrors: { name: PRODUCT_MESSAGES.invisibleChars } });
  });

  it("상품군·유형 필수", () => {
    expect(validateProductCreate({ ...base, group_id: "", product_type: "" })).toMatchObject({
      ok: false,
      fieldErrors: { group_id: PRODUCT_MESSAGES.groupRequired, product_type: PRODUCT_MESSAGES.typeRequired },
    });
  });
});

describe("상품 수정", () => {
  it("바뀐 필드만, 빈 브랜드는 null(지우기)", () => {
    expect(buildProductPatch(product, { name: "신라면", brand: "", manufacturer: " 농심 ", group_id: G2 })).toEqual({
      ok: true,
      value: { brand: null, manufacturer: "농심", group_id: G2 },
    });
    expect(buildProductPatch(product, { name: " 신라면 ", brand: "농심", manufacturer: "", group_id: G })).toEqual({ ok: true, value: {} });
  });

  it("서버 액션 재검증: 바꿀 수 없는 필드·형식이 다른 값은 요청 거부", () => {
    expect(validateProductPatch({ quantity: "100" })).toEqual({ ok: false, fieldErrors: { _form: PRODUCT_MESSAGES.patchInvalid } });
    expect(validateProductPatch({ origin: "국산" }).ok).toBe(false);
    expect(validateProductPatch({ group_id: "x" }).ok).toBe(false);
    expect(validateProductPatch({ active: "true" }).ok).toBe(false);
    expect(validateProductPatch({})).toEqual({ ok: false, fieldErrors: { _form: PRODUCT_MESSAGES.noChanges } });
    expect(validateProductPatch({ name: " 새 이름 ", brand: null, active: false })).toEqual({ ok: true, value: { name: "새 이름", brand: null, active: false } });
  });
});

describe("별칭·마트별 상품·검색어", () => {
  it("별칭: 정리·필수·길이만 검사, 상품 이름과 같은지는 API가 판정(codex 재리뷰 1 S2-R1)", () => {
    expect(validateAlias(" 辛라면 ")).toEqual({ ok: true, value: { alias: "辛라면" } });
    expect(validateAlias("  ")).toMatchObject({ ok: false, fieldErrors: { alias: PRODUCT_MESSAGES.aliasRequired } });
    // 상품 이름 'ΟΣ'에 'ο ς': JS와 PostgreSQL의 소문자 변환이 달라 웹이 미리 거부하면 API(201)와 어긋난다 → 웹은 요청을 보낸다
    expect(validateAlias("ο ς")).toEqual({ ok: true, value: { alias: "ο ς" } });
    // 이름과 같은 키면 API 422 same_as_name → 별칭 칸 옆 문구
    const same = mapAliasFailure(failed(422, [{ loc: ["body", "alias"], type: "same_as_name", message: "" }]));
    expect(same).toMatchObject({ kind: "validation", fieldErrors: { alias: PRODUCT_MESSAGES.aliasSameAsName } });
    expect(mapAliasFailure(failed(422, [{ loc: ["body", "alias"], type: "string_too_long", message: "" }])).fieldErrors.alias).toContain("1~");
  });

  it("마트별 상품 생성: 표기명 선택(빈 값 null)", () => {
    expect(validateStoreProductCreate({ store_id: S, product_id: P, store_label: "  " })).toEqual({
      ok: true,
      value: { store_id: S, product_id: P, store_label: null },
    });
    expect(validateStoreProductCreate({ store_id: "", product_id: P })).toMatchObject({ ok: false, fieldErrors: { store_id: PRODUCT_MESSAGES.storeRequired } });
  });

  it("마트별 상품 수정: store_label(문자열·null)·active만", () => {
    expect(validateStoreProductPatch({ store_label: "  " })).toEqual({ ok: true, value: { store_label: null } });
    expect(validateStoreProductPatch({ store_label: null, active: false })).toEqual({ ok: true, value: { store_label: null, active: false } });
    expect(validateStoreProductPatch({ store_id: S }).ok).toBe(false);
    expect(validateStoreProductPatch({ store_label: "가".repeat(201) })).toMatchObject({ ok: false, fieldErrors: { store_label: PRODUCT_MESSAGES.labelTooLong } });
  });

  it("검색어: 정리, 100자 이하, 보이지 않는 문자면 무시", () => {
    expect(parseQuery("  신  라면 ")).toBe("신 라면");
    expect(parseQuery("가".repeat(101))).toBeUndefined();
    expect(parseQuery("a\u0000")).toBeUndefined();
    expect(parseQuery(["x"])).toBeUndefined();
  });
});

describe("API 오류 → 화면", () => {
  it("상품 409: 중복 문구, 422: 단위 호환·상품군 이동", () => {
    expect(mapProductFailure(failed(409, [{ loc: ["body", "name"], type: "duplicate", message: "" }])).fieldErrors.name).toContain("모두 같은 상품");
    expect(mapProductFailure(failed(422, [{ loc: ["body", "quantity_unit"], type: "x", message: "" }])).fieldErrors.quantity_unit).toContain("기준 단위");
    expect(mapProductFailure(failed(422, [{ loc: ["body", "group_id"], type: "x", message: "" }])).fieldErrors.group_id).toContain("같은 카테고리");
    expect(mapProductFailure(failed(422, [{ loc: ["body", "attributes", "grade"], type: "x", message: "" }])).fieldErrors.attributes).toBeDefined();
    expect(mapProductFailure(failed(404)).kind).toBe("not_found");
    expect(mapProductFailure(failed(401)).kind).toBe("unauthenticated");
  });

  it("바코드 422: type으로 매장 내·체크 숫자·형식을 나눈다", () => {
    const restricted = mapBarcodeFailure(failed(422, [{ loc: ["body", "code"], type: "restricted_barcode", message: "" }]), P);
    expect(restricted.fieldErrors.code).toBe(BARCODE_MESSAGES.restricted);
    expect(mapBarcodeFailure(failed(422, [{ loc: ["body", "code"], type: "invalid_check_digit", message: "" }]), P).fieldErrors.code).toBe(BARCODE_MESSAGES.checkDigit);
    expect(mapBarcodeFailure(failed(422, [{ loc: ["body", "code"], type: "string_pattern_mismatch", message: "" }]), P).fieldErrors.code).toBe(BARCODE_MESSAGES.format);
  });

  it("바코드 409: details product_id로 다른 상품 링크, 같은 상품이면 링크 없이", () => {
    const other = mapBarcodeFailure(failed(409, [{ loc: ["body", "code"], type: "duplicate", message: "", product_id: OTHER }]), P);
    expect(other).toMatchObject({ kind: "conflict", conflictProductId: OTHER, fieldErrors: { code: BARCODE_MESSAGES.conflict } });
    const self = mapBarcodeFailure(failed(409, [{ loc: ["body", "code"], type: "duplicate", message: "", product_id: P }]), P);
    expect(self.conflictProductId).toBeUndefined();
    expect(self.fieldErrors.code).toBe(BARCODE_MESSAGES.conflictSelf);
    // product_id가 UUID가 아니면 버린다(링크 없이 문구만)
    const bad = mapBarcodeFailure(failed(409, [{ loc: ["body", "code"], type: "duplicate", message: "", product_id: "../x" }]), P);
    expect(bad.conflictProductId).toBeUndefined();
    expect(bad.fieldErrors.code).toBe(BARCODE_MESSAGES.conflict);
  });

  it("바코드 409 conflict_retry: 다시 시도 안내, 링크 없음", () => {
    const retry = mapBarcodeFailure(failed(409, [{ loc: ["body", "code"], type: "conflict_retry", message: "" }]), P);
    expect(retry.conflictProductId).toBeUndefined();
    expect(retry.fieldErrors.code).toBe(BARCODE_MESSAGES.conflictRetry);
    // product_id가 함께 와도 retry면 링크를 만들지 않는다
    const withId = mapBarcodeFailure(failed(409, [{ loc: ["body", "code"], type: "conflict_retry", message: "", product_id: OTHER }]), P);
    expect(withId.conflictProductId).toBeUndefined();
  });

  it("별칭 409·422, 마트별 상품 409·422", () => {
    expect(mapAliasFailure(failed(409, [{ loc: ["body", "alias"], type: "d", message: "" }])).fieldErrors.alias).toContain("이미 등록된 별칭");
    expect(mapStoreProductFailure(failed(409, [{ loc: ["body", "product_id"], type: "d", message: "" }])).fieldErrors.product_id).toContain("이미 이 상품");
    expect(mapStoreProductFailure(failed(422, [{ loc: ["body", "store_id"], type: "d", message: "" }])).fieldErrors.store_id).toContain("활성 마트");
  });
});

describe("카테고리 구분 표시(codex S2-1·재리뷰 1)", () => {
  const C2 = "33333333-3333-4333-8333-444444444444";
  const C3 = "33333333-3333-4333-8333-555555555555";
  const category = (id: string, code: string, name: string): Category => ({
    id,
    code,
    name,
    baseQuantity: "1",
    baseUnit: "ea",
    sortOrder: 0,
    active: true,
  });
  const group = (id: string, cat: Category, name: string): ProductGroup => ({
    id,
    categoryId: cat.id,
    categoryCode: cat.code,
    categoryName: cat.name,
    name,
    active: true,
  });

  it("항상 이름 (code)", () => {
    const labels = categoryLabels([category(C, "ramen", "라면"), category(G, "milk", "우유")]);
    expect(labels.get(C)).toBe("라면 (ramen)");
    expect(labels.get(G)).toBe("우유 (milk)");
  });

  it("'라면'(ramen)·'라면'(qa-ramen)·'라면 (ramen)'(x-ramen) 세 카테고리의 같은 이름 상품군 → 선택지·optgroup·확인 글자 모두 다르다", () => {
    const ramen = category(C, "ramen", "라면");
    const qa = category(C2, "qa-ramen", "라면");
    const fake = category(C3, "x-ramen", "라면 (ramen)");
    const { categories, groups } = withCategoryLabels(
      [ramen, qa, fake],
      [group(G, ramen, "봉지라면"), group(G2, qa, "봉지라면"), group(OTHER, fake, "봉지라면")],
    );
    const optgroups = categories.map((entry) => entry.name);
    expect(optgroups).toEqual(["라면 (ramen)", "라면 (qa-ramen)", "라면 (ramen) (x-ramen)"]);
    const options = groups.map((entry) => groupOptionLabel(entry));
    expect(options).toEqual(["봉지라면 · 라면 (ramen)", "봉지라면 · 라면 (qa-ramen)", "봉지라면 · 라면 (ramen) (x-ramen)"]);
    // 확인 화면 "카테고리 · 상품군"
    const confirm = groups.map((entry) => `${entry.categoryName} · ${entry.name}`);
    for (const texts of [optgroups, options, confirm]) expect(new Set(texts).size).toBe(3);
  });

  it("목록에 없는 카테고리도 상품군 정보로 표시명", () => {
    const { groups } = withCategoryLabels([], [group(G, category(C, "ramen", "라면"), "a")]);
    expect(groups[0]?.categoryName).toBe("라면 (ramen)");
  });
});

describe("상품 비활성화 안내(claude S3-2)", () => {
  it("바코드가 있으면 개수와 떼어 내기 안내", () => {
    expect(deactivateBarcodeNote(0)).toBeUndefined();
    expect(deactivateBarcodeNote(2)).toBe("바코드 2개는 그대로 남아요. 새 상품으로 옮기려면 먼저 떼어 내세요.");
  });
});
