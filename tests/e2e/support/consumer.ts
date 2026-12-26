/** 소비자가 보는 상품 화면. */
import { expect, type Browser, type Page } from "@playwright/test";

import type { Shop } from "./shop.ts";
import { loadStack } from "./stack.ts";

type View = Pick<Shop, "region" | "product">;

/** 로그인하지 않은 새 방문자로 소비자 상품 화면을 본다. 화면이 전에 보던 탭을 기억하므로 볼 때마다 새로 연다. */
export async function asConsumer(browser: Browser, { region, product }: View, look: (page: Page) => Promise<void>) {
  const context = await browser.newContext({ baseURL: loadStack().webUrl });
  const page = await context.newPage();
  await page.goto(`/products/${product.id}?region=${region.code}`);
  await expect(page.getByRole("heading", { name: product.name, level: 1 })).toBeVisible();
  await look(page);
  await context.close();
}

/** 상품 화면과 가격 이력에 가격이 하나도 없다. hidden: 보이면 안 되는 가격 */
export const expectNoConsumerPrice = (browser: Browser, view: View, hidden: readonly string[]) =>
  asConsumer(browser, view, async (page) => {
    await expect(page.getByRole("tabpanel", { name: "가격 비교" }).getByText("아직 확인한 가격이 없어요")).toBeVisible();
    await page.getByRole("tab", { name: "가격 이력" }).click();
    await expect(page.getByRole("status").filter({ hasText: "가격 기록 0건" })).toBeAttached();
    for (const price of hidden) await expect(page.getByRole("main")).not.toContainText(price);
  });
