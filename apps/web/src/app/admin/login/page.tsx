import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { AdminShell } from "@/components/admin/admin-shell";
import { AdminUnavailable } from "@/components/admin/admin-status";
import { AppSetup } from "@/components/admin/security/app-setup";
import { CodeForm } from "@/components/admin/security/code-form";
import { verifiedApps } from "@/lib/admin/mfa";
import { readAccount } from "@/lib/admin/mfa-server";
import { getAdminStatus } from "@/lib/admin/session";
import { adminLoginHref, safeAdminNext } from "@/lib/admin/redirect";

import { LoginForm } from "./login-form";

export const metadata: Metadata = { title: "로그인" };

const CARD = "mx-auto mt-4 w-full max-w-sm rounded-xl border bg-surface p-6 sm:mt-10";

/** 비밀번호 → 인증 앱의 숫자(앱이 없으면 등록). 어느 단계인지는 주소가 아니라 API와 Auth의 답으로 정한다. */
export default async function AdminLoginPage({ searchParams }: PageProps<"/admin/login">) {
  const { next: nextParam } = await searchParams;
  const next = safeAdminNext(Array.isArray(nextParam) ? nextParam[0] : nextParam);

  // 이미 로그인을 마쳤으면 돌아갈 곳으로 보낸다. 비밀번호만 통과했으면 다음 단계, 그 밖의 상태(403 포함)는 폼을 보여 준다.
  const status = await getAdminStatus();
  if (status.status === "admin") redirect(next);
  if (status.status === "mfa_required") {
    const account = await readAccount();
    if (account.kind === "unavailable") {
      return (
        <AdminShell signedIn>
          <AdminUnavailable retryHref={adminLoginHref(next)} />
        </AdminShell>
      );
    }
    if (account.kind === "ok") {
      const apps = verifiedApps(account.factors);
      return (
        <AdminShell signedIn>
          <section aria-labelledby="login-title" className={CARD}>
            <h1 id="login-title" className="text-xl font-bold">
              {apps.length > 0 ? "숫자 확인" : "인증 앱 등록"}
            </h1>
            {apps.length > 0 ? (
              <>
                <p className="mt-1 text-sm text-muted-foreground">인증 앱에 지금 보이는 숫자 6자리를 입력해 주세요.</p>
                <CodeForm apps={apps.map(({ id, name }) => ({ id, name }))} next={next} />
              </>
            ) : (
              <>
                <p className="mt-1 text-sm text-muted-foreground">관리자 화면은 비밀번호와 인증 앱의 숫자를 함께 확인해요. 로그인할 때마다 필요해요.</p>
                <AppSetup stage="login" next={next} defaultName="내 휴대폰" />
              </>
            )}
          </section>
        </AdminShell>
      );
    }
  }

  return (
    <AdminShell signedIn={false}>
      <section aria-labelledby="login-title" className={CARD}>
        <h1 id="login-title" className="text-xl font-bold">
          관리자 로그인
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">등록된 관리자 계정으로 로그인해 주세요.</p>
        <LoginForm next={next} />
      </section>
    </AdminShell>
  );
}
