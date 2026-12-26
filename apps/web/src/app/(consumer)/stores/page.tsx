import type { Metadata } from "next";
import { PageShell } from "@/components/layout/page-shell";
import { RegionErrorState, UnsupportedRegionState } from "@/components/state/region-states";
import { SectionError } from "@/components/state/section-states";
import { StoreList } from "@/features/stores/store-list";
import { loadRegionState } from "@/lib/consumer/region-server";
import { fetchStores } from "@/lib/consumer/stores";

export const metadata: Metadata = { title: "마트" };

export default async function Page({ searchParams }: PageProps<"/stores">) {
  const region = await loadRegionState(searchParams);
  if (region.kind !== "ok") {
    return (
      <PageShell region={region}>
        <h1 className="sr-only">마트</h1>
        {region.kind === "error" ? <RegionErrorState /> : <UnsupportedRegionState code={region.code} />}
      </PageShell>
    );
  }
  const stores = await fetchStores(region.region.code);
  return (
    <PageShell region={region}>
      <div className="mx-auto w-full max-w-[760px] px-5 pt-4">
        <h1 className="border-b-2 border-primary pb-2.5 text-[22px] font-extrabold">마트</h1>
        {stores === null ? (
          <SectionError message="마트 목록을 불러오지 못했어요." />
        ) : stores.length === 0 ? (
          <p className="border-b py-10 text-center text-sm text-muted-foreground">이 지역에 등록된 마트가 아직 없어요.</p>
        ) : (
          <StoreList stores={stores} regionCode={region.region.code} />
        )}
      </div>
    </PageShell>
  );
}
