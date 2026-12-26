/** 관리자 계정을 만들고 화면으로 로그인하는 단계들. */
import { randomBytes } from "node:crypto";

import { expect, type Page } from "@playwright/test";

import { rememberSecret } from "./redact.ts";
import { API_DIR, apiCommand, cleanEnv, loadStack, run, sql } from "./stack.ts";
import { freshCode } from "./totp.ts";

export type Account = { email: string; password: string; name: string };
/** 인증 앱까지 등록한 관리자 */
export type Admin = Account & { totpSecret: string };

const stack = loadStack();

/** 한 스택 안에서 겹치지 않는 이름 조각 */
export const uniqueId = () => randomBytes(4).toString("hex");

export function hide(value: string): string {
  rememberSecret(stack.secretsFile, value);
  return value;
}

/** `pnpm admin:create`와 같은 명령으로 관리자를 만든다. */
export async function createAdmin(): Promise<Account> {
  const id = uniqueId();
  const account = { email: `e2e-${id}@example.com`, password: hide(randomBytes(18).toString("hex")), name: `운영자 ${id}` };
  await run("uv", apiCommand(["python", "-m", "app.cli.create_admin", "--email", account.email, "--display-name", account.name, "--password-stdin"]), {
    cwd: stack.runDir,
    env: cleanEnv({ PYTHONPATH: API_DIR, SUPABASE_URL: stack.supabaseUrl, SUPABASE_SECRET_KEY: stack.secretKey, ADMIN_SETUP_DATABASE_URL: stack.ownerDatabaseUrl }),
    input: `${account.password}\n`,
  });
  return account;
}

/** 관리자 자격을 뺀다. inactive: 비활성 관리자, removed: Auth 계정만 남은 사람 */
export async function revokeAdmin({ email }: Account, how: "inactive" | "removed"): Promise<void> {
  const target = "user_id = (select id from auth.users where email = :'email') returning 1";
  const changed = await sql(stack.dbContainer, how === "inactive" ? `update app.admin_users set active = false where ${target};` : `delete from app.admin_users where ${target};`, { email });
  if (changed.trim() !== "1") throw new Error("관리자 자격을 바꾸지 못했습니다");
}

export const passwordTitle = (page: Page) => page.getByRole("heading", { name: "관리자 로그인" });
export const codeTitle = (page: Page) => page.getByRole("heading", { name: "숫자 확인" });
export const adminMenu = (page: Page) => page.getByRole("navigation", { name: "관리 메뉴" });

export async function submitPassword(page: Page, { email, password }: Pick<Account, "email" | "password">) {
  await page.getByLabel("이메일").fill(email);
  await page.getByLabel("비밀번호").fill(password);
  await page.getByRole("button", { name: "로그인", exact: true }).click();
}

/** 맞는 숫자는 `hide(await freshCode(키))`로 넘긴다. 틀린 숫자(000000 등)까지 가리면 출력의 다른 숫자가 지워진다. */
export async function submitCode(page: Page, code: string, button: "확인" | "등록 마치기" = "확인") {
  await page.getByLabel("숫자 6자리").fill(code);
  await page.getByRole("button", { name: button, exact: true }).click();
}

export async function expectSignedIn(page: Page, { name }: Account) {
  await expect(page.getByRole("heading", { name: `관리자: ${name}` })).toBeVisible();
  await expect(adminMenu(page)).toBeVisible();
}

/** 첫 로그인: 비밀번호 → 인증 앱 등록 → 관리자 홈 */
export async function enroll(page: Page, account: Account): Promise<Admin> {
  await page.goto("/admin/login");
  await submitPassword(page, account);
  await expect(page.getByRole("heading", { name: "인증 앱 등록" })).toBeVisible();
  await page.getByRole("button", { name: "등록 시작" }).click();
  await expect(page.getByRole("img", { name: "인증 앱 등록 QR" })).toBeVisible();
  const shown = await page.getByText(/^[A-Z2-7]{4}( [A-Z2-7]{1,4})+$/).innerText();
  hide(shown);
  const totpSecret = hide(shown.replaceAll(" ", ""));
  await submitCode(page, hide(await freshCode(totpSecret)), "등록 마치기");
  await expectSignedIn(page, account);
  return { ...account, totpSecret };
}

/** 두 번째부터의 로그인: 비밀번호 → 인증 앱 숫자 → 관리자 홈 */
export async function signIn(page: Page, admin: Admin) {
  await page.goto("/admin/login");
  await submitPassword(page, admin);
  await expect(codeTitle(page)).toBeVisible();
  await submitCode(page, hide(await freshCode(admin.totpSecret)));
  await expectSignedIn(page, admin);
}

export async function signOut(page: Page) {
  await page.getByRole("button", { name: "로그아웃" }).click();
  await expect(passwordTitle(page)).toBeVisible();
}
