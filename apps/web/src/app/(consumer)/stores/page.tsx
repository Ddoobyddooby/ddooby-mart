import type { Metadata } from "next";
import { ComingSoon } from "@/components/state/coming-soon";
import { loadRegionState } from "@/lib/consumer/region-server";

export const metadata: Metadata = { title: "마트" };

export default async function Page({ searchParams }: PageProps<"/stores">) {
  return <ComingSoon region={await loadRegionState(searchParams)} title="마트" description="지역 마트 목록 화면이에요." />;
}
