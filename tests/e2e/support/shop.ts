/** 기초 자료(지역 → 마트 → 상품군 → 상품 → 파는 마트)를 관리자 화면으로 등록하는 단계들. */
import { expect, type Locator, type Page } from "@playwright/test";

import { uniqueId } from "./admin.ts";

export type Shop = {
  region: { code: string; name: string };
  store: { name: string };
  product: { id: string; name: string };
};

/** supabase/seed.sql에 있는 카테고리의 화면 표기 */
const CATEGORY = "우유 (milk)";

/**
 * 버튼을 눌러 폼을 연다. 화면이 막 뜬 직후의 클릭은 스크립트가 붙기 전이라 사라질 수 있어 열릴 때까지 누른다.
 * 열리면 버튼이 없어지므로 두 번 열리지 않는다.
 */
async function open(button: Locator, form: Locator) {
  await expect(async () => {
    if (!(await form.isVisible())) await button.click({ timeout: 1_000 });
    await expect(form).toBeVisible({ timeout: 1_000 });
  }).toPass({ timeout: 15_000 });
}

/** 지역·마트·상품군처럼 모양이 같은 목록 화면에서 하나를 등록한다. */
async function register(page: Page, path: string, noun: string, name: string, fill: (form: Locator) => Promise<void>) {
  await page.goto(path);
  const form = page.getByRole("region", { name: `새 ${noun} 등록` });
  await open(page.getByRole("button", { name: `${noun} 등록`, exact: true }), form);
  await fill(form);
  await form.getByLabel("이름", { exact: true }).fill(name);
  await form.getByRole("button", { name: "등록", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: `‘${name}’` })).toContainText("등록했어요");
  await expect(page.getByRole("list", { name: `${noun} 목록` }).getByRole("heading", { name, exact: true })).toBeVisible();
}

export async function registerRegion(page: Page): Promise<Shop["region"]> {
  const id = uniqueId();
  const region = { code: `e2e-${id}`, name: `시험동 ${id}` };
  await register(page, "/admin/regions", "지역", region.name, (form) => form.getByLabel("코드").fill(region.code));
  return region;
}

export async function registerStore(page: Page, region: Shop["region"], label = "시험마트"): Promise<Shop["store"]> {
  const store = { name: `${label} ${uniqueId()}` };
  await register(page, "/admin/stores", "마트", store.name, async (form) => {
    await form.getByLabel("지역").selectOption({ label: `${region.name} (${region.code})` });
  });
  return store;
}

/** 900mL 규격 상품. 등록을 마치면 상품 상세 화면에 있다. */
export async function registerProduct(page: Page, label = "시험우유", category = CATEGORY): Promise<Shop["product"]> {
  const id = uniqueId();
  const group = `${label}군 ${id}`;
  await register(page, "/admin/product-groups", "상품군", group, async (form) => {
    await form.getByLabel("카테고리").selectOption({ label: category });
  });

  const name = `${label} ${id}`;
  await page.goto("/admin/products/new");
  const groupSelect = page.getByLabel("상품군");
  await expect(groupSelect).toBeFocused(); // 스크립트가 붙은 뒤 첫 칸으로 포커스가 간다. 그 전에 고른 값은 사라질 수 있다
  await groupSelect.selectOption({ label: `${group} · ${category}` });
  await page.getByRole("radio", { name: /^규격 상품/ }).check();
  await page.getByLabel("이름", { exact: true }).fill(name);
  await page.getByLabel("용량", { exact: true }).fill("900");
  await page.getByLabel("단위", { exact: true }).selectOption("mL");
  await page.getByRole("button", { name: "확인하기" }).click();
  await expect(page.getByRole("region", { name: "이대로 등록할까요?" })).toContainText("900mL");
  await page.getByRole("button", { name: "등록", exact: true }).click();
  await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
  const productId = /\/admin\/products\/([0-9a-f-]{36})/.exec(page.url())?.[1];
  if (!productId) throw new Error("등록한 상품의 주소를 읽지 못했습니다");
  return { id: productId, name };
}

/** 상품 상세 화면에서 파는 마트를 연결한다. */
export async function linkStore(page: Page, { region, store }: Pick<Shop, "region" | "store">) {
  const form = page.getByRole("form", { name: "파는 마트 추가" });
  await open(page.getByRole("button", { name: "마트 추가" }), form);
  await form.getByLabel("마트", { exact: true }).selectOption({ label: `${store.name} (${region.name})` });
  await form.getByRole("button", { name: "추가", exact: true }).click();
  await expect(storeRow(page, store)).toBeVisible();
}

export const storeRow = (page: Page, store: Shop["store"]) => page.getByRole("list", { name: "파는 마트 목록" }).getByRole("listitem", { name: store.name });

export async function registerShop(page: Page): Promise<Shop> {
  const region = await registerRegion(page);
  const store = await registerStore(page, region);
  const product = await registerProduct(page);
  await linkStore(page, { region, store });
  return { region, store, product };
}

type Place = Pick<Shop, "region" | "store">;

/** 상품을 마트에 연결하고 방금 확인한 일반가를 넣는다. price는 숫자만 쓴다. */
export async function sellAt(page: Page, product: Shop["product"], place: Place, price: string, options: PriceOptions = {}) {
  await page.goto(`/admin/products/${product.id}`);
  await linkStore(page, place);
  await recordPrice(page, product, place, price, options);
}

export type PriceOptions = {
  /** 생략하면 방금 확인한 것 */
  observedAt?: Date;
  /** 시작일과 마지막 날(그날 포함) */
  period?: Period;
} & (
  | { type?: "일반가" }
  | { type: "행사가"; promotion: string }
  | { type: "회원가"; condition: string }
  | { type: "N+M 증정"; buy: number; free: number }
);
export type Period = { from: string; until: string };

/** 이미 연결한 마트에 가격을 하나 더 넣는다. 같은 마트의 앞 가격은 그대로 남는다. */
export async function recordPrice(page: Page, product: Shop["product"], { store }: Place, price: string, options: PriceOptions = {}) {
  await page.goto(`/admin/products/${product.id}`);
  await storeRow(page, store).getByRole("link", { name: "가격 입력" }).click();
  await createSource(page); // 출처 칸이 열렸으니 스크립트가 붙었다. 그 전에 넣은 값은 사라질 수 있다
  const field = (name: string) => page.getByLabel(name, { exact: true });
  if (options.type) await field("가격 유형").selectOption({ label: options.type });
  if (options.type === "행사가") {
    // 보기의 글자에는 기간이 붙는다
    const value = await field("행사").locator("option", { hasText: options.promotion }).getAttribute("value");
    await field("행사").selectOption(value);
  }
  if (options.type === "회원가") await field("조건").fill(options.condition);
  if (options.type === "N+M 증정") {
    await field("사는 개수").fill(String(options.buy));
    await field("더 주는 개수").fill(String(options.free));
  }
  await page.getByLabel(/^판매가/).fill(price);
  if (options.period) {
    await field("시작일 (선택)").fill(options.period.from);
    await field("마지막 날 (선택, 그날 포함)").fill(options.period.until);
  }
  if (options.observedAt) await field("확인한 날짜와 시각 (한국 시간)").fill(kst(options.observedAt).slice(0, 16));
  await page.getByRole("button", { name: "입력 내용 확인" }).click();
  await page.getByRole("button", { name: "가격 저장" }).click();
  await expect(page.getByText("가격을 저장했어요.")).toBeVisible();
}

/** 가격·행사 폼에서 새 출처를 만들어 고른다. */
async function createSource(page: Page) {
  const source = page.getByRole("group", { name: "새 출처" });
  await open(page.getByRole("button", { name: "새 출처 만들기" }), source);
  const label = `소비자 화면 시험 ${uniqueId()}`;
  await source.getByLabel("유형").selectOption({ label: "직접 확인" });
  await source.getByLabel("이름").fill(label);
  await source.getByRole("button", { name: "출처 만들기" }).click();
  await expect(page.getByLabel("출처 (가격 근거)").locator("option:checked")).toHaveText(`직접 확인 · ${label}`);
}

/** 기간이 정해진 행사를 등록한다. 가격은 recordPrice로 넣는다. */
export async function registerPromotion(page: Page, { region, store }: Place, label: string, { from, until }: Period): Promise<{ id: string; title: string }> {
  const title = `${label} ${uniqueId()}`;
  await page.goto("/admin/promotions");
  const form = page.getByRole("form", { name: "행사 등록" });
  await open(page.getByRole("button", { name: "행사 등록", exact: true }), form);
  await form.getByLabel("마트", { exact: true }).selectOption({ label: `${store.name} (${region.code})` });
  await createSource(page);
  await form.getByLabel("행사 이름").fill(title);
  await form.getByLabel("시작일").fill(from);
  await form.getByLabel("마지막 날 (그날 포함)").fill(until);
  await form.getByRole("button", { name: "등록 내용 확인" }).click();
  await form.getByRole("button", { name: "등록", exact: true }).click();
  await expect(page.getByText("행사를 등록했어요.")).toBeVisible();
  const id = /\/admin\/promotions\/([0-9a-f-]{36})/.exec(page.url())?.[1];
  if (!id) throw new Error("등록한 행사의 주소를 읽지 못했습니다");
  return { id, title };
}

export async function registerBarcode(page: Page, product: Shop["product"], code: string) {
  await page.goto(`/admin/products/${product.id}`);
  const section = page.getByRole("region", { name: /^바코드/ });
  const added = section.getByRole("list", { name: "바코드 목록" }).getByText(code, { exact: true });
  // 스크립트가 붙기 전에 넣은 값은 사라질 수 있다. 칸은 추가한 뒤에 비므로 두 번 넣지 않는다
  await expect(async () => {
    await section.getByLabel("바코드 숫자").fill(code, { timeout: 1_000 });
    await section.getByRole("button", { name: "추가", exact: true }).click({ timeout: 1_000 });
    await expect(added).toBeVisible({ timeout: 3_000 });
  }).toPass({ timeout: 15_000 });
}

const DAY_MS = 24 * 60 * 60 * 1000;
/** KST 벽시계 시각 "YYYY-MM-DDTHH:mm:ss.sssZ"(끝의 Z는 뜻이 없다) */
const kst = (time: Date) => new Date(time.getTime() + 9 * 60 * 60 * 1000).toISOString();
export const daysAgo = (days: number) => new Date(Date.now() - days * DAY_MS);
/** 오늘(KST)에서 days일 뒤의 날짜 "YYYY-MM-DD" */
export const dayFromToday = (days: number) => kst(daysAgo(-days)).slice(0, 10);
