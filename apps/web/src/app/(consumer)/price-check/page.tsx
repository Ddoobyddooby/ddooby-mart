import type { Metadata } from "next";
import { ComingSoon } from "@/components/state/coming-soon";
import { loadRegionState } from "@/lib/consumer/region-server";

export const metadata: Metadata = { title: "가격 체크" };

export default async function Page({ searchParams }: PageProps<"/price-check">) {
  return <ComingSoon region={await loadRegionState(searchParams)} title="가격 체크" description="매장에서 본 가격을 입력해 비교하는 화면이에요." />;
}
