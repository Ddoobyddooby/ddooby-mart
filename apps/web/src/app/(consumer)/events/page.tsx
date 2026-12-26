import type { Metadata } from "next";
import { PageShell } from "@/components/layout/page-shell";
import { RegionErrorState, UnsupportedRegionState } from "@/components/state/region-states";
import { EventsScreen } from "@/features/deals/events-screen";
import { loadRegionState } from "@/lib/consumer/region-server";
import { fetchStores } from "@/lib/consumer/stores";

export const metadata: Metadata = { title: "할인" };

/** 마트 이름만 서버에서 읽는다. 할인은 뒤로 가기에서 되살아나지 않게 브라우저가 읽는다(T21 리뷰 S1-1). */
export default async function Page({ searchParams }: PageProps<"/events">) {
  const region = await loadRegionState(searchParams);
  if (region.kind !== "ok") {
    return (
      <PageShell region={region}>
        <h1 className="sr-only">할인</h1>
        {region.kind === "error" ? <RegionErrorState /> : <UnsupportedRegionState code={region.code} />}
      </PageShell>
    );
  }
  const { code } = region.region;
  const stores = await fetchStores(code);
  return (
    <PageShell region={region}>
      <EventsScreen key={code} stores={stores?.map(({ id, name }) => ({ id, name })) ?? null} regionCode={code} />
    </PageShell>
  );
}
