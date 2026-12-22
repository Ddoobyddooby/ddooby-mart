import Link from "next/link";
import { ChevronRight } from "lucide-react";

import { ADMIN_MENU } from "@/components/admin/admin-nav";
import { AdminShell } from "@/components/admin/admin-shell";
import { AdminForbidden, AdminUnavailable } from "@/components/admin/admin-status";
import { HomeSummary } from "@/components/admin/operations/home-summary";
import { adminDisplayName } from "@/lib/admin/me";
import { requireAdmin } from "@/lib/admin/session";

export default async function AdminHomePage() {
  const result = await requireAdmin("/admin");

  if (result.status === "forbidden") {
    return (
      <AdminShell signedIn>
        <AdminForbidden />
      </AdminShell>
    );
  }
  if (result.status === "unavailable") {
    return (
      <AdminShell signedIn={false}>
        <AdminUnavailable retryHref="/admin" />
      </AdminShell>
    );
  }

  return (
    <AdminShell signedIn section="home">
      <section aria-labelledby="admin-title">
        <h1 id="admin-title" className="text-2xl font-bold">
          관리자: {adminDisplayName(result.admin)}
        </h1>
        <HomeSummary />
        <h2 className="mt-8 text-sm font-semibold text-muted-foreground">관리 메뉴</h2>
        <ul className="mt-2 grid gap-3 sm:grid-cols-3">
          {ADMIN_MENU.map((item) => (
            <li key={item.section}>
              <Link
                href={item.href}
                className="flex h-full items-center justify-between gap-3 rounded-xl border bg-surface p-4 hover:bg-accent"
              >
                <span>
                  <span className="block text-lg font-bold">{item.label}</span>
                  <span className="mt-1 block text-sm text-muted-foreground">{item.description}</span>
                </span>
                <ChevronRight aria-hidden className="size-5 shrink-0 text-muted-foreground" />
              </Link>
            </li>
          ))}
        </ul>
      </section>
    </AdminShell>
  );
}
