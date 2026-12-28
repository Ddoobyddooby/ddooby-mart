import type { Metadata } from "next";
import { PageShell } from "@/components/layout/page-shell";
import { RegionErrorState, UnsupportedRegionState } from "@/components/state/region-states";
import { BasketScreen } from "@/features/basket/basket-screen";
import { BackHeader } from "@/features/deals/back-header";
import { regionCodeOf, withRegion } from "@/lib/consumer/region";
import { loadRegionState } from "@/lib/consumer/region-server";

export const metadata: Metadata = { title: "장바구니", robots: { index: false } };

/** 담은 상품은 이 기기에만 있어 서버가 그리지 않는다. 지역을 확인하지 못해도 목록은 보인다. */
export default async function Page({ searchParams }: PageProps<"/basket">) {
  const region = await loadRegionState(searchParams);
  const code = regionCodeOf(region);
  const blocked = region.kind === "error" ? <RegionErrorState /> : region.kind === "unsupported" ? <UnsupportedRegionState code={code} /> : undefined;
  return (
    <PageShell region={region} header={<BackHeader listHref={withRegion("/", code)} region={region} />}>
      <BasketScreen key={code} regionCode={code} blocked={blocked} />
    </PageShell>
  );
}
