import { ScanBarcode } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { ComingSoon } from "@/components/state/coming-soon";
import { Button } from "@/components/ui/button";
import { regionCodeOf, withRegion } from "@/lib/consumer/region";
import { loadRegionState } from "@/lib/consumer/region-server";

export const metadata: Metadata = { title: "가격 체크" };

export default async function Page({ searchParams }: PageProps<"/price-check">) {
  const region = await loadRegionState(searchParams);
  return (
    <ComingSoon region={region} title="가격 체크" description="매장에서 본 가격을 입력해 비교하는 화면이에요.">
      <Button asChild size="lg" className="mt-4 w-full">
        <Link href={withRegion("/price-check/scan", regionCodeOf(region))}>
          <ScanBarcode aria-hidden="true" className="size-5" />
          바코드 스캔
        </Link>
      </Button>
      <p className="mt-2 text-center text-[13px] text-muted-foreground">상품 바코드를 찍으면 가격 비교 화면이 열려요.</p>
    </ComingSoon>
  );
}
