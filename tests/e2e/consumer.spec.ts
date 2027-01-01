/** 소비자 화면. 기대 금액은 support/market.ts의 가격표를 SPEC 6절 규칙으로 미리 계산한 값이다. */
import type { Page } from "@playwright/test";

import { uniqueId } from "./support/admin.ts";
import { expect, test } from "./support/fixtures.ts";
import type { Market } from "./support/market.ts";
import type { Shop } from "./support/shop.ts";

type Region = Shop["region"];
type Product = Shop["product"];

/** 휴대폰 크기에서는 일반가가 탭으로, 합계가 목록 위로 온다 */
const PHONE = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true };

const main = (page: Page) => page.getByRole("main");
const regular = (page: Page) => page.getByRole("region", { name: "마트별 일반가" }).getByRole("listitem");
const results = (page: Page) => page.getByRole("region", { name: "검색 결과" });
/** 마트별 합계의 줄. 제목이 비교한 마트 수에 따라 바뀐다 */
const totals = (page: Page, title: string) => page.getByRole("region", { name: title, exact: true }).getByRole("button");

async function openHome(page: Page, region: Region) {
  await page.goto(`/?region=${region.code}`);
  await expectHome(page, region);
}

/** 특가 안내는 브라우저가 조회한 뒤에 나온다. 보이면 스크립트가 붙어 입력이 사라지지 않는다. */
async function expectHome(page: Page, region: Region) {
  await expect(page.getByRole("link", { name: `지역 선택, 현재 ${region.name}` })).toBeVisible();
  await expect(page.getByText("오늘 등록된 특가가 없어요")).toBeVisible();
}

async function search(page: Page, text: string) {
  await page.getByRole("searchbox", { name: "상품 검색" }).fill(text);
  await page.getByRole("searchbox", { name: "상품 검색" }).press("Enter");
  await expect(page.getByRole("heading", { name: `‘${text}’ 검색 결과` })).toBeVisible();
}

/** 가격까지 읽은 상품 화면. 마트별 일반가의 줄이 순서까지 rows와 같아야 한다. */
async function expectProduct(page: Page, product: Product, rows: RegExp[]) {
  await expect(page.getByRole("heading", { name: product.name, level: 1 })).toBeVisible();
  await expect(regular(page)).toHaveText(rows);
}

async function openProduct(page: Page, region: Region, product: Product, rows: RegExp[]) {
  await page.goto(`/products/${product.id}?region=${region.code}`);
  await expectProduct(page, product, rows);
}

async function addToBasket(page: Page, kinds: number) {
  await page.getByRole("button", { name: "담기", exact: true }).click();
  await expect(page.getByText("1개 담았어요")).toBeVisible();
  await expect(page.getByRole("link", { name: `장바구니 ${kinds}종` })).toBeVisible();
}

async function changeRegion(page: Page, from: Region, to: Region) {
  await page.getByRole("link", { name: `지역 선택, 현재 ${from.name}` }).click();
  // 동그라미는 화면에 없고 이름이 적힌 칸을 누른다
  await page.getByRole("group", { name: "어디에서 장보세요?" }).getByText(to.name).click();
  await expect(page.getByRole("radio", { name: to.name })).toBeChecked();
  await page.getByRole("button", { name: "이 지역으로 보기" }).click();
  await expectHome(page, to);
}

async function expectNoFavorites(page: Page) {
  await expect(page.getByText("아직 저장한 상품이 없어요")).toBeVisible();
  await expect(page.getByText("아직 저장한 마트가 없어요")).toBeVisible();
}

/** 상품 화면의 한 줄: 마트 이름, 최저 표시, 금액. 최저 표시는 이름 바로 뒤에 붙는다 */
const priceRow = (store: Shop["store"], price: string, lowest = false) => new RegExp(`^${store.name}${lowest ? "최저" : ""}900mL ?${price}원`);
const milkRows = ({ ga, na, da }: Market) => [priceRow(da, "3,100", true), priceRow(ga, "4,280"), priceRow(na, "4,980")];
const soyRows = ({ ga, na }: Market) => [priceRow(na, "1,980", true), priceRow(ga, "2,580")];

test("상품 이름으로 찾아 상품 화면을 열고, 없는 상품은 결과 없음으로 안내한다", async ({ page, market }) => {
  const { region, milk, soy } = market;
  await openHome(page, region);
  await search(page, soy.name);
  await expect(results(page).getByRole("listitem")).toHaveCount(1);
  const row = results(page).getByRole("link", { name: soy.name });
  await expect(row).toContainText("1,980원부터");
  await expect(row).toContainText("마트 2곳");
  await expect(results(page)).not.toContainText(milk.name);
  await row.click();
  await expectProduct(page, soy, soyRows(market));

  await openHome(page, region);
  await search(page, `없는상품 ${uniqueId()}`);
  await expect(results(page).getByText("검색 결과가 없어요", { exact: true })).toBeVisible();
  await expect(results(page).getByRole("listitem")).toHaveCount(0);
});

test("두 마트의 가격을 싼 순서로 늘어놓고 가장 싼 마트와 최저·평균을 보인다", async ({ page, market }) => {
  await openProduct(page, market.region, market.soy, soyRows(market));
  // 평균 (2,580 + 1,980) ÷ 2
  await expect(main(page)).toContainText("최저 일반가1,980원평균 일반가2,280원");
  await expect(main(page)).toContainText("마트 2곳만 확인해 평균은 참고만 해 주세요.");
});

test.describe("휴대폰", () => {
  test.use(PHONE);

  test("수량을 바꾸면 마트별 총액과 가장 싼 마트가 바뀌고, 가격이 빠진 마트는 비교에서 뺀다", async ({ page, market }) => {
    const { region, ga, na, da, milk, soy } = market;
    await openProduct(page, region, milk, milkRows(market));
    await addToBasket(page, 1);
    await openProduct(page, region, soy, soyRows(market));
    await addToBasket(page, 2);
    await page.getByRole("link", { name: "장바구니 2종" }).click();

    const more = (product: Product) => page.getByRole("button", { name: `${product.name} 수량 늘리기` }).click();
    const both = totals(page, "2종 모두 비교 · 2곳");
    const partial = (sum: string) => new RegExp(`^${da.name}2종 중 1종 합계 ${sum}원 · 1종 가격 없음`);

    await test.step("우유 1 · 두유 1", async () => {
      // 가 4,280 + 2,580 = 6,860 · 나 4,980 + 1,980 = 6,960
      await expect(both).toHaveText([new RegExp(`^${ga.name}최저6,860원`), new RegExp(`^${na.name}6,960원\\+100원`), partial("3,100")]);
    });
    await test.step("우유 1 · 두유 3: 가장 싼 마트가 바뀐다", async () => {
      await more(soy);
      await more(soy);
      // 가 4,280 + 7,740 = 12,020 · 나 4,980 + 5,940 = 10,920
      await expect(both).toHaveText([new RegExp(`^${na.name}최저10,920원`), new RegExp(`^${ga.name}12,020원\\+1,100원`), partial("3,100")]);
    });
    const changed = async () => {
      // 가 8,560 + 5,160 = 13,720 · 나 9,960 + 3,960 = 13,920 · 다 6,200
      await expect(both).toHaveText([new RegExp(`^${ga.name}최저13,720원`), new RegExp(`^${na.name}13,920원\\+200원`), partial("6,200")]);
      await expect(main(page)).toContainText("2종 · 총 4개");
    };
    await test.step("우유 2 · 두유 2", async () => {
      await more(milk);
      await page.getByRole("button", { name: `${soy.name} 수량 줄이기` }).click();
      await changed();
    });
    await test.step("가격이 없는 상품은 0원이 아니라 가격 없음으로 보인다", async () => {
      await expect(page.getByRole("heading", { name: "일부 가격 없음 · 비교 제외" })).toBeVisible();
      await both.filter({ hasText: da.name }).click();
      const lines = page.getByRole("list", { name: `${da.name} 상품별 금액` }).getByRole("listitem");
      await expect(lines).toHaveText([`${milk.name} 900mL3,100원 × 2개6,200원`, `${soy.name} 900mL가격 없음`]);
    });
    await test.step("새로 고쳐도 담은 상품과 수량이 남는다", async () => {
      await page.reload();
      await changed();
    });
  });
});

test("관심 상품과 마트는 새로 고쳐도 남고 가격 순서를 바꾸지 않으며, 해제하면 사라진다", async ({ page, market }) => {
  const { region, na, milk } = market;
  const products = page.getByRole("list", { name: "관심 상품" }).getByRole("listitem");
  const stores = page.getByRole("list", { name: "관심 마트" }).getByRole("listitem");

  await test.step("상품과 마트를 저장한다", async () => {
    await openProduct(page, region, milk, milkRows(market));
    const heart = page.getByRole("button", { name: "관심 상품", exact: true });
    await expect(heart).toHaveAttribute("aria-pressed", "false");
    await heart.click();
    await expect(page.getByText("관심 상품에 저장했어요")).toBeVisible();
    await regular(page).getByRole("link", { name: na.name }).click();
    await expect(page.getByRole("heading", { name: na.name, level: 1 })).toBeVisible();
    await page.getByRole("button", { name: "관심 마트", exact: true }).click();
    await expect(page.getByText("관심 마트에 저장했어요")).toBeVisible();
  });
  await test.step("관심 목록에 새로 조회한 가격과 함께 보이고, 새로 고쳐도 남는다", async () => {
    await page.getByRole("link", { name: "관심 목록 보기" }).click();
    for (const reload of [false, true]) {
      if (reload) await page.reload();
      await expect(products).toHaveCount(1);
      await expect(products).toContainText(milk.name);
      await expect(products).toContainText("3,100원부터");
      await expect(stores).toHaveCount(1);
      await expect(stores).toContainText(na.name);
    }
  });
  await test.step("관심 마트여도 가격 순서와 최저 표시는 그대로다", async () => {
    const [da, ga] = milkRows(market);
    await openProduct(page, region, milk, [da!, ga!, new RegExp(`^${na.name} 관심 마트 900mL ?4,980원`)]);
    await expect(page.getByRole("button", { name: "관심 상품", exact: true })).toHaveAttribute("aria-pressed", "true");
  });
  await test.step("해제하면 사라지고, 새로 고쳐도 돌아오지 않는다", async () => {
    const address = `/favorites?region=${region.code}`;
    await page.goto(address);
    // 누른 화면에서는 저장이 끝나기 전에 사라진다. 다른 탭은 저장이 끝나야 바뀌므로 그 뒤에 새로 고친다
    const otherTab = await page.context().newPage();
    await otherTab.goto(address);
    await expect(otherTab.getByRole("list", { name: "관심 상품" })).toBeVisible();
    await expect(otherTab.getByRole("list", { name: "관심 마트" })).toBeVisible();
    await page.getByRole("button", { name: `${milk.name} 관심 상품` }).click();
    await page.getByRole("button", { name: `${na.name} 관심 마트` }).click();
    await expectNoFavorites(page);
    await expectNoFavorites(otherTab);
    await page.reload();
    await expectNoFavorites(page);
  });
});

test("지역을 바꾸면 그 지역의 마트와 가격만 보인다", async ({ page, market }) => {
  const { region, ga, na, da, milk, soy, other } = market;
  await openProduct(page, region, milk, milkRows(market));
  await addToBasket(page, 1);
  await changeRegion(page, region, other.region);

  await test.step("검색과 상품 화면", async () => {
    await search(page, soy.name);
    await expect(results(page).getByRole("link", { name: soy.name })).toContainText("최근 가격 없음");
    await search(page, milk.name);
    const row = results(page).getByRole("link", { name: milk.name });
    await expect(row).toContainText("1,000원");
    await expect(row).toContainText("마트 1곳");
    await row.click();
    await expectProduct(page, milk, [priceRow(other.store, "1,000")]);
    for (const store of [ga, na, da]) await expect(main(page)).not.toContainText(store.name);
  });
  await test.step("장바구니의 상품은 그대로고 합계는 지역을 따라간다", async () => {
    await page.getByRole("link", { name: "장바구니 1종" }).click();
    await expect(totals(page, "전체 가격 확인 · 1곳")).toHaveText([new RegExp(`^${other.store.name}1,000원`)]);
    await changeRegion(page, other.region, region);
    await page.getByRole("link", { name: "장바구니 1종" }).click();
    await expect(totals(page, "1종 비교 · 3곳")).toHaveText([
      new RegExp(`^${da.name}최저3,100원`),
      new RegExp(`^${ga.name}4,280원\\+1,180원`),
      new RegExp(`^${na.name}4,980원\\+1,880원`),
    ]);
  });
});
