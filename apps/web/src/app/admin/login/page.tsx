import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { AdminShell } from "@/components/admin/admin-shell";
import { getAdminStatus } from "@/lib/admin/session";
import { safeAdminNext } from "@/lib/admin/redirect";

import { LoginForm } from "./login-form";

export const metadata: Metadata = { title: "로그인" };

export default async function AdminLoginPage({ searchParams }: PageProps<"/admin/login">) {
  const { next: nextParam } = await searchParams;
  const next = safeAdminNext(Array.isArray(nextParam) ? nextParam[0] : nextParam);

  // 이미 관리자로 로그인돼 있으면 돌아갈 곳으로 보낸다. 그 밖의 상태(403 포함)는 폼을 보여 준다.
  const status = await getAdminStatus();
  if (status.status === "admin") redirect(next);

  return (
    <AdminShell signedIn={false}>
      <section aria-labelledby="login-title" className="mx-auto mt-4 w-full max-w-sm rounded-xl border bg-surface p-6 sm:mt-10">
        <h1 id="login-title" className="text-xl font-bold">
          관리자 로그인
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">등록된 관리자 계정으로 로그인해 주세요.</p>
        <LoginForm next={next} />
      </section>
    </AdminShell>
  );
}
