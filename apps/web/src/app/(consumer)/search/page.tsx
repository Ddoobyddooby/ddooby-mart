import type { Metadata } from "next";
import { ComingSoon } from "@/components/state/coming-soon";
import { loadRegionState } from "@/lib/consumer/region-server";

export const metadata: Metadata = { title: "가격비교" };

export default async function Page({ searchParams }: PageProps<"/search">) {
  return <ComingSoon region={await loadRegionState(searchParams)} title="가격비교" description="상품 이름·카테고리·바코드로 가격을 비교하는 화면이에요." />;
}
