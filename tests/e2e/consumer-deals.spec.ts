/** 소비자 화면의 할인, 가격 체크, 바코드, 오프라인. 기대 금액은 support/deals.ts의 가격표를 SPEC 6절 규칙으로 미리 계산한 값이다. */
import type { Page } from "@playwright/test";

import type { Deals } from "./support/deals.ts";
import { expect, test } from "./support/fixtures.ts";
import type { Shop } from "./support/shop.ts";

const PHONE = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true };
const HOUR_MS = 60 * 60 * 1000;

const main = (page: Page) => page.getByRole("main");
const rowsIn = (page: Page, section: string) => page.getByRole("region", { name: section, exact: true }).getByRole("listitem");
const title = (page: Page, name: string) => page.getByRole("heading", { name, level: 1 });
const priceRow = (store: Shop["store"], price: string, lowest = false) => new RegExp(`^${store.name}${lowest ? "최저" : ""}900mL ?${price}원`);
/** "12.23–01.04". 해가 바뀌면 연도가 붙는다 */
const periodOf = ({ period: { from, until } }: Deals["sale"]) =>
  new RegExp(`${from.slice(5).replace("-", "\\.")}–(\\d{4}\\.)?${until.slice(5).replace("-", "\\.")}`);

const open = (page: Page, { region }: Deals, path: string) => page.goto(`${path}?region=${region.code}`);

/** 일반가는 최근 7일 안에 확인한 두 마트만 비교한다. 줄이 보이면 스크립트가 붙었다. */
async function expectMilk(page: Page, { ga, na, milk }: Deals) {
  await expect(title(page, milk.name)).toBeVisible();
  await expect(rowsIn(page, "마트별 일반가")).toHaveText([priceRow(na, "3,980", true), priceRow(ga, "4,280")]);
}

test("할인 목록은 진행 중인 것만 조건과 함께 끝나는 순서로 보이고, 행사 상세로 이어진다", async ({ page, deals }) => {
  const { ga, na, da, milk, membership, sale, ended } = deals;
  const rows = main(page).getByRole("listitem");
  const pick = (name: string) => page.getByRole("group", { name: "마트 선택" }).getByRole("button", { name, exact: true }).click();
  const saleRow = new RegExp(`${milk.name}.*2,480원.*누구나.*${ga.name}`);
  const memberRow = new RegExp(`${milk.name}.*1,500원.*회원 전용.*조건 · ${membership}.*${na.name}`);
  const multiRow = new RegExp(`${milk.name}.*2,900원.*1\\+1.*조건 · 1개 값.*${na.name}`);

  await test.step("끝난 행사와 일반가는 나오지 않는다", async () => {
    await open(page, deals, "/events");
    await expect(rows).toHaveText([saleRow, memberRow, multiRow]);
    await expect(main(page)).not.toContainText(ended.title);
  });
  await test.step("마트를 고르면 그 마트의 할인만 보인다", async () => {
    await pick(na.name);
    await expect(rows).toHaveText([memberRow, multiRow]);
    await pick(da.name);
    await expect(main(page).getByText("이 마트에 진행 중인 할인이 없어요").last()).toBeVisible();
    await expect(rows).toHaveCount(0);
    await pick("전체");
    await expect(rows).toHaveCount(3);
  });
  await test.step("행사 상세는 그 행사의 기간, 마트, 상품만 보인다", async () => {
    await page.getByRole("link", { name: new RegExp(`^‘${sale.title} ?’ 행사 상품 모두 보기$`) }).click();
    await expect(title(page, sale.title)).toBeVisible();
    await expect(main(page).getByText(/^행사 기간 /).first()).toHaveText(periodOf(sale));
    await expect(main(page).getByRole("link", { name: ga.name, exact: true })).toBeVisible();
    await expect(rows).toHaveText([saleRow]);
  });
  await test.step("끝난 행사는 주소로 열어도 볼 수 없다", async () => {
    await open(page, deals, `/events/${ended.id}`);
    await expect(title(page, "끝났거나 볼 수 없는 행사예요")).toBeVisible();
    await expect(page.locator("body")).not.toContainText(ended.title);
  });
});

test("행사가와 조건부 가격은 일반가의 최저·평균에 섞이지 않고, 장바구니는 조건 없는 행사가만 쓴다", async ({ page, deals }) => {
  const { ga, na, da, milk, membership, ended } = deals;
  await test.step("상품 화면", async () => {
    await open(page, deals, `/products/${milk.id}`);
    await expectMilk(page, deals);
    // 평균 (4,280 + 3,980) ÷ 2
    await expect(main(page)).toContainText("최저 일반가3,980원평균 일반가4,130원");
    await expect(rowsIn(page, "행사가")).toHaveText([new RegExp(`^${ga.name}900mL ?2,480원.*누구나`)]);
    await expect(rowsIn(page, "조건부 가격")).toHaveText([
      new RegExp(`^${na.name}900mL ?1,500원.*회원 전용.*${membership}`),
      new RegExp(`^${na.name}900mL ?2,900원.*1\\+1.*1개 값`),
    ]);
  });
  await test.step("7일이 지난 일반가는 재확인 필요로 따로 보이고, 끝난 행사가는 없다", async () => {
    await expect(rowsIn(page, "지난 가격 · 재확인 필요")).toHaveText([priceRow(da, "1,000")]);
    await expect(main(page)).toContainText("확인한 지 7일이 지나 비교에 넣지 않았어요.");
    await expect(main(page)).not.toContainText(/(^|[^,\d])900원/);
    await expect(main(page)).not.toContainText(ended.title);
  });
  await test.step("장바구니 합계", async () => {
    await page.getByRole("button", { name: "담기", exact: true }).click();
    await expect(page.getByText("1개 담았어요")).toBeVisible();
    await page.getByRole("link", { name: "장바구니 1종" }).click();
    const stores = page.getByRole("region", { name: "1종 비교 · 2곳", exact: true }).getByRole("button");
    // 나 3,980 − 가 2,480 = 1,500
    await expect(stores).toHaveText([new RegExp(`^${ga.name}최저2,480원`), new RegExp(`^${na.name}3,980원\\+1,500원.*회원가.*제외`), new RegExp(`^${da.name}1종 지금 가격 없음`)]);
    const lines = (store: Shop["store"]) => page.getByRole("list", { name: `${store.name} 상품별 금액` }).getByRole("listitem");
    await stores.filter({ hasText: ga.name }).click();
    await expect(lines(ga)).toContainText("행사2,480원 × 1개");
    await stores.filter({ hasText: na.name }).click();
    await expect(lines(na)).toContainText("3,980원 × 1개");
    await expect(lines(na)).toContainText(`회원가 1,500원 · 합계에 넣지 않음 · ${membership}`);
    await expect(lines(na)).toContainText("1+1 2,900원 · 합계에 넣지 않음 · 1개 값");
    await stores.filter({ hasText: da.name }).click();
    await expect(lines(da)).toContainText("일 전 가격 1,000원 · 재확인 필요");
  });
});

test("바코드 숫자와 카테고리로 상품을 찾는다", async ({ page, deals }) => {
  const { milk, juice, barcode } = deals;
  const found = page.getByRole("region", { name: /검색 결과$|^우유$|^음료$/ }).getByRole("listitem");
  const box = page.getByRole("searchbox", { name: "상품 검색" });
  const search = async (text: string) => {
    await box.fill(text);
    await box.press("Enter");
    await expect(page.getByRole("heading", { name: `‘${text}’ 검색 결과` })).toBeVisible();
  };

  await test.step("카테고리", async () => {
    await open(page, deals, "/");
    await expect(main(page)).toContainText("2,480원"); // 브라우저가 읽은 특가가 보이면 스크립트가 붙었다
    await page.getByRole("region", { name: "카테고리" }).getByRole("link", { name: "우유", exact: true }).click();
    await expect(found.filter({ hasText: milk.name })).toContainText("3,980원부터");
    await expect(found.filter({ hasText: juice.name })).toHaveCount(0);
    await page.getByLabel("카테고리 선택").selectOption({ label: "음료" });
    await expect(found.filter({ hasText: juice.name })).toContainText("최근 가격 없음");
    await expect(found.filter({ hasText: milk.name })).toHaveCount(0);
  });
  await test.step("바코드: 12자리, 하이픈, 앞에 0을 붙인 13자리, 줄여 쓴 8자리(UPC-E)", async () => {
    await page.getByRole("button", { name: "조건 지우기" }).click();
    await expect(page.getByRole("heading", { name: "전체 상품" })).toBeVisible(); // 검색은 화면에 보이는 카테고리를 유지한다
    const { upcA, upcE } = barcode;
    for (const code of [upcA, `${upcA.slice(0, 6)}-${upcA.slice(6)}`, `0${upcA}`, upcE]) {
      await search(code);
      await expect(found).toHaveText([new RegExp(`^${milk.name}.*3,980원부터`)]);
    }
  });
  await test.step("체크 숫자가 틀리면 번호를 다시 보라고 안내한다", async () => {
    const wrong = barcode.upcA.slice(0, 11) + ((Number(barcode.upcA[11]) + 1) % 10);
    await search(wrong);
    await expect(main(page).getByText("바코드 번호가 맞지 않아요", { exact: true })).toBeVisible();
    await expect(found).toHaveCount(0);
  });
});

test.describe("휴대폰", () => {
  test.use(PHONE);

  test("가격 체크는 입력한 가격을 최근 일반가와만 견주고, 할인은 참고로만 보인다", async ({ page, deals }) => {
    const { ga, na, milk } = deals;
    await open(page, deals, `/products/${milk.id}`);
    await expectMilk(page, deals);
    await page.getByRole("link", { name: "가격 체크" }).first().click();
    const amount = page.getByLabel("가격표 금액");

    // 비교 대상은 3,980원과 4,280원, 평균 4,130원이다
    const cases = [
      // 지난 일반가 1,000원이나 회원가 1,500원이 섞이면 최저가보다 싸지 않다. 2,130 ÷ 4,130
      { input: "2000", verdict: "최저가보다 싸요", lowest: "1,980원 싸요", average: "51.6% 싸요" },
      { input: "3980", verdict: "최저가와 같아요", lowest: "같아요", average: "3.6% 싸요" },
      // 30 ÷ 4,130
      { input: "4100", verdict: "평균보다 싸요", lowest: "120원 비싸요", average: "0.7% 싸요" },
      { input: "5000", verdict: "최고가보다 비싸요", lowest: "1,020원 비싸요", average: "21.1% 비싸요" },
    ];
    for (const [n, { input, verdict, lowest, average }] of cases.entries()) {
      await test.step(`${input}원 → ${verdict}`, async () => {
        if (n > 0) await page.getByRole("button", { name: "가격 수정" }).click();
        await amount.fill(input);
        await page.getByRole("button", { name: "가격 비교하기" }).click();
        await expect(page.getByRole("region", { name: verdict, exact: true })).toHaveText(
          `확인된 마트 2곳 기준${verdict}마트 2곳뿐이라 참고만 해 주세요.최저가 3,980원${lowest}평균 4,130원${average}`,
        );
      });
    }
    await expect(rowsIn(page, "마트별 일반가")).toHaveText([new RegExp(`^${na.name}.*3,980원$`), new RegExp(`^${ga.name}.*4,280원$`)]);
    await expect(page.getByRole("region", { name: "참고 행사" })).toContainText("행사·조건부 가격은 비교에서 제외했어요.");
    await expect(rowsIn(page, "참고 행사")).toHaveText([/2,480원누구나/, /1,500원회원 전용/, /2,900원1\+1/]);
  });

  test("인터넷이 끊기면 저장한 가격을 확인한 시각과 함께 보이고, 끝난 행사는 빼며, 다시 연결되면 지금 가격을 연다", async ({ page, context, deals }) => {
    const { region, ga, na, da, milk } = deals;
    const openedAt = Date.now();
    await test.step("온라인에서 본다", async () => {
      await open(page, deals, `/products/${milk.id}`);
      await expectMilk(page, deals);
      await page.evaluate(() => navigator.serviceWorker.ready.then(() => undefined)); // 오프라인 화면을 내려받은 뒤
      // 가격을 저장하는 일은 화면에 드러나지 않는다. 저장한 목록에 보일 때까지 기다린다
      const saved = await context.newPage();
      await expect(async () => {
        await saved.goto("/offline");
        await expect(saved.getByRole("link", { name: milk.name })).toBeVisible({ timeout: 2_000 });
      }).toPass({ timeout: 15_000 });
      await saved.close();
    });
    const savedBy = Date.now();
    const regular = rowsIn(page, "마트별 일반가");
    const kept = [priceRow(na, "3,980"), priceRow(ga, "4,280")];
    /** 끊긴 채 hours시간 뒤에 다시 연다 */
    const reopenAfter = async (hours: number) => {
      await page.clock.setSystemTime(Date.now() + hours * HOUR_MS);
      await page.reload();
      await expect(page.getByRole("status").filter({ hasText: "인터넷에 연결할 수 없어요" })).toBeVisible();
    };

    await context.setOffline(true);
    await test.step("3시간 뒤: 확인한 시각은 지금이 아니라 온라인에서 본 때다", async () => {
      await reopenAfter(3);
      await expect(title(page, milk.name)).toBeVisible();
      await expect(regular).toHaveText(kept);
      await expect(rowsIn(page, "행사·조건부 가격").first()).toHaveText(new RegExp(`^${ga.name}900mL ?2,480원`));
      await expect(rowsIn(page, "지난 가격 · 재확인 필요")).toHaveText([priceRow(da, "1,000")]);
      await expect(main(page)).toContainText(`마지막 확인 · ${region.name}`);
      const shown = /(\d+)년 (\d+)월 (\d+)일 (\d+):(\d+)/.exec(await main(page).innerText())!.slice(1).map(Number);
      const checkedAt = Date.UTC(shown[0]!, shown[1]! - 1, shown[2]!, shown[3]! - 9, shown[4]!);
      expect(checkedAt).toBeGreaterThan(openedAt - 60_000); // 화면은 분까지만 보인다
      expect(checkedAt).toBeLessThanOrEqual(savedBy);
    });
    await test.step("4일 뒤: 그사이 끝난 행사는 빼고 일반가는 남긴다", async () => {
      await reopenAfter(4 * 24);
      await expect(regular).toHaveText(kept);
      await expect(main(page)).toContainText("표시 기한이 지난 할인은 뺐어요.");
      await expect(main(page)).not.toContainText("2,480원");
    });
    await test.step("8일 뒤: 저장한 지 7일이 지난 가격은 보이지 않는다", async () => {
      await reopenAfter(8 * 24);
      await expect(main(page)).toContainText("저장한 가격이 없어요");
      await expect(main(page)).not.toContainText("3,980원");
    });
    await test.step("다시 연결되면 보려던 상품의 지금 가격을 연다", async () => {
      await page.clock.setSystemTime(Date.now());
      await context.setOffline(false);
      await expect(page.getByRole("status").filter({ hasText: "인터넷에 다시 연결됐어요" })).toBeVisible();
      await page.getByRole("button", { name: "보려던 화면 열기" }).click();
      await expectMilk(page, deals);
      await expect(main(page)).toContainText("최저 일반가3,980원");
    });
  });
});

test.describe("스크립트가 실행되지 않을 때", () => {
  const notice = (page: Page) => page.getByText("화면을 다 불러오지 못했어요");

  test("JavaScript를 끄면 기다리지 않고 바로 이유를 안내한다", async ({ browser, deals }) => {
    // test.use로 끄면 자료를 만드는 관리자 화면까지 꺼진다
    const context = await browser.newContext({ javaScriptEnabled: false });
    const page = await context.newPage();
    for (const path of ["/", `/products/${deals.milk.id}`, "/events"]) {
      await open(page, deals, path);
      await expect(notice(page)).toBeVisible({ timeout: 3_000 }); // 스크립트를 기다리는 시간(10초)보다 짧다
      await expect(page.getByText("JavaScript를 켠 뒤 새로 고쳐 주세요.")).toBeVisible();
    }
    await context.close();
  });

  test("스크립트 파일을 받지 못하면 잠시 뒤 안내하고, 받으면 안내가 없다", async ({ page, deals }) => {
    const scripts = /\/_next\/static\/.*\.js/;
    await page.route(scripts, (route) => route.abort());
    await open(page, deals, "/events");
    await expect(notice(page)).toBeAttached();
    await expect(notice(page)).toBeHidden(); // 느린 연결에서 미리 보이지 않는다
    await expect(notice(page)).toBeVisible({ timeout: 15_000 });
    await page.unroute(scripts);
    await page.reload();
    await expect(main(page).getByRole("listitem")).toHaveCount(3);
    await expect(notice(page)).toHaveCount(0);
  });
});
