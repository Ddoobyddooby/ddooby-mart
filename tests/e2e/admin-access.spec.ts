import { readFileSync } from "node:fs";
import { join } from "node:path";

import type { Page } from "@playwright/test";

import { adminMenu, codeTitle, createAdmin, enroll, hide, passwordTitle, revokeAdmin, signOut, submitCode, submitPassword, uniqueId } from "./support/admin.ts";
import { expect, test } from "./support/fixtures.ts";
import { ROOT } from "./support/stack.ts";
import { freshCode, wrongCode } from "./support/totp.ts";

/** 관리자 조회 API 전부. 새 경로가 생기면 저절로 들어온다. */
const ADMIN_READS = Object.entries((JSON.parse(readFileSync(join(ROOT, "packages/api-client/openapi.json"), "utf8")) as { paths: Record<string, object> }).paths)
  .filter(([path, methods]) => path.startsWith("/api/v1/admin/") && "get" in methods)
  .map(([path]) => path.replace(/\{[^}]+\}/g, "00000000-0000-4000-8000-000000000000"));

const WRONG_LOGIN = "이메일 또는 비밀번호를 확인해 주세요.";
const BLOCKED = /여러 번 틀려 잠시 막았어요\. \d+분 뒤에 다시 시도해 주세요\./;

/** 관리자 화면 전부와 관리자 조회 API 전부가 자료를 주지 않는지 본다. */
async function expectNoAdminData(page: Page, pages: string[], secretName: string, expected: { title: (page: Page) => ReturnType<typeof passwordTitle>; status: number; code: string }) {
  for (const path of pages) {
    await page.goto(path);
    await expect(expected.title(page), path).toBeVisible();
    await expect(adminMenu(page), path).toHaveCount(0);
    expect((await page.content()).includes(secretName), `${path}에 등록한 마트 이름이 있다`).toBe(false);
  }
  for (const path of ADMIN_READS) {
    const response = await page.request.get(path);
    expect(response.status(), path).toBe(expected.status);
    expect(((await response.json()) as { error?: { code?: string } }).error?.code, path).toBe(expected.code);
  }
}

const forbiddenTitle = (page: Page) => page.getByRole("heading", { name: "권한 없음" });

/** 관리 메뉴에 있는 화면 주소. 새 메뉴가 생기면 저절로 들어온다. */
async function adminPages(adminPage: Page): Promise<string[]> {
  await adminPage.goto("/admin");
  await expect(adminMenu(adminPage)).toBeVisible();
  const paths = await adminMenu(adminPage).getByRole("link").evaluateAll((links) => links.map((link) => link.getAttribute("href") ?? ""));
  expect(paths.length).toBeGreaterThan(10);
  return paths;
}

test("관리자에게는 등록한 자료와 조회 API가 열린다", async ({ adminPage, shop }) => {
  // 아래 거부 검사들이 헛돌지 않는지 보는 기준: 같은 주소가 관리자에게는 자료를 준다
  expect(ADMIN_READS.length).toBeGreaterThan(10);
  await adminPage.goto("/admin/stores");
  await expect(adminPage.getByRole("heading", { name: shop.store.name })).toBeVisible();
  const response = await adminPage.request.get("/api/v1/admin/stores");
  expect(response.status()).toBe(200);
  expect(await response.text()).toContain(shop.store.name);
});

test("로그인하지 않으면 관리자 자료를 볼 수 없다", async ({ page, adminPage, shop }) => {
  await expectNoAdminData(page, await adminPages(adminPage), shop.store.name, { title: passwordTitle, status: 401, code: "UNAUTHORIZED" });
});

test("비밀번호만 통과하면 관리자 자료를 볼 수 없다", async ({ page, adminPage, signedIn, shop }) => {
  const pages = await adminPages(adminPage);
  await page.goto("/admin/login");
  await submitPassword(page, signedIn.admin);
  await expect(codeTitle(page)).toBeVisible();
  await expectNoAdminData(page, pages, shop.store.name, { title: codeTitle, status: 403, code: "MFA_REQUIRED" });
});

for (const [how, label] of [
  ["removed", "관리자가 아닌 사람은"],
  ["inactive", "비활성 관리자는"],
] as const) {
  test(`${label} 로그인해 둔 화면에서도, 다시 로그인해도 관리자 자료를 볼 수 없다`, async ({ page, adminPage, shop }) => {
    const pages = await adminPages(adminPage);
    const account = await createAdmin();
    await enroll(page, account);
    await revokeAdmin(account, how);
    await expectNoAdminData(page, pages, shop.store.name, { title: forbiddenTitle, status: 403, code: "FORBIDDEN" });

    await page.getByRole("button", { name: "로그아웃" }).click();
    await expect(passwordTitle(page)).toBeVisible();
    await submitPassword(page, account);
    await expect(page.getByText(WRONG_LOGIN)).toBeVisible(); // 비밀번호가 맞다는 것도 알려 주지 않는다
    await page.goto("/admin");
    await expect(passwordTitle(page)).toBeVisible();
  });
}

test("비밀번호를 5번 틀리면 맞는 비밀번호도 막힌다", async ({ page }) => {
  const account = await createAdmin();
  await page.goto("/admin/login");
  for (let attempt = 1; attempt <= 5; attempt++) {
    await submitPassword(page, { email: account.email, password: `wrong-${uniqueId()}-${attempt}` });
    await expect(page.getByText(WRONG_LOGIN)).toBeVisible();
    await page.goto("/admin/login"); // 앞 시도의 문구를 지워 다음 시도의 답을 구분한다
  }
  await submitPassword(page, account);
  await expect(page.getByText(BLOCKED)).toBeVisible();
  await page.goto("/admin");
  await expect(passwordTitle(page)).toBeVisible();
});

test("숫자를 5번 틀리면 맞는 숫자도 막힌다", async ({ page }) => {
  const account = await createAdmin();
  const admin = await enroll(page, account);
  await signOut(page);
  await submitPassword(page, admin);
  for (let attempt = 1; attempt <= 5; attempt++) {
    await expect(codeTitle(page)).toBeVisible();
    await submitCode(page, wrongCode(admin.totpSecret));
    await expect(page.getByText("숫자가 맞지 않아요.")).toBeVisible();
    await page.goto("/admin/login");
  }
  await submitCode(page, hide(await freshCode(admin.totpSecret)));
  await expect(page.getByText(BLOCKED)).toBeVisible();
  await page.goto("/admin");
  await expect(codeTitle(page)).toBeVisible();
});
