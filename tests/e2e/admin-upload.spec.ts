/** 수집 사진을 올리다 끊기거나 화면을 떠나도 이어서 끝낼 수 있는지, 못 올릴 파일과 취소한 수집을 어떻게 다루는지 본다. */
import { createHash } from "node:crypto";
import { writeFileSync } from "node:fs";
import { join } from "node:path";

import type { Browser, Page, Route } from "@playwright/test";

import { uniqueId } from "./support/admin.ts";
import { expect, test } from "./support/fixtures.ts";
import { registerRegion, registerStore } from "./support/shop.ts";
import { loadStack, sql } from "./support/stack.ts";

const stack = loadStack();
const MAX_FILE_BYTES = 15 * 1024 * 1024;
const DONE = "확인 완료";
const PICK_OTHER = "다른 사진 고르기";

/** 고를 파일의 경로와 내용. 형식은 브라우저가 확장자로 정한다 */
type Photo = { path: string; buffer: Buffer };
type CollectionType = "전단지" | "영수증" | "가격표";
type Collection = { id: string; store_name: string; status: string; images: { id: string; position: number; sha256: string | null }[] };

/** 사진을 파일로 만든다. 내용을 그대로 넘기면 큰 사진을 브라우저로 옮기는 데 오래 걸린다. 폴더는 실행이 끝나면 지워진다. */
function savePhoto(name: string, buffer: Buffer): Photo {
  const path = join(stack.runDir, `${uniqueId()}-${name}`);
  writeFileSync(path, buffer);
  return { path, buffer };
}

/** 테스트가 그린 PNG. 부를 때마다 내용이 달라 중복 사진으로 거부되지 않는다. */
async function drawPhotos(browser: Browser, count: number): Promise<Photo[]> {
  const page = await browser.newPage({ viewport: { width: 400, height: 300 } });
  const photos: Photo[] = [];
  for (let i = 1; i <= count; i++) {
    await page.setContent(`<body style="font:24px sans-serif">시험용 합성 사진 ${i} ${uniqueId()}</body>`);
    photos.push(savePhoto(`photo-${i}.png`, await page.screenshot()));
  }
  await page.close();
  return photos;
}

const sha256 = ({ buffer }: Photo) => createHash("sha256").update(buffer).digest("hex");

/** 새 수집 화면에서 새 마트와 유형을 정하고 사진을 고른다. 올리기는 누르지 않는다. */
async function prepare(page: Page, type: CollectionType, photos: Photo[]) {
  const region = await registerRegion(page);
  const store = await registerStore(page, region);
  await page.goto("/admin/collections/new");
  // 스크립트가 붙기 전의 클릭은 파일 선택 창을 열지 못한다. 열릴 때까지만 다시 누른다
  await expect(async () => {
    const [chooser] = await Promise.all([page.waitForEvent("filechooser", { timeout: 1_000 }), page.getByRole("button", { name: "사진 고르기" }).click({ timeout: 1_000 })]);
    await chooser.setFiles(photos.map((photo) => photo.path));
  }).toPass({ timeout: 15_000 });
  await expect(page.getByRole("list", { name: "고른 사진" }).getByRole("listitem")).toHaveCount(photos.length);
  await page.getByRole("radio", { name: new RegExp(`^${type}`) }).check();
  await page.getByLabel("마트", { exact: true }).selectOption({ label: `${store.name} (${region.code})` });
  return store;
}

const submit = (page: Page, count: number) => page.getByRole("button", { name: `올리기 (${count}장)` }).click();
const slot = (page: Page, position: number) => page.getByRole("list", { name: "사진별 상태" }).locator("> li").nth(position - 1);
const summary = (page: Page, text: string) => expect(page.getByText(text, { exact: true })).toBeVisible();

async function pickFor(page: Page, position: number, button: "사진 고르기" | typeof PICK_OTHER, photo: Photo) {
  const [chooser] = await Promise.all([page.waitForEvent("filechooser"), slot(page, position).getByRole("button", { name: button }).click()]);
  await chooser.setFiles(photo.path);
}

async function collectionId(page: Page): Promise<string> {
  await expect(page).toHaveURL(/\/admin\/collections\/[0-9a-f-]{36}/);
  return /\/admin\/collections\/([0-9a-f-]{36})/.exec(page.url())![1]!;
}

async function readCollection(page: Page, id: string): Promise<Collection> {
  const response = await page.request.get(`/api/v1/admin/collections/${id}`);
  expect(response.status()).toBe(200);
  const collection = (await response.json()) as Collection;
  return { ...collection, images: collection.images.sort((a, b) => a.position - b.position) };
}

/** 이 마트로 만들어진 수집. 마트를 테스트마다 새로 만들어 다른 수집이 섞이지 않는다. */
async function collectionsOf(page: Page, store: { name: string }): Promise<Collection[]> {
  const response = await page.request.get("/api/v1/admin/collections");
  expect(response.status()).toBe(200);
  return ((await response.json()) as { items: Collection[] }).items.filter((item) => item.store_name === store.name);
}

/** 저장소에 있는 이 수집의 파일을 종류(originals·display)별로 센다. */
async function storedFiles(id: string) {
  const names = (await sql(stack.dbContainer, "select name from storage.objects where bucket_id = 'collection-images' and position(:'id' in name) > 0;", { id })).split("\n").filter(Boolean);
  const count = (folder: string) => names.filter((name) => name.startsWith(`${folder}/`)).length;
  return { all: names.length, originals: count("originals"), display: count("display") };
}

/** 서버에 고른 사진이 고른 순서대로 한 번씩만 있다. */
async function expectStored(page: Page, id: string, photos: Photo[]) {
  const collection = await readCollection(page, id);
  expect(collection.status).toBe("UPLOADED");
  expect(collection.images.map((image) => image.sha256)).toEqual(photos.map(sha256));
  expect(await storedFiles(id)).toEqual({ all: photos.length * 2, originals: photos.length, display: photos.length });
}

const PUT = /\/storage\/v1\/object\/upload\/sign\/collection-images\/originals\/([0-9a-f-]{36})\/([0-9a-f-]{36})\//;
const VERIFY = /\/api\/v1\/admin\/collections\/([0-9a-f-]{36})\/images\/([0-9a-f-]{36})\/verify$/;

/**
 * 사진 하나의 올리기(put)나 확인(verify) 요청을 골라 붙잡는다. 붙잡지 않은 요청은 그대로 서버에 간다.
 * 언제 끊기는지를 속도에 맡기지 않고 정하려고 쓴다.
 */
async function watchUploads(page: Page) {
  const holds = new Map<string, (route: Route) => void>();
  const images = new Map<string, number>();
  const uploaded: number[] = [];

  const handle = (step: "put" | "verify", pattern: RegExp) =>
    page.route(pattern, async (route) => {
      const [, collection, image] = pattern.exec(route.request().url())!;
      if (!images.has(image!)) for (const { id, position } of (await readCollection(page, collection!)).images) images.set(id, position);
      const key = `${step}:${images.get(image!)}`;
      const caught = holds.get(key);
      holds.delete(key);
      if (caught) caught(route);
      else await route.continue();
    });
  await handle("put", PUT);
  await handle("verify", VERIFY);
  page.on("response", (response) => {
    const image = PUT.exec(response.url())?.[2];
    if (image && response.request().method() === "PUT" && response.ok()) uploaded.push(images.get(image)!);
  });

  return {
    /** 다음 요청 하나를 붙잡는다. 요청이 오면 풀리는 약속을 준다 */
    hold: (step: "put" | "verify", position: number) => new Promise<Route>((caught) => holds.set(`${step}:${position}`, caught)),
    /** 저장소가 받은 사진 번호 */
    uploaded: () => [...uploaded].sort(),
  };
}

/** 가림이 필수가 아닌 유형은 올린 뒤 바로 추출해 검수 화면까지 간다. */
async function extract(page: Page, type: "전단지" | "가격표", count: number) {
  await expect(page.getByText(`AI 전송 준비 ${count}/${count}장`)).toBeVisible();
  await page.getByRole("button", { name: "추출 시작" }).click();
  await expect(page.getByRole("heading", { name: `${type} 검수` })).toBeVisible();
  await expect(page.getByRole("region", { name: "품목" })).toContainText("1,000원");
}

test("전단지를 올리다 망이 끊기면 장마다 상태가 보이고, 다시 하면 중복 없이 끝난다", async ({ adminPage: page, browser }) => {
  const photos = await drawPhotos(browser, 4);
  await prepare(page, "전단지", photos);
  const uploads = await watchUploads(page);
  const [secondPut, thirdVerify] = [uploads.hold("put", 2), uploads.hold("verify", 3)];
  await submit(page, 4);
  const id = await collectionId(page);

  await test.step("1번은 끝났고, 2번은 올리는 중에, 3번은 올린 뒤 확인 중에, 4번은 시작 전에 끊긴다", async () => {
    await expect(slot(page, 1)).toContainText(DONE);
    const caught = await Promise.all([secondPut, thirdVerify]);
    await page.context().setOffline(true);
    for (const route of caught) await route.abort("internetdisconnected");
    await expect(slot(page, 1)).toContainText(DONE);
    await expect(slot(page, 2)).toContainText("올리지 못했어요. 연결을 확인하고 다시 시도해 주세요.");
    await expect(slot(page, 3)).toContainText("올렸지만 확인하지 못했어요. 다시 확인해 주세요.");
    await expect(slot(page, 4)).toContainText("올리지 못했어요. 연결을 확인하고 다시 시도해 주세요.");
    await summary(page, "4장 중 1장 확인, 3장은 다시 하거나 골라야 해요");
  });

  await test.step("망이 돌아오면 못 한 장만 다시 해서 끝낸다", async () => {
    await page.context().setOffline(false);
    await slot(page, 2).getByRole("button", { name: "다시 올리기" }).click();
    await slot(page, 3).getByRole("button", { name: "다시 확인" }).click();
    await slot(page, 4).getByRole("button", { name: "다시 올리기" }).click();
    await expect(page.getByText("모든 사진을 올렸어요.")).toBeVisible();
    expect(uploads.uploaded()).toEqual([1, 2, 3, 4]); // 올라간 장을 다시 올리지 않았다
    await expectStored(page, id, photos);
  });

  await test.step("올린 전단지는 추출해 검수 화면까지 간다", () => extract(page, "전단지", 4));
});

test("올리기를 눌렀는데 응답이 끊기면 다시 눌러도 수집은 하나다", async ({ adminPage: page, browser }) => {
  const photos = await drawPhotos(browser, 1);
  const store = await prepare(page, "영수증", photos);
  // 서버는 수집을 만들었지만 화면은 그 답을 받지 못한다
  await page.route(
    (url) => url.pathname === "/api/v1/admin/collections",
    async (route) => {
      expect((await route.fetch()).status()).toBe(201);
      await route.abort("connectionreset");
    },
    { times: 1 },
  );
  await submit(page, 1);
  await expect(page.getByText("지금은 수집을 만들 수 없어요. 연결을 확인하고 다시 '올리기'를 눌러 주세요.")).toBeVisible();
  expect(await collectionsOf(page, store)).toHaveLength(1);

  await submit(page, 1);
  await expect(page.getByText("모든 사진을 올렸어요.")).toBeVisible();
  const collections = await collectionsOf(page, store);
  expect(collections).toHaveLength(1);
  await expectStored(page, collections[0]!.id, photos);
});

test("가격표를 올리다 새로 고치거나 화면을 떠나도 돌아와 이어서 끝낸다", async ({ adminPage: page, browser }) => {
  const photos = await drawPhotos(browser, 3);
  const store = await prepare(page, "가격표", photos);
  const uploads = await watchUploads(page);
  const [secondVerify, thirdPut] = [uploads.hold("verify", 2), uploads.hold("put", 3)];
  await submit(page, 3);
  const id = await collectionId(page);

  /** 1번은 확인까지, 2번은 올리기까지 됐고 3번은 올리지 못한 상태 */
  const expectInterrupted = async () => {
    await expect(page.getByRole("heading", { name: "이어 올리기" })).toBeVisible();
    await expect(slot(page, 1)).toContainText("확인된 사진이에요");
    await expect(slot(page, 2)).toContainText("서버에 올라간 사진이 있어요");
    await expect(slot(page, 3)).toContainText("아직 올리지 않았어요. 사진을 골라 주세요.");
    await summary(page, "3장 중 1장 확인, 2장은 다시 하거나 골라야 해요");
  };

  await test.step("올리는 중에 새로 고치면 먼저 묻고, 새로 고친 뒤에는 어디까지 됐는지 보인다", async () => {
    await expect(slot(page, 1)).toContainText(DONE);
    await Promise.all([secondVerify, thirdPut]);
    const asked = page.waitForEvent("dialog").then(async (dialog) => {
      await dialog.accept();
      return dialog.type();
    });
    await page.reload();
    expect(await asked).toBe("beforeunload");
    await expectInterrupted();
  });

  await test.step("이어 올리다 목록으로 나갔다 와도 같은 상태다", async () => {
    const again = uploads.hold("put", 3);
    await pickFor(page, 3, "사진 고르기", photos[2]!);
    await again;
    await expect(slot(page, 3)).toContainText("올리는 중");
    await page.getByRole("link", { name: "수집 목록" }).click();
    const item = page.getByRole("list", { name: "수집 목록" }).locator("> li").filter({ hasText: store.name });
    await expect(item).toContainText("올리는 중");
    await expect(item).toContainText("1/3장 확인");
    await item.getByRole("link", { name: store.name }).click();
    await expectInterrupted();
  });

  await test.step("남은 장만 이어서 하고 사진을 본 뒤 완료한다", async () => {
    await slot(page, 2).getByRole("button", { name: "올라간 사진으로 확인" }).click();
    await expect(slot(page, 2)).toContainText("올라간 사진으로 확인했어요");
    await pickFor(page, 3, "사진 고르기", photos[2]!);
    await expect(slot(page, 3)).toContainText(DONE);
    expect((await readCollection(page, id)).status).toBe("UPLOADING"); // 이 화면이 올리지 않은 사진이 있으면 저절로 완료하지 않는다
    await page.getByRole("button", { name: "완료하기" }).click();
    await expect(page.getByText("올림 완료", { exact: true })).toBeVisible();
    expect(uploads.uploaded()).toEqual([1, 2, 3]);
    await expectStored(page, id, photos);
  });

  await test.step("올린 가격표는 추출해 검수 화면까지 간다", () => extract(page, "가격표", 3));
});

test("못 올릴 파일은 이유를 알리고 나머지 사진은 올라간다", async ({ adminPage: page, browser }) => {
  const [good, other, third] = (await drawPhotos(browser, 3)) as [Photo, Photo, Photo];
  const gif = savePhoto("moving.gif", Buffer.from("GIF89a"));
  const huge = savePhoto("huge.png", Buffer.alloc(MAX_FILE_BYTES + 1));
  // 이름과 형식은 PNG지만 속은 아닌 것, 중간에 잘린 것. 화면은 모르고 서버가 가려낸다
  const disguised = savePhoto("disguised.png", gif.buffer);
  const broken = savePhoto("broken.png", other.buffer.subarray(0, other.buffer.length / 2));
  const store = await prepare(page, "영수증", [gif, good, huge, disguised, broken]);

  await test.step("고를 때 아는 문제는 그 자리에서 알리고, 빼기 전에는 올리지 않는다", async () => {
    const picked = page.getByRole("list", { name: "고른 사진" }).getByRole("listitem");
    await expect(picked.nth(0)).toContainText("JPEG·PNG·WebP·HEIC 사진만 올릴 수 있어요.");
    await expect(picked.nth(2)).toContainText("15MB를 넘어요. 더 작은 사진을 골라 주세요.");
    for (const index of [1, 3, 4]) await expect(picked.nth(index)).not.toContainText("어요.");
    await submit(page, 5);
    await expect(page.getByRole("button", { name: "올리기 (5장)" })).toBeEnabled();
    expect(await collectionsOf(page, store)).toHaveLength(0);
    await page.getByRole("button", { name: "3번 사진 빼기" }).click();
    await page.getByRole("button", { name: "1번 사진 빼기" }).click();
  });

  await submit(page, 3);
  const id = await collectionId(page);

  await test.step("서버가 거부한 사진은 이유가 보이고 나머지는 확인된다", async () => {
    await expect(slot(page, 1)).toContainText(DONE);
    await expect(slot(page, 2)).toContainText("JPEG·PNG·WebP·HEIC 사진만 올릴 수 있어요.");
    await expect(slot(page, 3)).toContainText("사진이 깨졌거나 읽을 수 없어요. 다른 파일을 골라 주세요.");
    await summary(page, "3장 중 1장 확인, 2장은 다시 하거나 골라야 해요");
  });

  await test.step("이미 올린 사진으로는 바꿀 수 없고, 다른 사진으로 바꾸면 끝난다", async () => {
    await pickFor(page, 2, PICK_OTHER, good);
    await expect(slot(page, 2)).toContainText("이미 올린 사진이에요.");
    await pickFor(page, 2, PICK_OTHER, other);
    await expect(slot(page, 2)).toContainText(DONE);
    await pickFor(page, 3, PICK_OTHER, third);
    await expect(page.getByText("모든 사진을 올렸어요.")).toBeVisible();
    await expectStored(page, id, [good, other, third]);
  });
});

test("올리는 중에 취소하면 올린 사진이 지워지고 더 열리지 않는다", async ({ adminPage: page, browser }) => {
  await prepare(page, "영수증", await drawPhotos(browser, 2));
  const uploads = await watchUploads(page);
  const secondPut = uploads.hold("put", 2);
  await submit(page, 2);
  const id = await collectionId(page);
  await expect(slot(page, 1)).toContainText(DONE);
  await secondPut;

  const [first] = (await readCollection(page, id)).images;
  const openPhoto = async () => {
    const statuses: number[] = [];
    for (const variant of ["original", "display"]) statuses.push((await page.request.get(`/api/v1/admin/collections/${id}/images/${first!.id}/content?variant=${variant}`)).status());
    return statuses;
  };
  expect(await openPhoto()).toEqual([200, 200]);
  expect(await storedFiles(id)).toEqual({ all: 2, originals: 1, display: 1 });

  await page.getByRole("button", { name: "수집 취소" }).click();
  await expect(page.getByText("2장 중 1장이 확인됐어요. 취소하면 이 수집에 올린 사진을 모두 지우고, 되돌릴 수 없어요.")).toBeVisible();
  await page.getByRole("button", { name: "취소하고 사진 지우기" }).click();
  await expect(page.getByText("수집을 취소하고 이 수집에 올린 사진을 모두 지웠어요.")).toBeVisible();

  expect(await openPhoto()).toEqual([404, 404]);
  expect(await storedFiles(id)).toEqual({ all: 0, originals: 0, display: 0 });
  await page.goto(`/admin/collections/${id}`);
  await expect(page.getByText("취소된 수집이에요. 사진은 볼 수 없어요.")).toBeVisible();
  await expect(page.getByRole("main").getByRole("img")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "이어 올리기" })).toHaveCount(0);
});
