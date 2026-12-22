import type { Metadata } from "next";
import { ComingSoon } from "@/components/state/coming-soon";
import { loadRegionState } from "@/lib/consumer/region-server";

export const metadata: Metadata = { title: "설정" };

export default async function Page({ searchParams }: PageProps<"/settings">) {
  return <ComingSoon region={await loadRegionState(searchParams)} title="설정" />;
}
