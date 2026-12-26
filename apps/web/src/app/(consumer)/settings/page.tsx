import type { Metadata } from "next";
import { PageShell } from "@/components/layout/page-shell";
import { SettingsScreen } from "@/features/settings/settings-screen";
import { loadRegionState } from "@/lib/consumer/region-server";

export const metadata: Metadata = { title: "설정" };

export default async function Page({ searchParams }: PageProps<"/settings">) {
  return (
    <PageShell region={await loadRegionState(searchParams)}>
      <SettingsScreen />
    </PageShell>
  );
}
