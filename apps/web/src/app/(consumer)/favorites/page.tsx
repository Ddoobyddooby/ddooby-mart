import type { Metadata } from "next";
import { PageShell } from "@/components/layout/page-shell";
import { RegionErrorState, UnsupportedRegionState } from "@/components/state/region-states";
import { BackHeader } from "@/features/deals/back-header";
import { FavoritesScreen } from "@/features/favorites/favorites-screen";
import { regionCodeOf, withRegion } from "@/lib/consumer/region";
import { loadRegionState } from "@/lib/consumer/region-server";
import { fetchStores } from "@/lib/consumer/stores";

export const metadata: Metadata = { title: "관심 목록", robots: { index: false } };

/** 저장한 목록은 이 기기에만 있어 서버가 그리지 않는다. 서버는 지금 볼 수 있는 마트를 가릴 마트 목록만 읽는다. */
export default async function Page({ searchParams }: PageProps<"/favorites">) {
  const region = await loadRegionState(searchParams);
  const code = regionCodeOf(region);
  const stores = region.kind === "ok" ? await fetchStores(code) : null;
  const blocked = region.kind === "error" ? <RegionErrorState /> : region.kind === "unsupported" ? <UnsupportedRegionState code={code} /> : undefined;
  return (
    <PageShell region={region} header={<BackHeader listHref={withRegion("/", code)} region={region} />}>
      <FavoritesScreen key={code} regionCode={code} stores={stores} blocked={blocked} />
    </PageShell>
  );
}
