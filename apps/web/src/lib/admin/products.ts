/**
 * 관리자 상품·바코드·별칭·마트별 상품(T07) 순수 함수: 응답 파싱, 입력 검증, 요청 본문, 오류 매핑, 규격 표시.
 * 계약: claude-main T07 공통 계약(2026-12-12) + 보완 1·2. 형식 규칙은 T04 DB CHECK와 같다.
 * 수량·기준량은 DecimalStr 문자열 그대로 주고받고 새 산술을 하지 않는다(SPEC 6절).
 */
import type { AdminApiResult } from "@/lib/admin/api";
import {
  BASE_UNITS,
  WS,
  MESSAGES,
  charLength,
  formatBaseQuantity,
  hasInvisibleChars,
  isUuid,
  isValidCursor,
  isValidQuantity,
  mapFailure,
  compactKey,
  normalizeText,
  type BaseUnit,
  type FieldErrors,
  type FormFailure,
  type Page,
  type ProductGroup,
  type Validated,
} from "@/lib/admin/catalog";
import { formatDecimal } from "@/lib/money";

// ───────────────────────────── 값 목록 ─────────────────────────────

export const PRODUCT_TYPES = ["STANDARD", "FRESH"] as const;
export type ProductType = (typeof PRODUCT_TYPES)[number];

export const QUANTITY_UNITS = ["g", "kg", "mL", "L", "ea", "bunch", "net", "pack"] as const;
export type QuantityUnit = (typeof QUANTITY_UNITS)[number];
/** 규격 상품은 환산 가능한 단위만(계약 C). 단·망·팩은 신선 상품만. */
export const STANDARD_UNITS: readonly QuantityUnit[] = ["g", "kg", "mL", "L", "ea"];

export const STORAGE_TYPES = ["REFRIGERATED", "FROZEN", "ROOM_TEMPERATURE"] as const;
export type StorageType = (typeof STORAGE_TYPES)[number];

export const PRODUCT_TYPE_LABELS: Record<ProductType, string> = { STANDARD: "규격 상품", FRESH: "신선 상품" };
export const PRODUCT_TYPE_HINTS: Record<ProductType, string> = {
  STANDARD: "용량이 정해진 공산품(라면, 우유 등). 용량 필수",
  FRESH: "무게·단위로 파는 신선식품(채소, 정육 등). 용량 생략 가능",
};
export const QUANTITY_UNIT_LABELS: Record<QuantityUnit, string> = {
  g: "g",
  kg: "kg",
  mL: "mL",
  L: "L",
  ea: "개",
  bunch: "단",
  net: "망",
  pack: "팩",
};
export const STORAGE_LABELS: Record<StorageType, string> = { REFRIGERATED: "냉장", FROZEN: "냉동", ROOM_TEMPERATURE: "상온" };

export const PRODUCT_NAME_MAX = 200;
export const TEXT_MAX = 100;
export const LABEL_MAX = 200;
export const ATTRIBUTE_MAX = 50;
export const PACK_COUNT_MAX = 999;
export const QUERY_MAX = 100;

// ───────────────────────────── 타입 ─────────────────────────────

export type Attributes = { grade?: string; variety?: string; storage?: StorageType };

export type Product = {
  id: string;
  groupId: string;
  groupName: string;
  categoryId: string;
  categoryCode: string;
  productType: ProductType;
  name: string;
  brand: string | null;
  manufacturer: string | null;
  origin: string | null;
  quantity: string | null;
  quantityUnit: QuantityUnit | null;
  packCount: number;
  baseQuantity: string | null;
  baseUnit: BaseUnit | null;
  effectiveBaseQuantity: string;
  effectiveBaseUnit: BaseUnit;
  attributes: Attributes;
  active: boolean;
};

export type Barcode = { id: string; rawCode: string; gtin: string; createdAt: string };
export type Alias = { id: string; alias: string; createdAt: string };
export type ProductDetail = Product & { barcodes: Barcode[]; aliases: Alias[] };

export type StoreProduct = {
  id: string;
  storeId: string;
  storeName: string;
  regionCode: string;
  storeEffectiveActive: boolean;
  productId: string;
  productName: string;
  storeLabel: string | null;
  active: boolean;
  effectiveActive: boolean;
};

// ───────────────────────────── 응답 파싱 ─────────────────────────────

type Raw = Record<string, unknown>;
const isRaw = (value: unknown): value is Raw => typeof value === "object" && value !== null && !Array.isArray(value);
const optString = (value: unknown): value is string | null | undefined => value === null || value === undefined || typeof value === "string";
const isOneOf = <T extends string>(list: readonly T[], value: unknown): value is T => typeof value === "string" && (list as readonly string[]).includes(value);

function parseAttributes(raw: unknown): Attributes | null {
  if (!isRaw(raw)) return null;
  const out: Attributes = {};
  for (const [key, value] of Object.entries(raw)) {
    if ((key === "grade" || key === "variety") && typeof value === "string") out[key] = value;
    else if (key === "storage" && isOneOf(STORAGE_TYPES, value)) out.storage = value;
    else return null;
  }
  return out;
}

export function parseProduct(raw: unknown): Product | null {
  if (!isRaw(raw)) return null;
  const r = raw;
  if (typeof r.id !== "string" || typeof r.group_id !== "string" || typeof r.group_name !== "string") return null;
  if (typeof r.category_id !== "string" || typeof r.category_code !== "string") return null;
  if (!isOneOf(PRODUCT_TYPES, r.product_type) || typeof r.name !== "string" || typeof r.active !== "boolean") return null;
  if (!optString(r.brand) || !optString(r.manufacturer) || !optString(r.origin)) return null;
  if (!optString(r.quantity) || !(r.quantity_unit === null || r.quantity_unit === undefined || isOneOf(QUANTITY_UNITS, r.quantity_unit))) return null;
  if (typeof r.pack_count !== "number" || !Number.isInteger(r.pack_count)) return null;
  if (!optString(r.base_quantity) || !(r.base_unit === null || r.base_unit === undefined || isOneOf(BASE_UNITS, r.base_unit))) return null;
  if (typeof r.effective_base_quantity !== "string" || !isOneOf(BASE_UNITS, r.effective_base_unit)) return null;
  const attributes = parseAttributes(r.attributes ?? {});
  if (!attributes) return null;
  return {
    id: r.id,
    groupId: r.group_id,
    groupName: r.group_name,
    categoryId: r.category_id,
    categoryCode: r.category_code,
    productType: r.product_type,
    name: r.name,
    brand: r.brand ?? null,
    manufacturer: r.manufacturer ?? null,
    origin: r.origin ?? null,
    quantity: r.quantity ?? null,
    quantityUnit: (r.quantity_unit as QuantityUnit | null | undefined) ?? null,
    packCount: r.pack_count,
    baseQuantity: r.base_quantity ?? null,
    baseUnit: (r.base_unit as BaseUnit | null | undefined) ?? null,
    effectiveBaseQuantity: r.effective_base_quantity,
    effectiveBaseUnit: r.effective_base_unit,
    attributes,
    active: r.active,
  };
}

export function parseBarcode(raw: unknown): Barcode | null {
  if (!isRaw(raw)) return null;
  const { id, raw_code: rawCode, gtin, created_at: createdAt } = raw;
  if (typeof id !== "string" || typeof rawCode !== "string" || typeof gtin !== "string" || typeof createdAt !== "string") return null;
  return { id, rawCode, gtin, createdAt };
}

export function parseAlias(raw: unknown): Alias | null {
  if (!isRaw(raw)) return null;
  const { id, alias, created_at: createdAt } = raw;
  if (typeof id !== "string" || typeof alias !== "string" || typeof createdAt !== "string") return null;
  return { id, alias, createdAt };
}

function parseList<T>(raw: unknown, parse: (entry: unknown) => T | null): T[] | null {
  if (!Array.isArray(raw)) return null;
  const out: T[] = [];
  for (const entry of raw) {
    const item = parse(entry);
    if (!item) return null;
    out.push(item);
  }
  return out;
}

export function parseProductDetail(raw: unknown): ProductDetail | null {
  const product = parseProduct(raw);
  if (!product || !isRaw(raw)) return null;
  const barcodes = parseList(raw.barcodes, parseBarcode);
  const aliases = parseList(raw.aliases, parseAlias);
  if (!barcodes || !aliases) return null;
  return { ...product, barcodes, aliases };
}

export function parseStoreProduct(raw: unknown): StoreProduct | null {
  if (!isRaw(raw)) return null;
  const r = raw;
  if (typeof r.id !== "string" || typeof r.store_id !== "string" || typeof r.store_name !== "string") return null;
  if (typeof r.region_code !== "string" || typeof r.store_effective_active !== "boolean") return null;
  if (typeof r.product_id !== "string" || typeof r.product_name !== "string" || !optString(r.store_label)) return null;
  if (typeof r.active !== "boolean" || typeof r.effective_active !== "boolean") return null;
  return {
    id: r.id,
    storeId: r.store_id,
    storeName: r.store_name,
    regionCode: r.region_code,
    storeEffectiveActive: r.store_effective_active,
    productId: r.product_id,
    productName: r.product_name,
    storeLabel: r.store_label ?? null,
    active: r.active,
    effectiveActive: r.effective_active,
  };
}

/** {"items":[...],"next_cursor"}. 항목 하나라도 계약과 다르면 null. */
export function parseItemsPage<T>(raw: unknown, parse: (entry: unknown) => T | null): Page<T> | null {
  if (!isRaw(raw)) return null;
  const nextCursor = raw.next_cursor;
  if (nextCursor !== null && !isValidCursor(nextCursor)) return null;
  const items = parseList(raw.items, parse);
  return items ? { items, nextCursor: nextCursor ?? null } : null;
}

// ───────────────────────────── 규격 표시 ─────────────────────────────

/**
 * 규격 요약. "120" g ×5 → "120g × 5", "30" ea → "30개", "1.5" kg → "1.5kg". 산술 없음(문자열 자리 구분만).
 * 용량이 없으면(신선 상품) "규격 없음", 입수가 2 이상이면 "× n"을 붙인다. 형식이 틀리면 null(호출 쪽이 "확인 불가").
 */
export function formatSpec(spec: { quantity: string | null; quantityUnit: QuantityUnit | null; packCount: number }): string | null {
  const pack = spec.packCount > 1 ? ` × ${spec.packCount}` : "";
  if (spec.quantity === null || spec.quantityUnit === null) return spec.packCount > 1 ? `규격 없음${pack}` : "규격 없음";
  const formatted = formatDecimal(spec.quantity);
  if (formatted === null) return null;
  return `${formatted}${QUANTITY_UNIT_LABELS[spec.quantityUnit]}${pack}`;
}

/** 실효 기준(상품 재정의 또는 카테고리). "100" g → "100g당". */
export function formatEffectiveBase(product: Pick<Product, "effectiveBaseQuantity" | "effectiveBaseUnit">): string | null {
  const formatted = formatBaseQuantity(product.effectiveBaseQuantity, product.effectiveBaseUnit);
  return formatted === null ? null : `${formatted}당`;
}

export function formatAttributes(attributes: Attributes): string[] {
  const out: string[] = [];
  if (attributes.grade) out.push(`등급 ${attributes.grade}`);
  if (attributes.variety) out.push(`품종 ${attributes.variety}`);
  if (attributes.storage) out.push(STORAGE_LABELS[attributes.storage]);
  return out;
}

/** 용량 단위가 환산되는 기준 단위. 단·망·팩은 환산 불가(null). */
export function unitBase(unit: QuantityUnit): BaseUnit | null {
  if (unit === "g" || unit === "kg") return "g";
  if (unit === "mL" || unit === "L") return "mL";
  if (unit === "ea") return "ea";
  return null;
}

/**
 * 단위 호환(계약 C, SPEC F-08): 용량 단위가 실효 기준 단위와 같은 계열이어야 한다.
 * 단·망·팩·용량 없음은 검사하지 않는다(T09가 처리). 화면 경고용이고 최종 판정은 API 422.
 */
export function unitCompatible(unit: QuantityUnit | null, effectiveBase: BaseUnit | null): boolean {
  if (!unit || !effectiveBase) return true;
  const base = unitBase(unit);
  return base === null || base === effectiveBase;
}

export function unitsFor(type: ProductType | ""): readonly QuantityUnit[] {
  return type === "FRESH" ? QUANTITY_UNITS : STANDARD_UNITS;
}

// ───────────────────────────── 바코드 ─────────────────────────────

/** 공백(API 공백 집합과 같음)·하이픈. 앞뒤 공백 제거 후 안쪽 공백·하이픈 제거(계약 D). */
const BARCODE_STRIP = new RegExp(`[${WS}-]`, "g");

export function cleanBarcode(raw: string): string {
  return raw.replace(BARCODE_STRIP, "");
}

/** GTIN-14(왼쪽 0 채움) 체크 숫자. 왼쪽부터 홀수 자리 ×3, 짝수 자리 ×1(13자리), 14번째가 체크 숫자(T04 DB 함수와 같음). */
export function gtinCheckDigitValid(gtin14: string): boolean {
  if (!/^[0-9]{14}$/.test(gtin14)) return false;
  let sum = 0;
  for (let i = 0; i < 13; i += 1) sum += Number(gtin14[i]) * (i % 2 === 0 ? 3 : 1);
  return (10 - (sum % 10)) % 10 === Number(gtin14[13]);
}

export const BARCODE_MESSAGES = {
  format: "바코드는 숫자 8·12·13·14자리예요. 공백과 하이픈(-)은 빼고 읽어요.",
  checkDigit: "바코드 마지막 자리(체크 숫자)가 맞지 않아요. 숫자를 다시 확인해 주세요.",
  restricted: "매장 내 바코드는 등록할 수 없어요. 저울 라벨·매장 자체 코드·쿠폰처럼 매장 안에서만 쓰는 바코드는 상품을 하나로 가리키지 못해요.",
  conflict: "이미 다른 상품에 연결된 바코드예요.",
  conflictSelf: "이미 이 상품에 연결된 바코드예요.",
  conflictRetry: "다른 요청과 겹쳐 연결하지 못했어요. 잠시 후 다시 시도해 주세요.",
} as const;

/**
 * 바코드 입력 검증: 정리 후 ASCII 숫자 8·12·13·14자리, 체크 숫자. 매장 내 범위 판정은 API가 한다
 * (범위 규칙이 API·DB에 한 곳에 있도록. 웹은 422 restricted_barcode를 문구로 바꾼다).
 */
export function validateBarcode(raw: string): Validated<{ code: string }> {
  const code = cleanBarcode(raw);
  if (!/^(?:[0-9]{8}|[0-9]{12,14})$/.test(code)) return { ok: false, fieldErrors: { code: BARCODE_MESSAGES.format } };
  if (!gtinCheckDigitValid(code.padStart(14, "0"))) return { ok: false, fieldErrors: { code: BARCODE_MESSAGES.checkDigit } };
  return { ok: true, value: { code } };
}

// ───────────────────────────── 입력 검증 ─────────────────────────────

export const PRODUCT_MESSAGES = {
  groupRequired: "상품군을 선택해 주세요.",
  typeRequired: "상품 유형을 선택해 주세요.",
  nameRequired: "이름을 입력해 주세요.",
  nameTooLong: `이름은 ${PRODUCT_NAME_MAX}자 이하로 입력해 주세요.`,
  textTooLong: `${TEXT_MAX}자 이하로 입력해 주세요.`,
  quantityFormat: MESSAGES.quantityFormat,
  quantityRequired: "규격 상품은 용량을 입력해야 해요.",
  quantityMissing: "단위를 골랐으면 용량도 입력해 주세요. 용량 없이 등록하려면 단위를 비워 두세요.",
  unitRequired: "용량 단위를 선택해 주세요.",
  unitNotAllowed: "규격 상품은 g·kg·mL·L·개 단위만 쓸 수 있어요. 단·망·팩은 신선 상품에서 골라 주세요.",
  packFormat: `입수는 1~${PACK_COUNT_MAX} 사이 정수로 입력해 주세요.`,
  packEa: "개 단위는 입수 1로만 등록해요. 계란 30구는 용량 30, 단위 개로 적어 주세요.",
  basePair: "기준량과 기준 단위는 함께 입력하거나 함께 비워 주세요.",
  baseUnitRequired: "기준 단위를 선택해 주세요.",
  attributeTooLong: `${ATTRIBUTE_MAX}자 이하로 입력해 주세요.`,
  storageInvalid: "보관 방식을 다시 골라 주세요.",
  invisibleChars: MESSAGES.invisibleChars,
  aliasRequired: "별칭을 입력해 주세요.",
  aliasTooLong: `별칭은 ${LABEL_MAX}자 이하로 입력해 주세요.`,
  aliasSameAsName: "상품 이름과 같은 별칭은 등록하지 않아도 돼요.",
  storeRequired: "마트를 선택해 주세요.",
  labelTooLong: `매장 표기명은 ${LABEL_MAX}자 이하로 입력해 주세요.`,
  noChanges: MESSAGES.noChanges,
  patchInvalid: MESSAGES.patchInvalid,
} as const;

function str(input: Record<string, unknown>, key: string): string {
  const value = input[key];
  return typeof value === "string" ? value : "";
}

function done<T>(errors: FieldErrors, value: T): Validated<T> {
  return Object.keys(errors).length ? { ok: false, fieldErrors: errors } : { ok: true, value };
}

/** 필수 글: 정리 후 1~max자, 보이지 않는 문자 거부. */
function requiredText(raw: string, field: string, max: number, messages: { required: string; tooLong: string }, errors: FieldErrors): string {
  const value = normalizeText(raw);
  if (!value) errors[field] = messages.required;
  else if (hasInvisibleChars(value)) errors[field] = PRODUCT_MESSAGES.invisibleChars;
  else if (charLength(value) > max) errors[field] = messages.tooLong;
  return value;
}

/** 선택 글: 비면 null(계약: 웹은 빈 입력을 null로 보냄). */
function optionalText(raw: string, field: string, max: number, tooLong: string, errors: FieldErrors): string | null {
  const value = normalizeText(raw);
  if (!value) return null;
  if (hasInvisibleChars(value)) errors[field] = PRODUCT_MESSAGES.invisibleChars;
  else if (charLength(value) > max) errors[field] = tooLong;
  return value;
}

/** 상품·별칭 이름 비교 키: 공백 유무를 무시한다(T07 리뷰 수정, API와 같음). 화면 미리 확인용, 최종 판정은 API. */
export const nameKey = compactKey;

export type ProductCreateBody = {
  group_id: string;
  product_type: ProductType;
  name: string;
  brand: string | null;
  manufacturer: string | null;
  origin: string | null;
  quantity: string | null;
  quantity_unit: QuantityUnit | null;
  pack_count: number;
  base_quantity: string | null;
  base_unit: BaseUnit | null;
  attributes: Attributes;
};

function checkPackCount(raw: string, errors: FieldErrors): number {
  const value = raw.trim();
  if (value === "") return 1;
  if (!/^[0-9]{1,3}$/.test(value) || Number(value) < 1) {
    errors.pack_count = PRODUCT_MESSAGES.packFormat;
    return 1;
  }
  return Number(value);
}

/** 상품 등록 입력 검증(브라우저와 서버 액션이 같이 쓴다). 입력 키는 API 필드 이름 + grade·variety·storage. */
export function validateProductCreate(input: Record<string, unknown>): Validated<ProductCreateBody> {
  const errors: FieldErrors = {};
  const groupId = str(input, "group_id");
  if (!isUuid(groupId)) errors.group_id = PRODUCT_MESSAGES.groupRequired;
  const type = str(input, "product_type");
  if (!isOneOf(PRODUCT_TYPES, type)) errors.product_type = PRODUCT_MESSAGES.typeRequired;
  const productType = (isOneOf(PRODUCT_TYPES, type) ? type : "STANDARD") as ProductType;

  const name = requiredText(str(input, "name"), "name", PRODUCT_NAME_MAX, { required: PRODUCT_MESSAGES.nameRequired, tooLong: PRODUCT_MESSAGES.nameTooLong }, errors);
  const brand = optionalText(str(input, "brand"), "brand", TEXT_MAX, PRODUCT_MESSAGES.textTooLong, errors);
  const manufacturer = optionalText(str(input, "manufacturer"), "manufacturer", TEXT_MAX, PRODUCT_MESSAGES.textTooLong, errors);
  const origin = optionalText(str(input, "origin"), "origin", TEXT_MAX, PRODUCT_MESSAGES.textTooLong, errors);

  const quantityRaw = str(input, "quantity").trim();
  const unitRaw = str(input, "quantity_unit");
  let quantity: string | null = null;
  let unit: QuantityUnit | null = null;
  if (quantityRaw) {
    if (isValidQuantity(quantityRaw)) quantity = quantityRaw;
    else errors.quantity = PRODUCT_MESSAGES.quantityFormat;
  }
  if (unitRaw) {
    if (!isOneOf(QUANTITY_UNITS, unitRaw)) errors.quantity_unit = PRODUCT_MESSAGES.unitRequired;
    else if (!unitsFor(productType).includes(unitRaw)) errors.quantity_unit = PRODUCT_MESSAGES.unitNotAllowed;
    else unit = unitRaw;
  }
  if (!quantityRaw && productType === "STANDARD" && isOneOf(PRODUCT_TYPES, type)) errors.quantity = PRODUCT_MESSAGES.quantityRequired;
  else if (!quantityRaw && unitRaw) errors.quantity = PRODUCT_MESSAGES.quantityMissing;
  if (quantityRaw && !unitRaw) errors.quantity_unit = PRODUCT_MESSAGES.unitRequired;

  const packCount = checkPackCount(str(input, "pack_count"), errors);
  if (unit === "ea" && packCount !== 1 && !errors.pack_count) errors.pack_count = PRODUCT_MESSAGES.packEa;

  const baseQuantityRaw = str(input, "base_quantity").trim();
  const baseUnitRaw = str(input, "base_unit");
  let baseQuantity: string | null = null;
  let baseUnit: BaseUnit | null = null;
  if (baseQuantityRaw || baseUnitRaw) {
    if (!baseQuantityRaw || !baseUnitRaw) errors.base_unit = PRODUCT_MESSAGES.basePair;
    if (baseQuantityRaw) {
      if (isValidQuantity(baseQuantityRaw)) baseQuantity = baseQuantityRaw;
      else errors.base_quantity = PRODUCT_MESSAGES.quantityFormat;
    }
    if (baseUnitRaw) {
      if (isOneOf(BASE_UNITS, baseUnitRaw)) baseUnit = baseUnitRaw;
      else errors.base_unit = PRODUCT_MESSAGES.baseUnitRequired;
    }
  }

  const attributes: Attributes = {};
  const grade = optionalText(str(input, "grade"), "grade", ATTRIBUTE_MAX, PRODUCT_MESSAGES.attributeTooLong, errors);
  if (grade) attributes.grade = grade;
  const variety = optionalText(str(input, "variety"), "variety", ATTRIBUTE_MAX, PRODUCT_MESSAGES.attributeTooLong, errors);
  if (variety) attributes.variety = variety;
  const storage = str(input, "storage");
  if (storage) {
    if (isOneOf(STORAGE_TYPES, storage)) attributes.storage = storage;
    else errors.storage = PRODUCT_MESSAGES.storageInvalid;
  }

  return done(errors, {
    group_id: groupId,
    product_type: productType,
    name,
    brand,
    manufacturer,
    origin,
    quantity,
    quantity_unit: unit,
    pack_count: packCount,
    base_quantity: baseQuantity,
    base_unit: baseUnit,
    attributes,
  });
}

/** 상품 수정 폼 → 바뀐 필드만(이름·브랜드·제조사·상품군). 바꿀 수 없는 필드는 받지 않는다(계약 C). */
export function buildProductPatch(original: Product, input: Record<string, unknown>): Validated<Record<string, unknown>> {
  const errors: FieldErrors = {};
  const patch: Record<string, unknown> = {};
  const name = requiredText(str(input, "name"), "name", PRODUCT_NAME_MAX, { required: PRODUCT_MESSAGES.nameRequired, tooLong: PRODUCT_MESSAGES.nameTooLong }, errors);
  if (name !== original.name) patch.name = name;
  for (const key of ["brand", "manufacturer"] as const) {
    const value = optionalText(str(input, key), key, TEXT_MAX, PRODUCT_MESSAGES.textTooLong, errors);
    if (value !== original[key]) patch[key] = value;
  }
  const groupId = str(input, "group_id");
  if (!isUuid(groupId)) errors.group_id = PRODUCT_MESSAGES.groupRequired;
  else if (groupId !== original.groupId) patch.group_id = groupId;
  return done(errors, patch);
}

const PRODUCT_PATCH_FIELDS = ["name", "brand", "manufacturer", "group_id", "active"] as const;

/** 서버 액션이 받은 상품 PATCH 본문 재검증: 허용 필드만, 같은 규칙으로 정규화. 빈 본문 거부. */
export function validateProductPatch(patch: unknown): Validated<Record<string, unknown>> {
  const invalid = { ok: false as const, fieldErrors: { _form: PRODUCT_MESSAGES.patchInvalid } };
  if (!isRaw(patch)) return invalid;
  const errors: FieldErrors = {};
  const body: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(patch)) {
    if (!(PRODUCT_PATCH_FIELDS as readonly string[]).includes(key)) return invalid;
    if (key === "name") {
      if (typeof value !== "string") return invalid;
      body.name = requiredText(value, "name", PRODUCT_NAME_MAX, { required: PRODUCT_MESSAGES.nameRequired, tooLong: PRODUCT_MESSAGES.nameTooLong }, errors);
    } else if (key === "brand" || key === "manufacturer") {
      if (value !== null && typeof value !== "string") return invalid;
      body[key] = value === null ? null : optionalText(value, key, TEXT_MAX, PRODUCT_MESSAGES.textTooLong, errors);
    } else if (key === "group_id") {
      if (!isUuid(value)) return invalid;
      body.group_id = value;
    } else {
      if (typeof value !== "boolean") return invalid;
      body.active = value;
    }
  }
  if (Object.keys(errors).length) return { ok: false, fieldErrors: errors };
  if (Object.keys(body).length === 0) return { ok: false, fieldErrors: { _form: PRODUCT_MESSAGES.noChanges } };
  return { ok: true, value: body };
}

export function validateAlias(raw: string, productName?: string): Validated<{ alias: string }> {
  const errors: FieldErrors = {};
  const alias = requiredText(raw, "alias", LABEL_MAX, { required: PRODUCT_MESSAGES.aliasRequired, tooLong: PRODUCT_MESSAGES.aliasTooLong }, errors);
  if (!errors.alias && productName !== undefined && nameKey(alias) === nameKey(productName)) errors.alias = PRODUCT_MESSAGES.aliasSameAsName;
  return done(errors, { alias });
}

export type StoreProductCreateBody = { store_id: string; product_id: string; store_label: string | null };

export function validateStoreProductCreate(input: Record<string, unknown>): Validated<StoreProductCreateBody> {
  const errors: FieldErrors = {};
  const storeId = str(input, "store_id");
  if (!isUuid(storeId)) errors.store_id = PRODUCT_MESSAGES.storeRequired;
  const productId = str(input, "product_id");
  if (!isUuid(productId)) errors._form = PRODUCT_MESSAGES.patchInvalid;
  const label = optionalText(str(input, "store_label"), "store_label", LABEL_MAX, PRODUCT_MESSAGES.labelTooLong, errors);
  return done(errors, { store_id: storeId, product_id: productId, store_label: label });
}

/** 마트별 상품 PATCH 재검증: store_label(문자열·null)·active만. */
export function validateStoreProductPatch(patch: unknown): Validated<Record<string, unknown>> {
  const invalid = { ok: false as const, fieldErrors: { _form: PRODUCT_MESSAGES.patchInvalid } };
  if (!isRaw(patch)) return invalid;
  const errors: FieldErrors = {};
  const body: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(patch)) {
    if (key === "store_label") {
      if (value !== null && typeof value !== "string") return invalid;
      body.store_label = value === null ? null : optionalText(value, "store_label", LABEL_MAX, PRODUCT_MESSAGES.labelTooLong, errors);
    } else if (key === "active") {
      if (typeof value !== "boolean") return invalid;
      body.active = value;
    } else {
      return invalid;
    }
  }
  if (Object.keys(errors).length) return { ok: false, fieldErrors: errors };
  if (Object.keys(body).length === 0) return { ok: false, fieldErrors: { _form: PRODUCT_MESSAGES.noChanges } };
  return { ok: true, value: body };
}

/** 관리자 목록 검색어(?q): 정리 후 1~100자, 보이지 않는 문자 없음. 아니면 무시(undefined). */
export function parseQuery(value: unknown): string | undefined {
  if (typeof value !== "string") return undefined;
  const q = normalizeText(value);
  if (!q || hasInvisibleChars(q) || charLength(q) > QUERY_MAX) return undefined;
  return q;
}

// ───────────────────────────── API 오류 → 화면 ─────────────────────────────

type Failed = Extract<AdminApiResult, { ok: false }>;

const PRODUCT_CONFLICT: FieldErrors = {
  name: "같은 상품군에 이름·브랜드·규격·원산지·속성이 모두 같은 상품이 있어요(비활성 포함). 공백 유무·대소문자·전각/반각 차이는 같은 것으로 봐요.",
};

const PRODUCT_VALIDATION: FieldErrors = {
  group_id: "활성 상품군을 선택해 주세요. 상품군을 옮길 때는 같은 카테고리의 활성 상품군만 고를 수 있어요.",
  product_type: PRODUCT_MESSAGES.typeRequired,
  name: `이름을 확인해 주세요. 1~${PRODUCT_NAME_MAX}자여야 해요.`,
  brand: `브랜드를 확인해 주세요. 1~${TEXT_MAX}자이고, 없으면 비워 두세요.`,
  manufacturer: `제조사를 확인해 주세요. 1~${TEXT_MAX}자이고, 없으면 비워 두세요.`,
  origin: `원산지를 확인해 주세요. 1~${TEXT_MAX}자이고, 없으면 비워 두세요.`,
  quantity: "용량을 확인해 주세요. 0보다 큰 숫자(정수 9자리·소수 3자리까지)이고, 규격 상품은 꼭 입력해야 해요.",
  quantity_unit: "단위를 확인해 주세요. 기준 단위(g·mL·개)와 같은 계열이어야 하고, 단·망·팩은 신선 상품만 쓸 수 있어요.",
  pack_count: `입수를 확인해 주세요. 1~${PACK_COUNT_MAX}이고, 개 단위는 1이어야 해요.`,
  base_quantity: MESSAGES.quantityFormat,
  base_unit: "기준 단위를 확인해 주세요. 기준량과 함께 입력하거나 함께 비워 두세요.",
  attributes: "속성(등급·품종·보관 방식)을 확인해 주세요. 등급·품종은 1~50자예요.",
  active: "상태 값을 확인해 주세요.",
};

export const PRODUCT_NOT_FOUND = "상품을 찾을 수 없어요. 목록에서 다시 찾아 주세요.";

export function mapProductFailure(result: Failed): FormFailure {
  return mapFailure(result, { conflict: PRODUCT_CONFLICT, validation: PRODUCT_VALIDATION, notFound: PRODUCT_NOT_FOUND });
}

export type BarcodeFailure = FormFailure & { conflictProductId?: string };

/** 바코드 추가 실패. 409면 이미 연결된 상품 ID(details product_id)를 같이 돌려 링크로 보여 준다. */
export function mapBarcodeFailure(result: Failed, productId: string): BarcodeFailure {
  // 409 conflict_retry(T07 리뷰 수정): 떼어 내기와 겹쳐 연결 상품을 찾지 못한 경우. product_id가 없고 다시 시도하면 된다
  const retry = result.status === 409 && (result.error?.details.some((detail) => detail.type === "conflict_retry") ?? false);
  const conflictProductId = result.status === 409 && !retry ? result.error?.details.find((detail) => detail.productId)?.productId : undefined;
  const failure = mapFailure(result, {
    conflict: {
      code: retry ? BARCODE_MESSAGES.conflictRetry : conflictProductId === productId ? BARCODE_MESSAGES.conflictSelf : BARCODE_MESSAGES.conflict,
    },
    validation: { code: BARCODE_MESSAGES.format },
    validationByType: (field, type) =>
      field !== "code"
        ? undefined
        : type === "restricted_barcode"
          ? BARCODE_MESSAGES.restricted
          : type === "invalid_check_digit"
            ? BARCODE_MESSAGES.checkDigit
            : undefined,
    notFound: PRODUCT_NOT_FOUND,
  });
  return conflictProductId && conflictProductId !== productId ? { ...failure, conflictProductId } : failure;
}

export function mapAliasFailure(result: Failed): FormFailure {
  return mapFailure(result, {
    conflict: { alias: "이미 등록된 별칭이에요. 공백 유무·대소문자·전각/반각만 다른 별칭도 같은 것으로 봐요." },
    validation: { alias: `별칭을 확인해 주세요. 1~${LABEL_MAX}자이고, 상품 이름과 같으면 안 돼요.` },
    notFound: PRODUCT_NOT_FOUND,
  });
}

export function mapStoreProductFailure(result: Failed): FormFailure {
  return mapFailure(result, {
    conflict: { product_id: "이 마트에는 이미 이 상품이 연결돼 있어요(비활성 포함). 목록에서 다시 활성화해 주세요." },
    validation: {
      store_id: "활성 마트를 선택해 주세요. 마트나 마트의 지역이 비활성일 수 있어요.",
      product_id: "비활성 상품에는 마트를 새로 연결할 수 없어요. 상품을 먼저 다시 활성화해 주세요.",
      store_label: `매장 표기명을 확인해 주세요. 1~${LABEL_MAX}자이고, 지우려면 비워 두세요.`,
      active: "상태 값을 확인해 주세요.",
    },
    notFound: "마트별 상품을 찾을 수 없어요. 화면을 새로 고친 뒤 다시 시도해 주세요.",
  });
}

/**
 * 상품군 선택지 글자. 다른 카테고리에 같은 이름(공백 유무·대소문자 무시)의 상품군이 있으면 카테고리 표시명을 붙인다.
 * 닫힌 선택 상자·키보드 이동·스크린리더는 optgroup 라벨을 읽지 않을 수 있어 선택지 글자만으로 구분되게 한다(codex S2-1).
 */
export function groupOptionLabel(group: ProductGroup, groups: readonly ProductGroup[]): string {
  const key = compactKey(group.name);
  const clash = groups.some((other) => other.categoryId !== group.categoryId && compactKey(other.name) === key);
  return clash ? `${group.name} · ${group.categoryName}` : group.name;
}

/**
 * 바코드가 붙은 상품을 비활성화할 때 안내(claude S3-2). 비활성 상품의 바코드는 소비자 조회에서 404가 되고,
 * 새 상품에 같은 바코드를 붙이려면 여기서 먼저 떼어 내야 한다.
 */
export function deactivateBarcodeNote(count: number): string | undefined {
  return count > 0 ? `바코드 ${count}개는 그대로 남아요. 새 상품으로 옮기려면 먼저 떼어 내세요.` : undefined;
}
