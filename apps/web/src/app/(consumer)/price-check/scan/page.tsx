import { ChevronLeft } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { RegionLink } from "@/components/layout/app-header";
import { PageShell } from "@/components/layout/page-shell";
import { RegionErrorState, UnsupportedRegionState } from "@/components/state/region-states";
import { ScanScreen } from "@/features/scan/scan-screen";
import { isScanForCheck } from "@/lib/consumer/price-check-place";
import { regionCodeOf, withRegion } from "@/lib/consumer/region";
import { loadRegionState } from "@/lib/consumer/region-server";

export const metadata: Metadata = { title: "바코드 스캔" };

export default async function ScanPage({ searchParams }: PageProps<"/price-check/scan">) {
  const [region, params] = await Promise.all([loadRegionState(searchParams), searchParams]);
  const header = (
    <header className="bg-header px-5 py-2 min-[800px]:py-4">
      <div className="mx-auto flex max-w-[1060px] items-center justify-between gap-x-3">
        <Link
          href={withRegion("/price-check", regionCodeOf(region))}
          replace
          className="-ml-2 flex min-h-11 shrink-0 items-center gap-1.5 rounded-lg px-1 text-[17px] font-bold min-[800px]:text-[19px]"
        >
          <ChevronLeft aria-hidden="true" className="size-6 text-primary" />
          가격 체크
        </Link>
        <RegionLink region={region} className="-mr-1 text-[17px] min-[800px]:text-[19px]" />
      </div>
    </header>
  );
  return (
    <PageShell region={region} header={header}>
      {region.kind === "ok" ? (
        <ScanScreen regionCode={region.region.code} forCheck={isScanForCheck(params)} />
      ) : (
        <>
          <h1 className="sr-only">바코드 스캔</h1>
          {region.kind === "error" ? <RegionErrorState /> : <UnsupportedRegionState code={region.code} />}
        </>
      )}
    </PageShell>
  );
}
