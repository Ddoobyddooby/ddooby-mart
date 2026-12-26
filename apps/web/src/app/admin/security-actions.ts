"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { failureText, UNAVAILABLE } from "@/lib/admin/login-attempts";
import { ADMIN_SECURITY, MAX_APPS, qrSource, readAppName, readCode, unfinishedIds, verifiedApps, type NewApp } from "@/lib/admin/mfa";
import { checkCode, readAccount, type Account } from "@/lib/admin/mfa-server";
import { adminLoginHref, safeAdminNext } from "@/lib/admin/redirect";
import { getAdminStatus } from "@/lib/admin/session";

/** restart: 등록하던 앱이 사라져 이 QR로는 끝낼 수 없다 */
export type CodeState = { error: string | null; restart?: boolean };
/** factorId: 방금 고른 앱. 틀렸을 때 같은 앱을 고른 채로 둔다 */
export type VerifyState = CodeState & { factorId: string | null };
export type StartState = { error: string | null; app: NewApp | null };
export type RemoveResult = { error: string | null };

const WRONG_CODE = "숫자가 맞지 않아요. 앱에 지금 보이는 숫자를 입력해 주세요.";
const CODE_SHAPE = "숫자 6자리를 입력해 주세요.";
const RESTART = "이 등록은 더 이상 쓸 수 없어요. 처음부터 다시 시작해 주세요.";
const RETRY = "지금은 처리할 수 없어요. 잠시 후 다시 시도해 주세요.";

type Ready = Extract<Account, { kind: "ok" }>;

/**
 * 액션마다 API에 다시 묻는다. login: 비밀번호만 통과한 관리자. security: 2단계까지 마친 관리자.
 * 다른 상태면 로그인 주소로 보낸다(그 주소가 상태에 맞는 단계를 보여 준다). 확인할 수 없으면 null
 */
async function accountFor(stage: "login" | "security", next: string): Promise<Ready | null> {
  const { status } = await getAdminStatus();
  if (status === "unavailable") return null;
  if (status !== (stage === "login" ? "mfa_required" : "admin")) redirect(adminLoginHref(next));
  const account = await readAccount();
  if (account.kind === "gone") {
    await account.supabase.auth.signOut({ scope: "local" }).catch(() => undefined); // 남은 쿠키를 지워야 로그인 화면에 머문다
    redirect(adminLoginHref(next));
  }
  return account.kind === "ok" ? account : null;
}

/** 로그인할 때의 숫자 확인 */
export async function verifyCodeAction(_prev: VerifyState, form: FormData): Promise<VerifyState> {
  const chosen = form.get("factorId");
  const factorId = typeof chosen === "string" ? chosen : null;
  const next = safeAdminNext(form.get("next"));
  const code = readCode(form.get("code"));
  if (!code) return { error: CODE_SHAPE, factorId };
  const account = await accountFor("login", next);
  if (!account) return { error: UNAVAILABLE, factorId };
  const apps = verifiedApps(account.factors);
  const app = apps.find(({ id }) => id === factorId);
  if (!app) redirect(adminLoginHref(next)); // 그사이 지워진 앱: 지금 있는 앱으로 다시
  const result = await checkCode(account, app.id, code);
  if (result.kind !== "ok") return { error: failureText(result, WRONG_CODE), factorId };
  redirect(next);
}

/** 새 인증 앱 등록을 시작한다. 하다 만 등록은 먼저 지운다. 비밀 키는 이 응답에만 있다. */
export async function startAppAction(stage: "login" | "security", next: string, _prev: StartState, form: FormData): Promise<StartState> {
  const fail = (error: string): StartState => ({ error, app: null });
  const name = readAppName(form.get("name"));
  if (!name) return fail("이름을 30자 안으로 입력해 주세요.");
  const account = await accountFor(stage === "login" ? "login" : "security", safeAdminNext(next));
  if (!account) return fail(RETRY);
  const apps = verifiedApps(account.factors);
  // 비밀번호만 아는 사람이 새 앱을 붙여 2단계를 건너뛰지 못하게 한다(Auth도 거부한다)
  if (stage === "login" && apps.length > 0) redirect(adminLoginHref(next));
  if (apps.length >= MAX_APPS) return fail(`인증 앱은 ${MAX_APPS}개까지 등록할 수 있어요.`);
  if (apps.some((app) => app.name === name)) return fail("이미 쓰고 있는 이름이에요. 다른 이름을 입력해 주세요.");
  try {
    const { mfa } = account.supabase.auth;
    for (const factorId of unfinishedIds(account.factors)) {
      if ((await mfa.unenroll({ factorId })).error) return fail(RETRY);
    }
    const { data, error } = await mfa.enroll({ factorType: "totp", friendlyName: name, issuer: "동네 장보기 관리자" });
    if (error) return fail(RETRY);
    return { error: null, app: { factorId: data.id, qr: qrSource(data.totp.qr_code), secret: data.totp.secret } };
  } catch {
    return fail(RETRY);
  }
}

/** 새 앱의 숫자가 맞아야 등록이 끝난다. */
export async function confirmAppAction(stage: "login" | "security", nextRaw: string, _prev: CodeState, form: FormData): Promise<CodeState> {
  const next = stage === "login" ? safeAdminNext(nextRaw) : ADMIN_SECURITY;
  const code = readCode(form.get("code"));
  if (!code) return { error: CODE_SHAPE };
  const account = await accountFor(stage === "login" ? "login" : "security", next);
  if (!account) return { error: UNAVAILABLE };
  const factorId = unfinishedIds(account.factors).find((id) => id === form.get("factorId"));
  if (!factorId || verifiedApps(account.factors).length >= (stage === "login" ? 1 : MAX_APPS)) return { error: RESTART, restart: true };
  const result = await checkCode(account, factorId, code);
  if (result.kind !== "ok") return { error: failureText(result, WRONG_CODE) };
  redirect(next);
}

/** 삭제는 한 번에 하나씩. 두 탭에서 서로 다른 앱을 동시에 지워 하나도 남지 않는 일을 막는다(서버 한 대 안에서). */
let removing: Promise<unknown> = Promise.resolve();

export async function removeAppAction(factorId: string): Promise<RemoveResult> {
  const work = removing.then(() => remove(factorId));
  removing = work.catch(() => undefined);
  return work;
}

async function remove(factorId: string): Promise<RemoveResult> {
  const account = await accountFor("security", ADMIN_SECURITY);
  if (!account) return { error: RETRY };
  const apps = verifiedApps(account.factors);
  if (apps.some((app) => app.id === factorId)) {
    if (apps.length < 2) return { error: "마지막 인증 앱은 지울 수 없어요." };
    try {
      if ((await account.supabase.auth.mfa.unenroll({ factorId })).error) return { error: RETRY };
    } catch {
      return { error: RETRY };
    }
    // 이 세션에서 마지막으로 숫자를 확인한 앱(로그인 뒤 예비 앱을 등록했다면 그 앱)을 지우면 Auth가 세션을 2단계 전으로
    // 내린다. 새 토큰을 받아야 화면이 바로 남은 앱의 숫자를 묻는다. 다른 앱을 지웠다면 그대로다.
    // 갱신하지 못해도 삭제는 끝났으므로 실패로 알리지 않는다. 옛 토큰이 끝나면(최대 15분) 그때 묻는다
    await account.supabase.auth.refreshSession().catch(() => undefined);
  }
  revalidatePath(ADMIN_SECURITY);
  return { error: null };
}
