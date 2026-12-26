import { beforeEach, describe, expect, it, vi } from "vitest";

type Factor = { id: string; status: string; factor_type: string; friendly_name: string; created_at: string };
const app = (id: string, status = "verified"): Factor => ({ id, status, factor_type: "totp", friendly_name: `앱 ${id}`, created_at: `2026-12-0${id}T00:00:00Z` });

const auth = {
  mfa: { unenroll: vi.fn(), enroll: vi.fn() },
  refreshSession: vi.fn(),
  signOut: vi.fn(),
};
let status: string;
let factors: Factor[];
let gone: boolean;
const checkCode = vi.fn();

vi.mock("next/cache", () => ({ revalidatePath: () => undefined }));
vi.mock("next/navigation", () => ({
  redirect: (to: string) => {
    throw new Error(`redirect ${to}`);
  },
}));
vi.mock("@/lib/admin/session", () => ({ getAdminStatus: async () => ({ status }) }));
vi.mock("@/lib/admin/mfa-server", () => ({
  readAccount: async () => (gone ? { kind: "gone", supabase: { auth } } : { kind: "ok", supabase: { auth }, email: "a@example.com", factors: [...factors] }),
  checkCode: (...args: unknown[]) => checkCode(...args),
}));

import { confirmAppAction, removeAppAction, startAppAction, verifyCodeAction } from "./security-actions";

const form = (values: Record<string, string>) => {
  const data = new FormData();
  for (const [key, value] of Object.entries(values)) data.set(key, value);
  return data;
};
const NONE = { error: null, app: null };
const start = (stage: "login" | "security", name = "새 앱") => startAppAction(stage, "/admin/products", NONE, form({ name }));
const confirm = (stage: "login" | "security", factorId: string) => confirmAppAction(stage, "/admin/products", { error: null }, form({ factorId, code: "123456" }));
const LOGIN = "redirect /admin/login?next=%2Fadmin%2Fproducts";

beforeEach(() => {
  vi.resetAllMocks();
  gone = false;
  auth.mfa.unenroll.mockImplementation(async ({ factorId }: { factorId: string }) => {
    factors = factors.filter(({ id }) => id !== factorId);
    return { error: null };
  });
  auth.mfa.enroll.mockResolvedValue({ data: { id: "9", totp: { qr_code: "<svg/>", secret: "ABCD" } }, error: null });
  auth.refreshSession.mockResolvedValue({ error: null });
  auth.signOut.mockResolvedValue({ error: null });
  checkCode.mockResolvedValue({ kind: "ok" });
});

describe("로그인 중(비밀번호만 통과)", () => {
  beforeEach(() => void (status = "mfa_required"));

  it("앱이 이미 있으면 새 앱을 등록할 수 없고 숫자 확인으로 돌아간다", async () => {
    factors = [app("1"), app("2", "unverified")];
    await expect(start("login")).rejects.toThrow(LOGIN);
    expect(auth.mfa.enroll).not.toHaveBeenCalled();
    expect(auth.mfa.unenroll).not.toHaveBeenCalled();
    expect(await confirm("login", "2")).toMatchObject({ restart: true });
    expect(checkCode).not.toHaveBeenCalled();
  });

  it("앱이 없으면 하다 만 등록을 지우고 새로 등록해 원래 주소로 간다", async () => {
    factors = [app("1", "unverified")];
    expect((await start("login")).app).toMatchObject({ factorId: "9", secret: "ABCD" });
    expect(auth.mfa.unenroll).toHaveBeenCalledWith({ factorId: "1" });
    factors = [app("9", "unverified")];
    await expect(confirm("login", "9")).rejects.toThrow("redirect /admin/products");
  });

  it("등록하던 앱이 사라졌으면 다시 시작하게 한다", async () => {
    factors = [];
    expect(await confirm("login", "9")).toMatchObject({ restart: true });
    expect(checkCode).not.toHaveBeenCalled();
  });

  it("보안 화면의 등록·삭제는 하지 못한다", async () => {
    factors = [app("1"), app("2")];
    await expect(start("security")).rejects.toThrow("redirect /admin/login");
    await expect(removeAppAction("1")).rejects.toThrow("redirect /admin/login");
    expect(auth.mfa.unenroll).not.toHaveBeenCalled();
  });

  it("숫자 확인은 등록을 마친 앱으로만 한다", async () => {
    factors = [app("1"), app("2", "unverified")];
    const verify = (factorId: string) => verifyCodeAction({ error: null, factorId: null }, form({ factorId, code: "123456", next: "/admin/products" }));
    await expect(verify("2")).rejects.toThrow(LOGIN);
    expect(checkCode).not.toHaveBeenCalled();
    await expect(verify("1")).rejects.toThrow("redirect /admin/products");
    checkCode.mockResolvedValue({ kind: "wrong" });
    expect(await verify("1")).toMatchObject({ error: expect.stringContaining("맞지 않아요"), factorId: "1" });
  });
});

describe("보안 화면(2단계까지 마침)", () => {
  beforeEach(() => void (status = "admin"));

  it("앱이 둘이면 더 등록할 수 없다", async () => {
    factors = [app("1"), app("2"), app("3", "unverified")];
    expect(await start("security")).toMatchObject({ app: null, error: expect.stringContaining("2개까지") });
    expect(auth.mfa.enroll).not.toHaveBeenCalled();
    expect(await confirm("security", "3")).toMatchObject({ restart: true });
    expect(checkCode).not.toHaveBeenCalled();
  });

  it("마지막 앱은 지울 수 없다. 하다 만 등록은 앱으로 세지 않는다", async () => {
    factors = [app("1"), app("2", "unverified")];
    expect((await removeAppAction("1")).error).toContain("마지막 인증 앱");
    expect(auth.mfa.unenroll).not.toHaveBeenCalled();
  });

  it("두 앱을 동시에 지워도 하나는 남는다", async () => {
    factors = [app("1"), app("2")];
    const results = await Promise.all([removeAppAction("1"), removeAppAction("2")]);
    expect(results.map(({ error }) => error === null)).toEqual([true, false]);
    expect(factors.map(({ id }) => id)).toEqual(["2"]);
  });

  it("지운 뒤 새 토큰을 받는다. 받지 못해도 삭제는 성공이다", async () => {
    for (const refresh of [async () => ({ error: null }), async () => ({ error: { status: 503 } }), () => Promise.reject(new TypeError("fetch failed"))]) {
      factors = [app("1"), app("2")];
      auth.refreshSession.mockClear().mockImplementation(refresh);
      expect(await removeAppAction("1")).toEqual({ error: null });
      expect(auth.refreshSession).toHaveBeenCalledTimes(1);
    }
  });

  it("지우지 못했으면 알리고 토큰은 그대로 둔다", async () => {
    factors = [app("1"), app("2")];
    auth.mfa.unenroll.mockResolvedValueOnce({ error: { status: 500 } });
    expect((await removeAppAction("1")).error).not.toBeNull();
    expect(auth.refreshSession).not.toHaveBeenCalled();
  });

  it("세션이 끝났으면 남은 쿠키를 지우고 로그인으로 보낸다", async () => {
    gone = true;
    await expect(removeAppAction("1")).rejects.toThrow("redirect /admin/login");
    expect(auth.signOut).toHaveBeenCalledWith({ scope: "local" });
  });
});
