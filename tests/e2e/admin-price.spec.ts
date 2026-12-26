import { expect, type Browser, type Page } from "@playwright/test";

import { createAdmin, enroll, signIn, signOut } from "./support/admin.ts";
import { test } from "./support/fixtures.ts";
import { registerShop, storeRow, type Shop } from "./support/shop.ts";
import { loadStack } from "./support/stack.ts";

const FIRST = "4,580원";
const FIXED = "4,280원";

/** 로그인하지 않은 새 방문자로 소비자 상품 화면을 본다. 화면이 전에 보던 탭을 기억하므로 볼 때마다 새로 연다. */
async function asConsumer(browser: Browser, { product, region }: Shop, look: (page: Page) => Promise<void>) {
  const context = await browser.newContext({ baseURL: loadStack().webUrl });
  const page = await context.newPage();
  await page.goto(`/products/${product.id}?region=${region.code}`);
  await expect(page.getByRole("heading", { name: product.name, level: 1 })).toBeVisible();
  await look(page);
  await context.close();
}

const expectConsumerPrice = (browser: Browser, shop: Shop, price: string, gone?: string) =>
  asConsumer(browser, shop, async (page) => {
    const row = page.getByRole("region", { name: "마트별 일반가" }).getByRole("listitem");
    await expect(row).toHaveCount(1);
    await expect(row).toContainText(shop.store.name);
    await expect(row).toContainText(price);
    await expect(row).toContainText("직접 확인");
    await expect(page.getByRole("main")).toContainText(`일반가 · 마트 1곳에서 확인${price}`);
    if (gone) await expect(page.getByRole("main")).not.toContainText(gone);
  });

const expectNoConsumerPrice = (browser: Browser, shop: Shop) =>
  asConsumer(browser, shop, async (page) => {
    await expect(page.getByRole("tabpanel", { name: "가격 비교" }).getByText("아직 확인한 가격이 없어요")).toBeVisible();
    await page.getByRole("tab", { name: "가격 이력" }).click();
    await expect(page.getByRole("status").filter({ hasText: "가격 기록 0건" })).toBeAttached();
    for (const price of [FIRST, FIXED]) await expect(page.getByRole("main")).not.toContainText(price);
  });

test("인증 앱을 등록한 관리자가 가격을 입력·정정·철회하면 소비자 화면이 따라 바뀐다", async ({ page, browser }) => {
  test.setTimeout(150_000);

  await test.step("첫 로그인에서 인증 앱을 등록하고, 로그아웃한 뒤 숫자로 다시 로그인한다", async () => {
    const admin = await enroll(page, await createAdmin());
    await signOut(page);
    await page.goto("/admin/prices");
    await expect(page).toHaveURL(/\/admin\/login/);
    await signIn(page, admin);
  });

  const shop = await test.step("지역·마트·상품을 등록한다", () => registerShop(page));
  await test.step("소비자 화면에는 아직 가격이 없다", () => expectNoConsumerPrice(browser, shop));

  await test.step("가격을 입력한다", async () => {
    await storeRow(page, shop.store).getByRole("link", { name: "가격 입력" }).click();
    await page.getByLabel("판매가", { exact: true }).fill("4,580");
    await page.getByRole("button", { name: "새 출처 만들기" }).click();
    const source = page.getByRole("group", { name: "새 출처" });
    await source.getByLabel("유형").selectOption({ label: "직접 확인" });
    await source.getByLabel("이름").fill("매장 방문");
    await source.getByRole("button", { name: "출처 만들기" }).click();
    await expect(page.getByLabel("출처 (가격 근거)").locator("option:checked")).toHaveText("직접 확인 · 매장 방문");
    await page.getByRole("button", { name: "입력 내용 확인" }).click();
    await expect(page.getByRole("region", { name: "이대로 저장할까요?" })).toContainText(FIRST);
    await page.getByRole("button", { name: "가격 저장" }).click();
    await expect(page.getByText("가격을 저장했어요.")).toBeVisible();
    await expect(page.getByRole("main")).toContainText(FIRST);
  });
  await test.step("소비자 화면에 입력한 가격이 보인다", () => expectConsumerPrice(browser, shop, FIRST));

  await test.step("가격을 정정한다", async () => {
    await page.getByRole("button", { name: "정정하기" }).click();
    const price = page.getByLabel("판매가", { exact: true });
    await expect(price).toHaveValue("4580");
    await price.fill("4280");
    await page.getByRole("button", { name: "정정 내용 확인" }).click();
    await expect(page.getByRole("region", { name: "이대로 정정할까요?" })).toContainText(FIXED);
    await page.getByRole("button", { name: "정정 저장" }).click();
    await expect(page.getByText("정정했어요. 이 기록이 새 현재 가격이에요.")).toBeVisible();
    const chain = page.getByRole("region", { name: /^정정 이력/ }).getByRole("listitem");
    await expect(chain).toHaveCount(2);
    await expect(chain.nth(0)).toContainText(new RegExp(`정정됨.*${FIRST}`));
    await expect(chain.nth(1)).toContainText(new RegExp(`현재.*${FIXED}`));
  });
  await test.step("소비자 화면에는 정정한 가격만 보인다", () => expectConsumerPrice(browser, shop, FIXED, FIRST));

  await test.step("가격을 철회한다", async () => {
    await page.getByRole("button", { name: "철회하기" }).click();
    await page.getByLabel("철회 사유").fill("시험 철회");
    await page.getByRole("button", { name: "철회 확인" }).click();
    await page.getByRole("group", { name: "이 가격을 철회할까요?" }).getByRole("button", { name: "철회", exact: true }).click();
    await expect(page.getByText("철회했어요.", { exact: true })).toBeVisible();
    await expect(page.getByRole("main")).toContainText("사유: 시험 철회");
    await expect(page.getByRole("button", { name: "정정하기" })).toHaveCount(0);
  });
  await test.step("소비자 화면과 가격 이력에서 사라진다", () => expectNoConsumerPrice(browser, shop));
});
