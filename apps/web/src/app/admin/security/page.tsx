import type { Metadata } from "next";
import { TriangleAlert } from "lucide-react";

import { logoutAction } from "@/app/admin/actions";
import { AdminShell } from "@/components/admin/admin-shell";
import { AdminUnavailable } from "@/components/admin/admin-status";
import { adminGate } from "@/components/admin/products/admin-page";
import { AppList } from "@/components/admin/security/app-list";
import { AppSetup } from "@/components/admin/security/app-setup";
import { Button } from "@/components/ui/button";
import { ADMIN_SECURITY, MAX_APPS, verifiedApps } from "@/lib/admin/mfa";
import { readAccount } from "@/lib/admin/mfa-server";

export const metadata: Metadata = { title: "보안" };

export default async function AdminSecurityPage() {
  const blocked = await adminGate(ADMIN_SECURITY);
  if (blocked) return blocked;
  const account = await readAccount();
  if (account.kind === "gone") {
    return (
      <AdminShell signedIn={false}>
        <section aria-labelledby="ended-title" className="mx-auto mt-10 w-full max-w-md rounded-xl border bg-surface p-6 text-center">
          <h1 id="ended-title" className="text-xl font-bold">
            로그인이 끝났어요
          </h1>
          <p className="mt-2 text-sm text-muted-foreground">인증 앱을 관리하려면 다시 로그인해 주세요.</p>
          <form action={logoutAction} className="mt-6">
            <Button type="submit">다시 로그인</Button>
          </form>
        </section>
      </AdminShell>
    );
  }
  if (account.kind === "unavailable") {
    return (
      <AdminShell signedIn section="security">
        <AdminUnavailable retryHref={ADMIN_SECURITY} />
      </AdminShell>
    );
  }

  const apps = verifiedApps(account.factors);
  return (
    <AdminShell signedIn section="security">
      <h1 className="text-2xl font-bold">보안</h1>
      <section aria-labelledby="apps-title" className="mt-6 w-full max-w-xl">
        <h2 id="apps-title" className="text-lg font-bold">
          인증 앱
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">로그인할 때마다 아래 앱 중 하나의 숫자를 확인해요.</p>
        <AppList apps={apps} />
      </section>
      {apps.length < MAX_APPS ? (
        <section aria-labelledby="spare-title" className="mt-8 w-full max-w-xl rounded-xl border bg-surface p-5">
          <h2 id="spare-title" className="text-lg font-bold">
            예비 앱 추가
          </h2>
          <p className="mt-2 flex items-start gap-1.5 text-sm font-semibold text-amber-900">
            <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
            <span>예비 앱이 없어요. 휴대폰을 잃어버리면 로그인할 수 없으니 다른 기기에 하나 더 등록해 주세요.</span>
          </p>
          <AppSetup key={apps.length} stage="security" next={ADMIN_SECURITY} defaultName="예비 기기" />
        </section>
      ) : null}
    </AdminShell>
  );
}
