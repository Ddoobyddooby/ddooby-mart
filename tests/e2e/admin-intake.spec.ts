/** 수집 → 가리기 → 추출(mock) → 검수 → 공개가 소비자 화면까지 이어지는지, 사진이 관리자에게만 열리는지 본다. */
import type { APIRequestContext, Browser, Page } from "@playwright/test";

import { uniqueId } from "./support/admin.ts";
import { expect, test } from "./support/fixtures.ts";
import { linkStore, registerProduct, registerShop, type Shop } from "./support/shop.ts";
import { loadStack, sql } from "./support/stack.ts";

const stack = loadStack();
const BUCKET = "collection-images";
const VARIANTS = ["original", "display", "redacted"] as const;

/** mock 추출이 사진 순서대로 내는 값(1,000원 × 번호). 검수에서 고치기 전의 값이다 */
const EXTRACTED = ["1,000원", "2,000원"] as const;
const FIXED = "3,780원";
const REJECTED = "2,890원";

/** 가려야 할 곳의 색(자홍)과 남아야 할 곳의 색(초록). 가린 본에서 자홍이 0이고 초록이 남아야 한다 */
const HIDE = "#ff00ff";
const KEEP = "#00a000";
/** 가릴 곳의 위치(사진 크기에 대한 비율) */
const SECRET_AREA = { x: 0.2, y: 0.4, width: 0.6, height: 0.2 };

/** 테스트가 그린 영수증 모양의 PNG. 실제 영수증이 아니고, 부를 때마다 내용이 달라 중복 사진으로 거부되지 않는다. */
async function drawReceipt(browser: Browser, personal: boolean): Promise<{ name: string; mimeType: string; buffer: Buffer }> {
  const page = await browser.newPage({ viewport: { width: 600, height: 800 } });
  const percent = (value: number) => `${value * 100}%`;
  const area = `left:${percent(SECRET_AREA.x)};top:${percent(SECRET_AREA.y)};width:${percent(SECRET_AREA.width)};height:${percent(SECRET_AREA.height)}`;
  await page.setContent(`<body style="margin:0;height:100vh;position:relative;background:#fff;font:24px sans-serif">
    <p style="margin:0;padding:40px">시험용 합성 영수증 ${uniqueId()}</p>
    ${personal ? `<div style="position:absolute;${area};background:${HIDE}">시험 고객 000-0000-0000</div>` : ""}
    <div style="position:absolute;left:20%;top:75%;width:60%;height:10%;background:${KEEP}"></div>
  </body>`);
  const buffer = await page.screenshot();
  await page.close();
  return { name: "receipt.png", mimeType: "image/png", buffer };
}

/** 영수증 사진을 새 수집으로 올린다. 마치면 수집 상세 화면(올림 완료)에 있다. */
async function uploadReceipts(page: Page, { store, region }: Pick<Shop, "store" | "region">, files: Awaited<ReturnType<typeof drawReceipt>>[]): Promise<string> {
  await page.goto("/admin/collections/new");
  // 스크립트가 붙기 전의 클릭은 파일 선택 창을 열지 못한다. 열릴 때까지만 다시 누른다
  await expect(async () => {
    const [chooser] = await Promise.all([page.waitForEvent("filechooser", { timeout: 1_000 }), page.getByRole("button", { name: "사진 고르기" }).click({ timeout: 1_000 })]);
    await chooser.setFiles(files);
  }).toPass({ timeout: 15_000 });
  await expect(page.getByRole("list", { name: "고른 사진" }).getByRole("listitem")).toHaveCount(files.length);
  await page.getByRole("radio", { name: /^영수증/ }).check();
  await page.getByLabel("마트", { exact: true }).selectOption({ label: `${store.name} (${region.code})` });
  await page.getByRole("button", { name: `올리기 (${files.length}장)` }).click();
  await expect(page.getByText("모든 사진을 올렸어요.")).toBeVisible();
  const id = /\/admin\/collections\/([0-9a-f-]{36})/.exec(page.url())?.[1];
  if (!id) throw new Error("올린 수집의 주소를 읽지 못했습니다");
  return id;
}

const photo = (page: Page, position: number) => page.getByRole("list", { name: "사진", exact: true }).locator("> li").nth(position - 1);

/** 가릴 곳을 끌어 상자를 그리고 저장한다. */
async function redact(page: Page, position: number) {
  const item = photo(page, position);
  await item.getByRole("button", { name: "가리기", exact: true }).click();
  await expect(item.getByRole("button", { name: "가운데에 상자 추가" })).toBeEnabled(); // 사진이 다 떠야 그릴 수 있다
  const image = item.getByRole("img", { name: /가릴 곳을 끌어서 표시/ });
  await image.scrollIntoViewIfNeeded();
  const box = await image.boundingBox();
  if (!box) throw new Error("가릴 사진이 보이지 않습니다");
  const margin = 0.02; // 경계의 번진 색까지 덮는다
  const at = (x: number, y: number) => [box.x + box.width * x, box.y + box.height * y] as const;
  await page.mouse.move(...at(SECRET_AREA.x - margin, SECRET_AREA.y - margin));
  await page.mouse.down();
  await page.mouse.move(...at(SECRET_AREA.x + SECRET_AREA.width + margin, SECRET_AREA.y + SECRET_AREA.height + margin), { steps: 5 });
  await page.mouse.up();
  await expect(item.getByRole("list", { name: "가림 상자 목록" }).getByRole("listitem")).toHaveCount(1);
  await saveRedaction(page, position);
}

async function confirmNothingToHide(page: Page, position: number) {
  const item = photo(page, position);
  await item.getByRole("button", { name: "가리기", exact: true }).click();
  await item.getByRole("checkbox", { name: "이 사진에 가릴 정보가 없음을 확인했어요" }).check();
  await saveRedaction(page, position);
}

async function saveRedaction(page: Page, position: number) {
  const item = photo(page, position);
  await item.getByRole("button", { name: "저장하고 가린 본 보기" }).click();
  await expect(item.getByText(/^저장했어요\./)).toBeVisible();
  await expect(item.getByRole("img", { name: `${position}번 사진의 가린 본` })).toBeVisible();
  await item.getByRole("button", { name: "닫기" }).click();
}

const contentPath = (collectionId: string, imageId: string, variant: (typeof VARIANTS)[number]) => `/api/v1/admin/collections/${collectionId}/images/${imageId}/content?variant=${variant}`;

async function imageIds(page: Page, collectionId: string): Promise<string[]> {
  const response = await page.request.get(`/api/v1/admin/collections/${collectionId}`);
  expect(response.status()).toBe(200);
  return ((await response.json()) as { images: { id: string; position: number }[] }).images.sort((a, b) => a.position - b.position).map((image) => image.id);
}

/** 관리자 화면에서 받은 사진에 가릴 색과 남길 색의 점이 몇 개인지 센다. */
const countColors = (page: Page, path: string) =>
  page.evaluate(async (url) => {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`사진을 받지 못했습니다(${response.status})`);
    const bitmap = await createImageBitmap(await response.blob());
    const context = new OffscreenCanvas(bitmap.width, bitmap.height).getContext("2d")!;
    context.drawImage(bitmap, 0, 0);
    const { data } = context.getImageData(0, 0, bitmap.width, bitmap.height);
    const count = { hide: 0, keep: 0 };
    for (let i = 0; i < data.length; i += 4) {
      const [r, g, b] = [data[i]!, data[i + 1]!, data[i + 2]!];
      if (r > 150 && g < 100 && b > 150) count.hide++;
      if (r < 80 && g > 120 && b < 80) count.keep++;
    }
    return count;
  }, path);

/** 로그인하지 않은 새 방문자의 상품 화면에 가격이 하나도 없다. */
async function expectNoConsumerPrice(browser: Browser, { region }: Pick<Shop, "region">, product: Shop["product"]) {
  await asConsumer(browser, region, product, async (page) => {
    await expect(page.getByRole("tabpanel", { name: "가격 비교" }).getByText("아직 확인한 가격이 없어요")).toBeVisible();
    await page.getByRole("tab", { name: "가격 이력" }).click();
    await expect(page.getByRole("status").filter({ hasText: "가격 기록 0건" })).toBeAttached();
    for (const price of [...EXTRACTED, FIXED, REJECTED]) await expect(page.getByRole("main")).not.toContainText(price);
  });
}

async function asConsumer(browser: Browser, region: Shop["region"], product: Shop["product"], look: (page: Page) => Promise<void>) {
  const context = await browser.newContext({ baseURL: stack.webUrl });
  const page = await context.newPage();
  await page.goto(`/products/${product.id}?region=${region.code}`);
  await expect(page.getByRole("heading", { name: product.name, level: 1 })).toBeVisible();
  await look(page);
  await context.close();
}

/** 검수 표에서 품목을 펼쳐 판매가를 고치고 상품을 고른 뒤 적용한다. */
async function correctItem(page: Page, itemNo: number, price: string, product: Shop["product"]) {
  await page.getByRole("button", { name: `${itemNo}번 펼치기` }).click();
  const editor = page.getByRole("form", { name: `${itemNo}번 품목 수정` });
  await editor.getByLabel("상품명 원문").fill(product.name);
  await editor.getByLabel("용량").fill("900");
  await editor.getByLabel("단위").selectOption("mL");
  await editor.getByLabel("판매가(원)").fill(price);
  await editor.getByRole("button", { name: "상품 검색" }).click();
  const search = editor.getByRole("search", { name: "상품 검색" });
  await search.getByLabel("상품 검색어").fill(product.name);
  await search.getByRole("button", { name: "찾기" }).click();
  await search.getByRole("button", { name: new RegExp(`^${product.name} .*고르기$`) }).click();
  await editor.getByRole("button", { name: "수정 적용" }).click();
  await expect(page.getByText(`${itemNo}번 수정을 적용했어요.`)).toBeVisible();
  return editor;
}

/** 지금부터 한 시간 전의 한국 시각(datetime-local 형식) */
const anHourAgo = () => new Date(Date.now() + (9 - 1) * 3_600_000).toISOString().slice(0, 16);

test("올린 영수증을 가리고 검수해 공개하면 고친 값만 소비자에게 보인다", async ({ adminPage: page, browser }) => {
  test.setTimeout(150_000);
  const shop = await registerShop(page);
  const rejectedProduct = await registerProduct(page);
  await linkStore(page, shop);

  await test.step("영수증 두 장을 올린다", async () => {
    await uploadReceipts(page, shop, [await drawReceipt(browser, true), await drawReceipt(browser, false)]);
  });

  await test.step("가리기 전에는 추출이 시작되지 않는다", async () => {
    await expect(page.getByText("AI 전송 준비 0/2장")).toBeVisible();
    await page.getByRole("button", { name: "추출 시작" }).click();
    await expect(page.getByText(/^가림을 마치지 않은 영수증처럼/)).toBeVisible();
    await expect(page.getByText("올림 완료", { exact: true })).toBeVisible();
  });

  await test.step("한 장은 가리고 한 장은 가릴 것이 없다고 확인한다", async () => {
    await redact(page, 1);
    await expect(page.getByText("AI 전송 준비 1/2장")).toBeVisible();
    await confirmNothingToHide(page, 2);
    await expect(page.getByText("AI 전송 준비 2/2장")).toBeVisible();
  });

  await test.step("추출하면 읽은 값이 검수 대기로 들어온다", async () => {
    await page.getByRole("button", { name: "추출 시작" }).click();
    await expect(page.getByRole("heading", { name: "영수증 검수" })).toBeVisible();
    for (const price of EXTRACTED) await expect(page.getByRole("region", { name: "품목" })).toContainText(price);
    await expect(page.getByRole("img", { name: "1번 사진의 가린 본" })).toBeVisible();
  });

  await test.step("첫 품목은 값을 고치고, 둘째 품목은 값을 고친 뒤 반려한다", async () => {
    await correctItem(page, 1, "3,780", shop.product);
    const editor = await correctItem(page, 2, "2,890", rejectedProduct);
    await editor.getByRole("button", { name: "반려", exact: true }).click();
    await expect(page.getByText("2번을 반려했어요.")).toBeVisible();
    await expect(page.getByRole("checkbox", { name: /^2번 승인 선택/ })).toBeDisabled();
  });

  await test.step("승인만 해서는 소비자에게 보이지 않는다", async () => {
    await page.getByRole("checkbox", { name: /^1번 승인 선택/ }).check();
    await page.getByRole("button", { name: "승인", exact: true }).click();
    await expect(page.getByText("1개를 승인했어요. 아직 공개되지 않아요.")).toBeVisible();
    await expectNoConsumerPrice(browser, shop, shop.product);
  });

  await test.step("승인한 품목을 공개한다", async () => {
    await page.getByRole("button", { name: "승인 품목 1개 공개" }).click();
    const form = page.getByRole("form", { name: "1번 품목을 공개할까요?" });
    await form.getByLabel("관측 일시(한국 시각)").fill(anHourAgo());
    await form.getByRole("button", { name: "1개 공개", exact: true }).click();
    await expect(page.getByText("1개를 공개했어요.")).toBeVisible();
  });

  await test.step("소비자 화면에는 고친 값만 보인다", () =>
    asConsumer(browser, shop.region, shop.product, async (consumer) => {
      const row = consumer.getByRole("region", { name: "마트별 일반가" }).getByRole("listitem");
      await expect(row).toHaveCount(1);
      await expect(row).toContainText(shop.store.name);
      await expect(row).toContainText(FIXED);
      await expect(row).toContainText("출처 · 영수증");
      for (const price of [...EXTRACTED, REJECTED]) await expect(consumer.getByRole("main")).not.toContainText(price);
    }));
  await test.step("반려한 품목은 소비자에게 보이지 않는다", () => expectNoConsumerPrice(browser, shop, rejectedProduct));
});

test("원본과 가린 사진은 로그인하지 않은 사람에게 열리지 않는다", async ({ adminPage, shop, browser, request }) => {
  const collectionId = await uploadReceipts(adminPage, shop, [await drawReceipt(browser, true)]);
  await redact(adminPage, 1);
  const [imageId] = await imageIds(adminPage, collectionId);
  const paths = VARIANTS.map((variant) => contentPath(collectionId, imageId!, variant));

  await test.step("관리자에게는 열리고, 가린 본에는 가린 곳의 색이 남지 않는다", async () => {
    const [original, display, redacted] = [await countColors(adminPage, paths[0]!), await countColors(adminPage, paths[1]!), await countColors(adminPage, paths[2]!)];
    for (const shown of [original, display]) expect(shown.hide).toBeGreaterThan(10_000);
    expect(redacted.hide).toBe(0);
    expect(redacted.keep).toBeGreaterThan(10_000); // 전부 검게 칠한 것이 아니다
  });

  await test.step("웹과 API 주소는 로그인을 요구한다", async () => {
    for (const path of paths) {
      for (const origin of [stack.webUrl, stack.apiUrl]) {
        const response = await request.get(`${origin}${path}`);
        expect(response.status(), `${origin}${path}`).toBe(401);
        expect(((await response.json()) as { error: { code: string } }).error.code).toBe("UNAUTHORIZED");
      }
    }
  });

  await test.step("저장소 주소를 알아도 공개 키로 열거나 찾을 수 없다", () => expectStorageClosed(request, collectionId));
});

/** 저장 경로와 누구나 가질 수 있는 공개 키를 다 아는 사람도 저장소에서 사진을 받지 못한다. */
async function expectStorageClosed(request: APIRequestContext, collectionId: string) {
  const names = (await sql(stack.dbContainer, "select name from storage.objects where bucket_id = :'bucket' and position(:'id' in name) > 0 order by name;", { bucket: BUCKET, id: collectionId }))
    .split("\n")
    .filter(Boolean);
  expect(names).toHaveLength(VARIANTS.length);
  const storage = `${stack.supabaseUrl}/storage/v1/object`;
  const visitor = { apikey: stack.publishableKey };
  for (const name of names) {
    // 기준: 경로가 맞다. 서버 키로는 열린다
    expect((await request.get(`${storage}/${BUCKET}/${name}`, { headers: { apikey: stack.secretKey } })).status()).toBe(200);
    for (const [url, headers] of [
      [`${storage}/public/${BUCKET}/${name}`, {}],
      [`${storage}/${BUCKET}/${name}`, visitor],
      [`${storage}/authenticated/${BUCKET}/${name}`, visitor],
    ] as const) {
      expect((await request.get(url, { headers })).ok(), url).toBe(false);
    }
    expect((await request.post(`${storage}/sign/${BUCKET}/${name}`, { headers: visitor, data: { expiresIn: 60 } })).ok(), "서명 주소 발급").toBe(false);
  }
  const folder = names[0]!.slice(0, names[0]!.lastIndexOf("/"));
  const list = (key: string) => request.post(`${storage}/list/${BUCKET}`, { headers: { apikey: key }, data: { prefix: folder } });
  expect((await (await list(stack.secretKey)).json()) as unknown[]).not.toHaveLength(0);
  expect(await (await list(stack.publishableKey)).json()).toEqual([]);
}
