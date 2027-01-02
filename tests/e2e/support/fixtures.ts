/** 로그인한 관리자와 기초 자료. 파일(worker)마다 한 번 만들어 여러 테스트가 함께 쓴다. */
import { test as base, type BrowserContext, type Page } from "@playwright/test";

import { createAdmin, enroll, type Admin } from "./admin.ts";
import { registerDeals, type Deals } from "./deals.ts";
import { registerMarket, type Market } from "./market.ts";
import { registerShop, type Shop } from "./shop.ts";
import { loadStack } from "./stack.ts";

type WorkerFixtures = {
  signedIn: { admin: Admin; context: BrowserContext };
  /** 지역·마트·상품이 연결된 기초 자료. 가격은 없다 */
  shop: Shop;
  /** 마트 여러 곳에 가격까지 넣은 소비자 화면용 자료. 읽기만 한다 */
  market: Market;
  /** 행사·조건부·지난 가격이 섞인 소비자 화면용 자료. 읽기만 한다 */
  deals: Deals;
};
type TestFixtures = {
  /** 2단계 로그인까지 마친 관리자의 새 탭. 로그아웃하면 같은 관리자를 쓰는 다른 테스트가 깨진다 */
  adminPage: Page;
};

export const test = base.extend<TestFixtures, WorkerFixtures>({
  signedIn: [
    async ({ browser }, use) => {
      const context = await browser.newContext({ baseURL: loadStack().webUrl });
      const page = await context.newPage();
      const admin = await enroll(page, await createAdmin());
      await page.close();
      await use({ admin, context });
      await context.close();
    },
    { scope: "worker", timeout: 60_000 },
  ],
  shop: [
    async ({ signedIn }, use) => {
      const page = await signedIn.context.newPage();
      const shop = await registerShop(page);
      await page.close();
      await use(shop);
    },
    { scope: "worker", timeout: 90_000 },
  ],
  market: [
    async ({ signedIn }, use) => {
      const page = await signedIn.context.newPage();
      const market = await registerMarket(page);
      await page.close();
      await use(market);
    },
    { scope: "worker", timeout: 150_000 },
  ],
  deals: [
    async ({ signedIn }, use) => {
      const page = await signedIn.context.newPage();
      const deals = await registerDeals(page);
      await page.close();
      await use(deals);
    },
    { scope: "worker", timeout: 150_000 },
  ],
  adminPage: async ({ signedIn }, use) => {
    const page = await signedIn.context.newPage();
    await use(page);
    await page.close();
  },
});

export { expect } from "@playwright/test";
