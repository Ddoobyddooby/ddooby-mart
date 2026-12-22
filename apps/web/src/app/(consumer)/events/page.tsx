import type { Metadata } from "next";
import { ComingSoon } from "@/components/state/coming-soon";
import { loadRegionState } from "@/lib/consumer/region-server";

export const metadata: Metadata = { title: "할인" };

export default async function Page({ searchParams }: PageProps<"/events">) {
  return <ComingSoon region={await loadRegionState(searchParams)} title="할인" description="진행 중인 행사를 모아 보는 화면이에요." />;
}
