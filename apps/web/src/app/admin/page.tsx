import { AdminShell } from "@/components/admin/admin-shell";
import { AdminForbidden, AdminUnavailable } from "@/components/admin/admin-status";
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
    <AdminShell signedIn>
      <section aria-labelledby="admin-title">
        <h1 id="admin-title" className="text-2xl font-bold">
          관리자: {adminDisplayName(result.admin)}
        </h1>
        <p className="mt-6 rounded-lg border border-dashed bg-surface px-4 py-10 text-center text-sm text-muted-foreground">
          관리 메뉴는 준비 중이에요.
        </p>
      </section>
    </AdminShell>
  );
}
