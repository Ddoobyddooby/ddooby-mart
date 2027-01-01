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

/** 우유 900mL 규격 상품. 등록을 마치면 상품 상세 화면에 있다. */
export async function registerProduct(page: Page, label = "시험우유"): Promise<Shop["product"]> {
  const id = uniqueId();
  const group = `${label}군 ${id}`;
  await register(page, "/admin/product-groups", "상품군", group, async (form) => {
    await form.getByLabel("카테고리").selectOption({ label: CATEGORY });
  });

  const name = `${label} ${id}`;
  await page.goto("/admin/products/new");
  const groupSelect = page.getByLabel("상품군");
  await expect(groupSelect).toBeFocused(); // 스크립트가 붙은 뒤 첫 칸으로 포커스가 간다. 그 전에 고른 값은 사라질 수 있다
  await groupSelect.selectOption({ label: `${group} · ${CATEGORY}` });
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

/** 상품을 마트에 연결하고 방금 확인한 일반가를 넣는다. price는 숫자만 쓴다. */
export async function sellAt(page: Page, product: Shop["product"], { region, store }: Pick<Shop, "region" | "store">, price: string) {
  await page.goto(`/admin/products/${product.id}`);
  await linkStore(page, { region, store }); // 폼이 열렸으니 스크립트가 붙었다. 아래 링크는 화면을 새로 받지 않는다
  await storeRow(page, store).getByRole("link", { name: "가격 입력" }).click();
  await page.getByLabel("판매가", { exact: true }).fill(price);
  await page.getByRole("button", { name: "새 출처 만들기" }).click();
  const source = page.getByRole("group", { name: "새 출처" });
  await source.getByLabel("유형").selectOption({ label: "직접 확인" });
  await source.getByLabel("이름").fill("소비자 화면 시험");
  await source.getByRole("button", { name: "출처 만들기" }).click();
  await expect(page.getByLabel("출처 (가격 근거)").locator("option:checked")).toHaveText("직접 확인 · 소비자 화면 시험");
  await page.getByRole("button", { name: "입력 내용 확인" }).click();
  await page.getByRole("button", { name: "가격 저장" }).click();
  await expect(page.getByText("가격을 저장했어요.")).toBeVisible();
}
