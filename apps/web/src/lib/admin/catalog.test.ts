import { describe, expect, it } from "vitest";

import {
  CURSOR_MAX,
  MESSAGES,
  activeQuery,
  formatBaseQuantity,
  isValidCursor,
  isValidQuantity,
  mapApiFailure,
  normalizeText,
  parseActiveFilter,
  parseCategory,
  parsePage,
  parseProductGroup,
  parseStore,
  validateCategoryCreate,
  validatePatch,
  validateProductGroupCreate,
  validateRegionCreate,
  validateStoreCreate,
  validateUpdate,
  type Category,
  type Store,
} from "@/lib/admin/catalog";

const REGION_ID = "4f1c2b8a-0d3e-4c5f-9a6b-7c8d9e0f1a2b";
const STORE_ID = "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d";

const store: Store = { id: STORE_ID, regionId: REGION_ID, regionCode: "mapo", name: "행복마트 망원점", address: "서울 마포구", active: true };
const category: Category = { id: STORE_ID, code: "meat", name: "정육", baseQuantity: "100", baseUnit: "g", sortOrder: 10, active: true };

const failure = (status: number | null, details: { loc: (string | number)[] }[] = [], code = "X") => ({
  ok: false as const,
  status,
  error: status === null ? null : { code, details: details.map((d) => ({ ...d, message: "msg", type: "t" })) },
});

describe("필터·커서", () => {
  it("active 쿼리는 true/false만 인식하고 나머지는 전체", () => {
    expect(parseActiveFilter("true")).toBe("active");
    expect(parseActiveFilter("false")).toBe("inactive");
    expect(parseActiveFilter("TRUE")).toBe("all");
    expect(parseActiveFilter(undefined)).toBe("all");
    expect(activeQuery("active")).toBe("true");
    expect(activeQuery("inactive")).toBe("false");
    expect(activeQuery("all")).toBeUndefined();
  });

  it("커서는 불투명 값: 계약 상한(1~2048자)만 보고 내용·형식은 보지 않는다", () => {
    expect(CURSOR_MAX).toBe(2048);
    expect(isValidCursor("eyJpZCI6MX0")).toBe(true);
    expect(isValidCursor("a".repeat(2048))).toBe(true);
    expect(isValidCursor("v2.0a1b2c3d-~_=+/")).toBe(true);
    expect(isValidCursor("")).toBe(false);
    expect(isValidCursor("a".repeat(2049))).toBe(false);
    expect(isValidCursor(123)).toBe(false);
  });
});

describe("응답 파싱", () => {
  it("마트 항목: 주소 null 허용, region 필드 필수", () => {
    const raw = { id: STORE_ID, region_id: REGION_ID, region_code: "mapo", name: "a", address: null, active: false, created_at: "x" };
    expect(parseStore(raw)).toEqual({ id: STORE_ID, regionId: REGION_ID, regionCode: "mapo", name: "a", address: null, active: false });
    expect(parseStore({ ...raw, region_id: undefined })).toBeNull();
    expect(parseStore({ ...raw, address: 3 })).toBeNull();
  });

  it("카테고리: 기준량은 문자열, 단위는 g/mL/ea, sort_order는 정수", () => {
    const raw = { id: "c", code: "rice", name: "쌀", base_quantity: "1000", base_unit: "g", sort_order: 0, active: true };
    expect(parseCategory(raw)?.baseQuantity).toBe("1000");
    expect(parseCategory({ ...raw, base_quantity: 1000 })).toBeNull();
    expect(parseCategory({ ...raw, base_unit: "kg" })).toBeNull();
    expect(parseCategory({ ...raw, sort_order: 1.5 })).toBeNull();
  });

  it("목록: 항목 하나라도 깨지면 전체 null, next_cursor는 null 또는 문자열", () => {
    const item = { id: "r", code: "mapo", name: "마포", active: true };
    expect(parsePage("regions", { items: [item], next_cursor: null })).toEqual({ items: [item], nextCursor: null });
    expect(parsePage("regions", { items: [item], next_cursor: "abc" })?.nextCursor).toBe("abc");
    expect(parsePage("regions", { items: [item, { id: "x" }], next_cursor: null })).toBeNull();
    expect(parsePage("regions", { items: [], next_cursor: "" })).toBeNull();
    expect(parsePage("regions", { items: [item], next_cursor: "c".repeat(2048) })?.nextCursor).toHaveLength(2048);
    expect(parsePage("regions", { items: [item], next_cursor: "c".repeat(2049) })).toBeNull();
    expect(parsePage("regions", { items: "no" })).toBeNull();
  });
});

describe("등록 검증", () => {
  it("지역: 코드 형식(T04 CHECK)과 이름 1~100자", () => {
    expect(validateRegionCreate({ code: "seoul-mapo", name: "  마포구   망원동 " })).toEqual({
      ok: true,
      value: { code: "seoul-mapo", name: "마포구 망원동" },
    });
    for (const code of ["Seoul", "-mapo", "", "a".repeat(65), "마포", "a_b"]) {
      const result = validateRegionCreate({ code, name: "x" });
      expect(result.ok, code).toBe(false);
      if (!result.ok) expect(result.fieldErrors.code).toBe(MESSAGES.codeFormat);
    }
    expect(validateRegionCreate({ code: "a".repeat(64), name: "x" }).ok).toBe(true);
    const blank = validateRegionCreate({ code: "ok", name: "   " });
    expect(!blank.ok && blank.fieldErrors.name).toBe(MESSAGES.nameRequired);
    const long = validateRegionCreate({ code: "ok", name: "가".repeat(101) });
    expect(!long.ok && long.fieldErrors.name).toBe(MESSAGES.nameTooLong);
  });

  it("제어 문자(Cc)·서식 문자(Cf)는 이름·주소에서 거부(공백 정리 뒤 남은 것)", () => {
    for (const bad of ["a\u0000b", "a\u200bb", "a\ufeffb", "\u202e마트", "a\u0007", "a\u00adb", "a\u2060b"]) {
      const region = validateRegionCreate({ code: "ok", name: bad });
      expect(!region.ok && region.fieldErrors.name, JSON.stringify(bad)).toBe(MESSAGES.invisibleChars);
      const storeResult = validateStoreCreate({ region_id: REGION_ID, name: "x", address: `서울 ${bad}` });
      expect(!storeResult.ok && storeResult.fieldErrors.address, JSON.stringify(bad)).toBe(MESSAGES.invisibleChars);
    }
    // 이름의 탭·개행은 공백으로 접힌다(API와 같음). 주소 안쪽 탭·개행은 남으므로 제어 문자로 거부
    expect(validateRegionCreate({ code: "ok", name: "a\t\nb" })).toEqual({ ok: true, value: { code: "ok", name: "a b" } });
    const tabAddress = validateStoreCreate({ region_id: REGION_ID, name: "x", address: "서울\t마포" });
    expect(!tabAddress.ok && tabAddress.fieldErrors.address).toBe(MESSAGES.invisibleChars);
    expect(validatePatch("regions", { name: "a\u200bb" }).ok).toBe(false);
  });

  it("짝 없는 서로게이트(Cs)도 거부, 짝 맞은 4바이트 문자는 허용", () => {
    for (const bad of ["a\ud800", "\udc00b", "a\udfffb\ud83d"]) {
      const region = validateRegionCreate({ code: "ok", name: bad });
      expect(!region.ok && region.fieldErrors.name, JSON.stringify(bad)).toBe(MESSAGES.invisibleChars);
      const storeResult = validateStoreCreate({ region_id: REGION_ID, name: "x", address: bad });
      expect(!storeResult.ok && storeResult.fieldErrors.address, JSON.stringify(bad)).toBe(MESSAGES.invisibleChars);
      expect(validatePatch("stores", { address: bad }).ok).toBe(false);
    }
    expect(validateRegionCreate({ code: "ok", name: "𝔸".repeat(100) }).ok).toBe(true);
    expect(validateRegionCreate({ code: "ok", name: "😀마트" }).ok).toBe(true);
  });

  it("공백 집합은 API(Python \\s)와 같다: U+3000·NBSP는 공백, U+FEFF는 공백이 아님(서식 문자로 거부)", () => {
    expect(normalizeText("\u3000a\u00a0\u00a0b\u2003")).toBe("a b");
    expect(normalizeText("a\u001c\u0085b")).toBe("a b");
    expect(normalizeText("\ufeffa")).toBe("\ufeffa");
  });

  it("이름 길이는 코드 포인트로 센다(이모지 100개 허용)", () => {
    expect(validateRegionCreate({ code: "ok", name: "😀".repeat(100) }).ok).toBe(true);
  });

  it("마트: 지역은 uuid, 주소가 공백뿐이면 본문에서 뺀다(생략 = null)", () => {
    expect(validateStoreCreate({ region_id: REGION_ID, name: "행복마트", address: "   " })).toEqual({
      ok: true,
      value: { region_id: REGION_ID, name: "행복마트" },
    });
    expect(validateStoreCreate({ region_id: REGION_ID, name: "행복마트", address: " 서울 마포구 " })).toEqual({
      ok: true,
      value: { region_id: REGION_ID, name: "행복마트", address: "서울 마포구" },
    });
    const noRegion = validateStoreCreate({ region_id: "", name: "x" });
    expect(!noRegion.ok && noRegion.fieldErrors.region_id).toBe(MESSAGES.regionRequired);
    const longAddress = validateStoreCreate({ region_id: REGION_ID, name: "x", address: "가".repeat(301) });
    expect(!longAddress.ok && longAddress.fieldErrors.address).toBe(MESSAGES.addressTooLong);
  });

  it("카테고리: 기준량 문자열 그대로, 단위 g/mL/ea, 정렬 0~9999(빈 값은 0)", () => {
    expect(validateCategoryCreate({ code: "rice", name: "쌀", base_quantity: "1000", base_unit: "g", sort_order: "" })).toEqual({
      ok: true,
      value: { code: "rice", name: "쌀", base_quantity: "1000", base_unit: "g", sort_order: 0 },
    });
    const bad = validateCategoryCreate({ code: "x", name: "x", base_quantity: "0", base_unit: "kg", sort_order: "10000" });
    expect(bad.ok).toBe(false);
    if (!bad.ok) {
      expect(bad.fieldErrors.base_quantity).toBe(MESSAGES.quantityFormat);
      expect(bad.fieldErrors.base_unit).toBe(MESSAGES.unitRequired);
      expect(bad.fieldErrors.sort_order).toBe(MESSAGES.sortOrderFormat);
    }
    const negative = validateCategoryCreate({ code: "x", name: "x", base_quantity: "1", base_unit: "ea", sort_order: "-1" });
    expect(!negative.ok && negative.fieldErrors.sort_order).toBe(MESSAGES.sortOrderFormat);
  });

  it("기준량 형식: 양수, 정수 9자리·소수 3자리 이하, 지수·쉼표·부호 금지", () => {
    for (const ok of ["1", "0.5", "100", "123456789.123", "0.001", "007"]) expect(isValidQuantity(ok), ok).toBe(true);
    for (const bad of ["0", "0.000", "1234567890", "1.2345", "-1", "+1", "1e3", "1,000", ".5", "5.", "", " 1", "１"]) {
      expect(isValidQuantity(bad), bad).toBe(false);
    }
  });
});

describe("수정 본문(바뀐 필드만)", () => {
  it("바뀐 것이 없으면 빈 본문", () => {
    expect(validateUpdate("stores", store, { name: "행복마트 망원점", address: "서울 마포구" })).toEqual({ ok: true, value: {} });
  });

  it("주소는 앞뒤 공백만 정리(API와 같음): 이름만 고치면 안쪽 연속 공백이 든 주소를 보내지 않는다", () => {
    const spaced: Store = { ...store, address: "서울  마포구   망원로 1" };
    expect(validateUpdate("stores", spaced, { name: "새 이름", address: "서울  마포구   망원로 1" })).toEqual({
      ok: true,
      value: { name: "새 이름" },
    });
    expect(validateUpdate("stores", spaced, { name: store.name, address: "  서울  마포구   망원로 1 \t" })).toEqual({ ok: true, value: {} });
    expect(validateStoreCreate({ region_id: REGION_ID, name: "x", address: " A  B " })).toEqual({
      ok: true,
      value: { region_id: REGION_ID, name: "x", address: "A  B" },
    });
  });

  it("주소를 비우면 address: null로 지운다", () => {
    expect(validateUpdate("stores", store, { name: "행복마트 망원점", address: "  " })).toEqual({ ok: true, value: { address: null } });
  });

  it("카테고리: 기준량·정렬만 바뀌면 그 둘만, 단위·코드는 보내지 않는다", () => {
    const result = validateUpdate("categories", category, {
      name: "정육",
      base_quantity: "1000",
      sort_order: "5",
      base_unit: "mL",
      code: "other",
    });
    expect(result).toEqual({ ok: true, value: { base_quantity: "1000", sort_order: 5 } });
  });
});

describe("서버 액션 PATCH 재검증", () => {
  it("허용 필드만, 값 정규화", () => {
    expect(validatePatch("regions", { name: " 마포  구 " })).toEqual({ ok: true, value: { name: "마포 구" } });
    expect(validatePatch("stores", { address: null, active: false })).toEqual({ ok: true, value: { address: null, active: false } });
    expect(validatePatch("categories", { base_quantity: "0.5", sort_order: 3 })).toEqual({
      ok: true,
      value: { base_quantity: "0.5", sort_order: 3 },
    });
  });

  it("변경 불가 필드(code·region_id·base_unit)나 모르는 필드는 거부", () => {
    for (const patch of [{ code: "x" }, { region_id: REGION_ID }, { base_unit: "g" }, { foo: 1 }]) {
      const resource = "code" in patch ? "regions" : "region_id" in patch ? "stores" : "categories";
      const result = validatePatch(resource, patch);
      expect(result.ok, JSON.stringify(patch)).toBe(false);
      if (!result.ok) expect(result.fieldErrors._form).toBe(MESSAGES.patchInvalid);
    }
  });

  it("타입이 틀린 값·빈 본문·객체 아님은 거부", () => {
    expect(validatePatch("categories", { sort_order: "3" }).ok).toBe(false);
    expect(validatePatch("categories", { sort_order: 10000 }).ok).toBe(false);
    expect(validatePatch("categories", { base_quantity: 1 }).ok).toBe(false);
    expect(validatePatch("regions", { active: "false" }).ok).toBe(false);
    expect(validatePatch("regions", {})).toEqual({ ok: false, fieldErrors: { _form: MESSAGES.noChanges } });
    expect(validatePatch("regions", null).ok).toBe(false);
    expect(validatePatch("regions", ["name"]).ok).toBe(false);
  });
});

describe("API 오류 → 화면 오류", () => {
  it("401은 로그인으로, 403은 권한 문구", () => {
    expect(mapApiFailure("regions", failure(401)).kind).toBe("unauthenticated");
    const forbidden = mapApiFailure("regions", failure(403));
    expect(forbidden.kind).toBe("forbidden");
    expect(forbidden.formError).toContain("권한");
  });

  it("409 중복: details loc ['body', 필드] → 필드 옆 문구(마트 이름은 지역 안 중복 안내)", () => {
    const store409 = mapApiFailure("stores", failure(409, [{ loc: ["body", "name"] }], "CONFLICT"));
    expect(store409).toEqual({
      kind: "conflict",
      formError: null,
      fieldErrors: { name: "이 지역에 같은 이름의 마트가 있어요(비활성 포함). 지점명으로 구분해 주세요." },
    });
    expect(mapApiFailure("regions", failure(409, [{ loc: ["body", "code"] }])).fieldErrors.code).toBe("이미 쓰고 있는 지역 코드예요.");
  });

  it("409에 필드가 없으면 폼 위 공통 문구", () => {
    const result = mapApiFailure("categories", failure(409));
    expect(result.fieldErrors).toEqual({});
    expect(result.formError).toBeTruthy();
  });

  it("422: 본문 필드만 필드 옆으로(API 영어 message는 쓰지 않음), 쿼리 오류는 공통 문구", () => {
    const regionGone = mapApiFailure("stores", failure(422, [{ loc: ["body", "region_id"] }], "VALIDATION_ERROR"));
    expect(regionGone.kind).toBe("validation");
    expect(regionGone.fieldErrors.region_id).toContain("활성 지역");
    expect(Object.values(regionGone.fieldErrors).join()).not.toContain("msg");

    const queryOnly = mapApiFailure("stores", failure(422, [{ loc: ["query", "limit"] }]));
    expect(queryOnly.fieldErrors).toEqual({});
    expect(queryOnly.formError).toBe("입력값을 확인해 주세요.");

    const unit = mapApiFailure("categories", failure(422, [{ loc: ["body", "base_unit"] }]));
    expect(unit.fieldErrors.base_unit).toContain("바꿀 수 없어요");
  });

  it("404·5xx·네트워크 오류", () => {
    expect(mapApiFailure("stores", failure(404)).kind).toBe("not_found");
    expect(mapApiFailure("stores", failure(503)).kind).toBe("unavailable");
    expect(mapApiFailure("stores", failure(null)).kind).toBe("unavailable");
    expect(mapApiFailure("stores", failure(400)).kind).toBe("unavailable");
  });
});

describe("표시", () => {
  it("기준량은 문자열 그대로 천 단위 구분만, 단위 표기", () => {
    expect(formatBaseQuantity("1000", "g")).toBe("1,000g");
    expect(formatBaseQuantity("0.5", "mL")).toBe("0.5mL");
    expect(formatBaseQuantity("1", "ea")).toBe("1개");
    expect(formatBaseQuantity("1e3", "g")).toBeNull();
  });

  it("공백 정규화", () => {
    expect(normalizeText("  a \t  b\n ")).toBe("a b");
  });
});

describe("상품군(T07 계약 B·보완 1)", () => {
  const raw = {
    id: STORE_ID,
    category_id: REGION_ID,
    category_code: "noodle",
    category_name: "면류",
    name: "라면",
    active: true,
    created_at: "t",
    updated_at: "t",
  };

  it("응답 항목 파싱: category_name 포함, 빠지면 거부", () => {
    expect(parseProductGroup(raw)).toEqual({ id: STORE_ID, categoryId: REGION_ID, categoryCode: "noodle", categoryName: "면류", name: "라면", active: true });
    expect(parseProductGroup({ ...raw, category_name: undefined })).toBeNull();
    expect(parsePage("product-groups", { items: [raw], next_cursor: null })?.items).toHaveLength(1);
  });

  it("등록: 카테고리 필수, 이름 정리·100자", () => {
    expect(validateProductGroupCreate({ category_id: REGION_ID, name: "  국산  돼지고기 " })).toEqual({
      ok: true,
      value: { category_id: REGION_ID, name: "국산 돼지고기" },
    });
    expect(validateProductGroupCreate({ category_id: "", name: "가".repeat(101) })).toEqual({
      ok: false,
      fieldErrors: { category_id: MESSAGES.categoryRequired, name: MESSAGES.nameTooLong },
    });
  });

  it("수정: 이름·활성만(카테고리 불변)", () => {
    expect(validatePatch("product-groups", { name: "봉지라면" })).toEqual({ ok: true, value: { name: "봉지라면" } });
    expect(validatePatch("product-groups", { category_id: REGION_ID }).ok).toBe(false);
  });

  it("409 이름 중복·422 비활성 카테고리 문구", () => {
    const conflict = mapApiFailure("product-groups", { ok: false, status: 409, error: { code: "CONFLICT", details: [{ loc: ["body", "name"], message: "", type: "" }] } });
    expect(conflict.fieldErrors.name).toContain("같은 이름의 상품군");
    const invalid = mapApiFailure("product-groups", { ok: false, status: 422, error: { code: "VALIDATION_ERROR", details: [{ loc: ["body", "category_id"], message: "", type: "" }] } });
    expect(invalid.fieldErrors.category_id).toContain("활성 카테고리");
  });
});
