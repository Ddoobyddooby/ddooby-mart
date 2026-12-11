/**
 * 관리자 지역·마트·카테고리(T06)·상품군(T07) 순수 함수: 응답 파싱, 입력 검증, 요청 본문 만들기, API 오류 → 화면 오류 매핑.
 * 계약: claude-main T06 공통 계약(2026-12-11) + 보완(최종). 형식 규칙은 T04 DB CHECK와 같다.
 * 수량은 DecimalStr 문자열 그대로 주고받는다(산술 없음, SPEC 6절).
 */
import type { AdminApiResult, ApiErrorDetail } from "@/lib/admin/api";
import { formatDecimal } from "@/lib/money";

export const RESOURCES = ["regions", "stores", "categories", "product-groups"] as const;
export type Resource = (typeof RESOURCES)[number];

export const BASE_UNITS = ["g", "mL", "ea"] as const;
export type BaseUnit = (typeof BASE_UNITS)[number];

export type Region = { id: string; code: string; name: string; active: boolean };
export type Store = {
  id: string;
  regionId: string;
  regionCode: string;
  name: string;
  address: string | null;
  active: boolean;
};
export type Category = {
  id: string;
  code: string;
  name: string;
  baseQuantity: string;
  baseUnit: BaseUnit;
  sortOrder: number;
  active: boolean;
};
/** 상품군(T07 계약 B). category_id는 생성 후 변경 불가. */
export type ProductGroup = {
  id: string;
  categoryId: string;
  categoryCode: string;
  categoryName: string;
  name: string;
  active: boolean;
};
export type ItemOf<R extends Resource> = R extends "regions"
  ? Region
  : R extends "stores"
    ? Store
    : R extends "categories"
      ? Category
      : ProductGroup;

/**
 * 부모 범위 필터: 마트는 지역(region_id), 상품군은 카테고리(category_id). 목록 쿼리 이름과 항목의 부모 ID.
 * 부모는 생성 후 바뀌지 않는다(계약).
 */
export const SCOPE_PARAM: Partial<Record<Resource, "region_id" | "category_id">> = {
  stores: "region_id",
  "product-groups": "category_id",
};

export function scopeOf<R extends Resource>(resource: R, item: ItemOf<R>): string | null {
  if (resource === "stores") return (item as Store).regionId;
  if (resource === "product-groups") return (item as ProductGroup).categoryId;
  return null;
}

export type Page<T> = { items: T[]; nextCursor: string | null };

export type ActiveFilter = "all" | "active" | "inactive";

// ───────────────────────────── 형식 ─────────────────────────────

export const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export const CODE_PATTERN = /^[a-z0-9][a-z0-9-]{0,63}$/;
/** 기준량: 양수, 정수부 9자리·소수 3자리 이하(numeric(12,3)). 0은 별도로 거부. */
export const QUANTITY_PATTERN = /^[0-9]{1,9}(\.[0-9]{1,3})?$/;
export const SORT_ORDER_MIN = 0;
export const SORT_ORDER_MAX = 9999;
export const NAME_MAX = 100;
export const ADDRESS_MAX = 300;
/**
 * 커서는 서버가 만든 불투명 값이라 웹은 내용·형식을 보지 않고 그대로 돌려준다.
 * 상한은 계약(docs/api/contract.md 4절)의 2048자만 따른다(2026-12-11 512 → 1024, 2026-12-12 T07 계약 보완 2로 2048. 커서에 정렬 키 포함). 계약 상한이 바뀌면 이 값만 맞춘다.
 */
export const CURSOR_MAX = 2048;
export const PAGE_LIMIT = 20;

export function isUuid(value: unknown): value is string {
  return typeof value === "string" && UUID_PATTERN.test(value);
}

export function parseActiveFilter(value: unknown): ActiveFilter {
  return value === "true" ? "active" : value === "false" ? "inactive" : "all";
}

export function activeQuery(filter: ActiveFilter): string | undefined {
  return filter === "active" ? "true" : filter === "inactive" ? "false" : undefined;
}

export function isValidCursor(value: unknown): value is string {
  return typeof value === "string" && value.length > 0 && value.length <= CURSOR_MAX;
}

/**
 * 공백 문자: API(Python `str.isspace`, 정규식 `\s`)와 같은 집합. JS `\s`는 U+FEFF를 포함하고 U+001C~U+001F·U+0085를
 * 빼서 API와 결과가 달라지므로 직접 적는다.
 */
export const WS = "\\t\\n\\v\\f\\r\\u001c-\\u001f \\u0085\\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000";
const WS_RUN = new RegExp(`[${WS}]+`, "g");
const WS_EDGES = new RegExp(`^[${WS}]+|[${WS}]+$`, "g");
/**
 * 제어 문자(Cc)·서식 문자(Cf, 폭 없는 공백·방향 표시 등)·짝 없는 서로게이트(Cs). 공백 정리 뒤에도 남으면 거부
 * (리뷰 claude S2-2, API 0e7a7c8과 같은 규칙). u 플래그라 짝 맞은 서로게이트(이모지 등)는 한 글자로 보아 걸리지 않는다.
 */
const INVISIBLE = /[\p{Cc}\p{Cf}\p{Cs}]/u;

/** 이름 정리(API와 같음): 공백 연속(탭·개행 포함)을 1칸으로, 앞뒤 제거. 글자 수는 코드 포인트로 센다. */
export function normalizeText(value: string): string {
  return value.replace(WS_RUN, " ").replace(WS_EDGES, "");
}

/**
 * 비교 키(T07 리뷰 수정): NFKC → 소문자 → 공백 모두 제거. 상품·상품군·별칭 이름 키와 같이 공백 유무를 무시한다.
 * 화면 미리 확인·표시 구분용이며 최종 판정은 API.
 */
export function compactKey(value: string): string {
  return value.normalize("NFKC").toLowerCase().replace(WS_RUN, "");
}

type CategoryRef = { id: string; code: string; name: string };

/**
 * 카테고리 id → 표시명(codex S2-1). 표시명이 겹치는(compactKey 기준) 카테고리는 "이름 (code)"로 구분한다.
 * DB는 code가 다르면 같은 이름을 허용한다.
 */
export function categoryLabels(refs: readonly CategoryRef[]): Map<string, string> {
  const unique = new Map<string, CategoryRef>();
  for (const ref of refs) if (!unique.has(ref.id)) unique.set(ref.id, ref);
  const idsByKey = new Map<string, Set<string>>();
  for (const ref of unique.values()) {
    const key = compactKey(ref.name);
    idsByKey.set(key, (idsByKey.get(key) ?? new Set()).add(ref.id));
  }
  return new Map(
    [...unique.values()].map((ref) => [ref.id, (idsByKey.get(compactKey(ref.name))?.size ?? 0) > 1 ? `${ref.name} (${ref.code})` : ref.name]),
  );
}

/**
 * 화면에 넘기기 전에 카테고리 이름·상품군의 카테고리 이름을 표시명으로 바꾼다. 카테고리 목록과 상품군이 가리키는
 * 카테고리를 함께 보고 겹침을 판단한다(목록에 없는 카테고리도 구분되게).
 */
export function withCategoryLabels(categories: Category[], groups: ProductGroup[] = []): { categories: Category[]; groups: ProductGroup[] } {
  const labels = categoryLabels([
    ...categories,
    ...groups.map((group) => ({ id: group.categoryId, code: group.categoryCode, name: group.categoryName })),
  ]);
  return {
    categories: categories.map((category) => ({ ...category, name: labels.get(category.id) ?? category.name })),
    groups: groups.map((group) => ({ ...group, categoryName: labels.get(group.categoryId) ?? group.categoryName })),
  };
}

/** 주소 정리(API와 같음): 앞뒤 공백만 제거, 안쪽 연속 공백은 그대로(리뷰 claude S3-4). */
export function trimText(value: string): string {
  return value.replace(WS_EDGES, "");
}

export function hasInvisibleChars(value: string): boolean {
  return INVISIBLE.test(value);
}

export function charLength(value: string): number {
  return [...value].length;
}

// ───────────────────────────── 응답 파싱 ─────────────────────────────

type Raw = Record<string, unknown>;
const isRaw = (value: unknown): value is Raw => typeof value === "object" && value !== null && !Array.isArray(value);

export function parseRegion(raw: unknown): Region | null {
  if (!isRaw(raw)) return null;
  const { id, code, name, active } = raw;
  if (typeof id !== "string" || typeof code !== "string" || typeof name !== "string" || typeof active !== "boolean") return null;
  return { id, code, name, active };
}

export function parseStore(raw: unknown): Store | null {
  if (!isRaw(raw)) return null;
  const { id, region_id: regionId, region_code: regionCode, name, address, active } = raw;
  if (typeof id !== "string" || typeof regionId !== "string" || typeof regionCode !== "string") return null;
  if (typeof name !== "string" || typeof active !== "boolean") return null;
  if (address !== null && address !== undefined && typeof address !== "string") return null;
  return { id, regionId, regionCode, name, address: address ?? null, active };
}

export function parseCategory(raw: unknown): Category | null {
  if (!isRaw(raw)) return null;
  const { id, code, name, base_quantity: baseQuantity, base_unit: baseUnit, sort_order: sortOrder, active } = raw;
  if (typeof id !== "string" || typeof code !== "string" || typeof name !== "string") return null;
  if (typeof baseQuantity !== "string" || !(BASE_UNITS as readonly unknown[]).includes(baseUnit)) return null;
  if (typeof sortOrder !== "number" || !Number.isInteger(sortOrder) || typeof active !== "boolean") return null;
  return { id, code, name, baseQuantity, baseUnit: baseUnit as BaseUnit, sortOrder, active };
}

export function parseProductGroup(raw: unknown): ProductGroup | null {
  if (!isRaw(raw)) return null;
  const { id, category_id: categoryId, category_code: categoryCode, category_name: categoryName, name, active } = raw;
  if (typeof id !== "string" || typeof categoryId !== "string" || typeof categoryCode !== "string") return null;
  if (typeof categoryName !== "string" || typeof name !== "string" || typeof active !== "boolean") return null;
  return { id, categoryId, categoryCode, categoryName, name, active };
}

const PARSERS: { [R in Resource]: (raw: unknown) => ItemOf<R> | null } = {
  regions: parseRegion,
  stores: parseStore,
  categories: parseCategory,
  "product-groups": parseProductGroup,
};

export function parseItem<R extends Resource>(resource: R, raw: unknown): ItemOf<R> | null {
  return PARSERS[resource](raw) as ItemOf<R> | null;
}

/** {"items":[...],"next_cursor"} 파싱. 항목 하나라도 계약과 다르면 null(일부만 그리지 않는다). */
export function parsePage<R extends Resource>(resource: R, raw: unknown): Page<ItemOf<R>> | null {
  if (!isRaw(raw) || !Array.isArray(raw.items)) return null;
  const nextCursor = raw.next_cursor;
  if (nextCursor !== null && !isValidCursor(nextCursor)) return null;
  const items: ItemOf<R>[] = [];
  for (const entry of raw.items) {
    const item = parseItem(resource, entry);
    if (!item) return null;
    items.push(item);
  }
  return { items, nextCursor: nextCursor ?? null };
}

// ───────────────────────────── 입력 검증·요청 본문 ─────────────────────────────

export type FieldErrors = Partial<Record<string, string>>;
export type Validated<T> = { ok: true; value: T } | { ok: false; fieldErrors: FieldErrors };

export const MESSAGES = {
  codeFormat: "영문 소문자·숫자·하이픈(-)으로 64자 이하, 첫 글자는 영문 소문자나 숫자여야 해요.",
  nameRequired: "이름을 입력해 주세요.",
  nameTooLong: `이름은 ${NAME_MAX}자 이하로 입력해 주세요.`,
  addressTooLong: `주소는 ${ADDRESS_MAX}자 이하로 입력해 주세요.`,
  regionRequired: "지역을 선택해 주세요.",
  categoryRequired: "카테고리를 선택해 주세요.",
  quantityFormat: "0보다 큰 숫자로, 정수 9자리·소수 3자리까지 입력해 주세요. 예: 100, 0.5",
  unitRequired: "기준 단위를 선택해 주세요.",
  sortOrderFormat: `${SORT_ORDER_MIN}~${SORT_ORDER_MAX} 사이 정수로 입력해 주세요.`,
  invisibleChars: "보이지 않는 문자(제어 문자·폭 없는 공백 등)는 쓸 수 없어요. 지우고 다시 입력해 주세요.",
  noChanges: "바뀐 내용이 없어요.",
  patchInvalid: "요청을 처리할 수 없어요. 화면을 새로 고친 뒤 다시 시도해 주세요.",
} as const;

function str(input: Record<string, unknown>, key: string): string {
  const value = input[key];
  return typeof value === "string" ? value : "";
}

function checkName(raw: string, errors: FieldErrors): string {
  const name = normalizeText(raw);
  if (!name) errors.name = MESSAGES.nameRequired;
  else if (hasInvisibleChars(name)) errors.name = MESSAGES.invisibleChars;
  else if (charLength(name) > NAME_MAX) errors.name = MESSAGES.nameTooLong;
  return name;
}

function checkCode(raw: string, errors: FieldErrors): string {
  const code = raw.trim();
  if (!CODE_PATTERN.test(code)) errors.code = MESSAGES.codeFormat;
  return code;
}

/** 주소: 공백뿐이면 null(지우기). */
function checkAddress(raw: string, errors: FieldErrors): string | null {
  const address = trimText(raw);
  if (!address) return null;
  if (hasInvisibleChars(address)) errors.address = MESSAGES.invisibleChars;
  else if (charLength(address) > ADDRESS_MAX) errors.address = MESSAGES.addressTooLong;
  return address;
}

export function isValidQuantity(value: string): boolean {
  return QUANTITY_PATTERN.test(value) && /[1-9]/.test(value);
}

function checkQuantity(raw: string, errors: FieldErrors): string {
  const value = raw.trim();
  if (!isValidQuantity(value)) errors.base_quantity = MESSAGES.quantityFormat;
  return value;
}

function checkSortOrder(raw: string, errors: FieldErrors): number {
  const value = raw.trim();
  if (value === "") return 0;
  if (!/^[0-9]{1,4}$/.test(value)) {
    errors.sort_order = MESSAGES.sortOrderFormat;
    return 0;
  }
  const parsed = Number(value);
  if (parsed < SORT_ORDER_MIN || parsed > SORT_ORDER_MAX) errors.sort_order = MESSAGES.sortOrderFormat;
  return parsed;
}

function done<T>(errors: FieldErrors, value: T): Validated<T> {
  return Object.keys(errors).length ? { ok: false, fieldErrors: errors } : { ok: true, value };
}

export type RegionCreateBody = { code: string; name: string };
export type StoreCreateBody = { region_id: string; name: string; address?: string };
export type CategoryCreateBody = { code: string; name: string; base_quantity: string; base_unit: BaseUnit; sort_order: number };

export function validateRegionCreate(input: Record<string, unknown>): Validated<RegionCreateBody> {
  const errors: FieldErrors = {};
  const code = checkCode(str(input, "code"), errors);
  const name = checkName(str(input, "name"), errors);
  return done(errors, { code, name });
}

export function validateStoreCreate(input: Record<string, unknown>): Validated<StoreCreateBody> {
  const errors: FieldErrors = {};
  const regionId = str(input, "region_id");
  if (!isUuid(regionId)) errors.region_id = MESSAGES.regionRequired;
  const name = checkName(str(input, "name"), errors);
  const address = checkAddress(str(input, "address"), errors);
  // 주소 생략 = null(계약). 빈 문자열은 보내지 않는다.
  return done(errors, address === null ? { region_id: regionId, name } : { region_id: regionId, name, address });
}

export type ProductGroupCreateBody = { category_id: string; name: string };

export function validateProductGroupCreate(input: Record<string, unknown>): Validated<ProductGroupCreateBody> {
  const errors: FieldErrors = {};
  const categoryId = str(input, "category_id");
  if (!isUuid(categoryId)) errors.category_id = MESSAGES.categoryRequired;
  const name = checkName(str(input, "name"), errors);
  return done(errors, { category_id: categoryId, name });
}

export function validateCategoryCreate(input: Record<string, unknown>): Validated<CategoryCreateBody> {
  const errors: FieldErrors = {};
  const code = checkCode(str(input, "code"), errors);
  const name = checkName(str(input, "name"), errors);
  const baseQuantity = checkQuantity(str(input, "base_quantity"), errors);
  const unit = str(input, "base_unit");
  if (!(BASE_UNITS as readonly string[]).includes(unit)) errors.base_unit = MESSAGES.unitRequired;
  const sortOrder = checkSortOrder(str(input, "sort_order"), errors);
  return done(errors, {
    code,
    name,
    base_quantity: baseQuantity,
    base_unit: unit as BaseUnit,
    sort_order: sortOrder,
  });
}

/**
 * 수정 본문: 바뀐 필드만 담는다. 코드·지역·기준 단위는 생성 후 변경 불가라 폼에서 받지 않는다(계약).
 * 바뀐 것이 없으면 빈 객체 → 호출 쪽이 "바뀐 내용 없음"을 알린다.
 */
export function validateUpdate(resource: Resource, original: ItemOf<Resource>, input: Record<string, unknown>): Validated<Record<string, unknown>> {
  const errors: FieldErrors = {};
  const patch: Record<string, unknown> = {};
  const name = checkName(str(input, "name"), errors);
  if (name !== original.name) patch.name = name;

  if (resource === "stores") {
    const store = original as Store;
    const address = checkAddress(str(input, "address"), errors);
    if (address !== store.address) patch.address = address;
  }
  if (resource === "categories") {
    const category = original as Category;
    const baseQuantity = checkQuantity(str(input, "base_quantity"), errors);
    if (baseQuantity !== category.baseQuantity) patch.base_quantity = baseQuantity;
    const sortOrder = checkSortOrder(str(input, "sort_order"), errors);
    if (sortOrder !== category.sortOrder) patch.sort_order = sortOrder;
  }
  return done(errors, patch);
}

const PATCH_FIELDS: Record<Resource, readonly string[]> = {
  regions: ["name", "active"],
  stores: ["name", "address", "active"],
  categories: ["name", "base_quantity", "sort_order", "active"],
  "product-groups": ["name", "active"],
};

/**
 * 서버 액션이 받은 PATCH 본문을 다시 검증한다(브라우저 입력은 믿지 않는다).
 * 허용 필드만, 값은 생성 때와 같은 규칙. 정규화한 값으로 새 객체를 만든다. 빈 본문은 거부.
 */
export function validatePatch(resource: Resource, patch: unknown): Validated<Record<string, unknown>> {
  if (!isRaw(patch)) return { ok: false, fieldErrors: { _form: MESSAGES.patchInvalid } };
  const allowed = PATCH_FIELDS[resource];
  const errors: FieldErrors = {};
  const body: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(patch)) {
    if (!allowed.includes(key)) return { ok: false, fieldErrors: { _form: MESSAGES.patchInvalid } };
    if (key === "name") {
      if (typeof value === "string") body.name = checkName(value, errors);
      else errors.name = MESSAGES.nameRequired;
    } else if (key === "address") {
      if (value === null) body.address = null;
      else if (typeof value === "string") body.address = checkAddress(value, errors);
      else errors.address = MESSAGES.addressTooLong;
    } else if (key === "base_quantity") {
      if (typeof value === "string") body.base_quantity = checkQuantity(value, errors);
      else errors.base_quantity = MESSAGES.quantityFormat;
    } else if (key === "sort_order") {
      if (typeof value === "number" && Number.isInteger(value) && value >= SORT_ORDER_MIN && value <= SORT_ORDER_MAX) body.sort_order = value;
      else errors.sort_order = MESSAGES.sortOrderFormat;
    } else if (typeof value === "boolean") {
      body.active = value;
    } else {
      return { ok: false, fieldErrors: { _form: MESSAGES.patchInvalid } };
    }
  }
  if (Object.keys(errors).length) return { ok: false, fieldErrors: errors };
  if (Object.keys(body).length === 0) return { ok: false, fieldErrors: { _form: MESSAGES.noChanges } };
  return { ok: true, value: body };
}

// ───────────────────────────── API 오류 → 화면 ─────────────────────────────

export type FormFailure = {
  /** unauthenticated: 로그인 화면으로 보낸다. 나머지는 폼 위·필드 옆에 표시. */
  kind: "unauthenticated" | "forbidden" | "not_found" | "conflict" | "validation" | "unavailable";
  formError: string | null;
  fieldErrors: FieldErrors;
};

/** 409 필드별 문구(중복). 계약: loc ["body","<필드>"]. */
const CONFLICT_MESSAGES: Record<Resource, FieldErrors> = {
  regions: { code: "이미 쓰고 있는 지역 코드예요.", name: "같은 이름의 지역이 있어요." },
  stores: { name: "이 지역에 같은 이름의 마트가 있어요(비활성 포함). 지점명으로 구분해 주세요." },
  categories: { code: "이미 쓰고 있는 카테고리 코드예요.", name: "같은 이름의 카테고리가 있어요." },
  "product-groups": { name: "이 카테고리에 같은 이름의 상품군이 있어요(비활성 포함). 공백 유무·대소문자·전각/반각만 다른 이름도 같은 이름으로 봐요." },
};

/** 422 필드별 문구. API 영어 message는 화면에 쓰지 않는다. */
const VALIDATION_MESSAGES: FieldErrors = {
  code: MESSAGES.codeFormat,
  name: "이름을 확인해 주세요. 1~100자여야 해요.",
  address: "주소를 확인해 주세요. 1~300자여야 하고, 지우려면 비워 두세요.",
  region_id: "활성 지역을 선택해 주세요. 지역이 비활성이거나 없어졌을 수 있어요.",
  category_id: "활성 카테고리를 선택해 주세요. 카테고리가 비활성이거나 없어졌을 수 있어요.",
  base_quantity: MESSAGES.quantityFormat,
  base_unit: "기준 단위는 g·mL·개 중 하나이고, 등록한 뒤에는 바꿀 수 없어요.",
  sort_order: MESSAGES.sortOrderFormat,
  active: "상태 값을 확인해 주세요.",
};

export const FORM_MESSAGES = {
  forbidden: "이 계정에는 관리자 권한이 없어요. 다른 계정으로 로그인해 주세요.",
  notFound: "대상을 찾을 수 없어요. 목록을 새로 고친 뒤 다시 시도해 주세요.",
  conflict: "이미 같은 값이 있어요. 입력값을 확인해 주세요.",
  validation: "입력값을 확인해 주세요.",
  unavailable: "지금은 저장할 수 없어요. 연결을 확인하고 잠시 후 다시 시도해 주세요.",
} as const;

export function fieldOf(detail: ApiErrorDetail): string | null {
  if (detail.loc[0] !== "body" || detail.loc.length < 2) return null;
  const field = detail.loc[1];
  return typeof field === "string" ? field : null;
}

/** 실패한 API 결과를 폼 오류로. 필드에 붙일 수 없는 오류는 formError로. */
export function mapApiFailure(resource: Resource, result: Extract<AdminApiResult, { ok: false }>): FormFailure {
  return mapFailure(result, { conflict: CONFLICT_MESSAGES[resource], validation: VALIDATION_MESSAGES });
}

export type FailureTables = {
  /** 409 필드별 문구 */
  conflict: FieldErrors;
  /** 422 필드별 문구 */
  validation: FieldErrors;
  /** 422 필드별 문구를 오류 type으로 고를 때(예: 바코드 restricted_barcode). 없으면 validation */
  validationByType?: (field: string, type: string) => string | undefined;
  /** 404 문구(기본: 대상을 찾을 수 없음) */
  notFound?: string;
};

/** 상태별 공통 분기 + 표에서 필드 문구를 고른다. T06·T07 화면이 같이 쓴다. */
export function mapFailure(result: Extract<AdminApiResult, { ok: false }>, tables: FailureTables): FormFailure {
  const { status, error } = result;
  if (status === 401) return { kind: "unauthenticated", formError: null, fieldErrors: {} };
  if (status === 403) return { kind: "forbidden", formError: FORM_MESSAGES.forbidden, fieldErrors: {} };
  if (status === 404) return { kind: "not_found", formError: tables.notFound ?? FORM_MESSAGES.notFound, fieldErrors: {} };

  if (status === 409 || status === 422) {
    const fieldErrors: FieldErrors = {};
    for (const detail of error?.details ?? []) {
      const field = fieldOf(detail);
      if (!field || fieldErrors[field]) continue;
      const message =
        status === 409
          ? tables.conflict[field]
          : (tables.validationByType?.(field, detail.type) ?? tables.validation[field]);
      if (message) fieldErrors[field] = message;
    }
    const hasField = Object.keys(fieldErrors).length > 0;
    return {
      kind: status === 409 ? "conflict" : "validation",
      formError: hasField ? null : status === 409 ? FORM_MESSAGES.conflict : FORM_MESSAGES.validation,
      fieldErrors,
    };
  }
  return { kind: "unavailable", formError: FORM_MESSAGES.unavailable, fieldErrors: {} };
}

// ───────────────────────────── 표시 ─────────────────────────────

export const UNIT_LABELS: Record<BaseUnit, string> = { g: "g", mL: "mL", ea: "개" };

/** "1000" + g → "1,000g", "1" + ea → "1개". 형식이 틀리면 null(호출 쪽이 "확인 불가" 표시). 산술 없음. */
export function formatBaseQuantity(quantity: string, unit: BaseUnit): string | null {
  const formatted = formatDecimal(quantity);
  return formatted === null ? null : `${formatted}${UNIT_LABELS[unit]}`;
}
