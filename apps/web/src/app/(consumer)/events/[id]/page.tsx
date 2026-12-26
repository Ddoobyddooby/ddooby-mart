import type { Metadata } from "next";
import { PageShell } from "@/components/layout/page-shell";
import { RegionErrorState, UnsupportedRegionState } from "@/components/state/region-states";
import { BackHeader } from "@/features/deals/back-header";
import { EventScreen } from "@/features/deals/event-screen";
import { eventsHref } from "@/lib/consumer/events";
import { regionCodeOf } from "@/lib/consumer/region";
import { loadRegionState } from "@/lib/consumer/region-server";

/** 행사 이름은 끝난 뒤에 되살아나지 않게 서버 렌더에 넣지 않는다. */
export const metadata: Metadata = { title: "행사" };

export default async function Page({ params, searchParams }: PageProps<"/events/[id]">) {
  const [{ id }, region] = await Promise.all([params, loadRegionState(searchParams)]);
  return (
    <PageShell region={region} header={<BackHeader key={id} listHref={eventsHref("", regionCodeOf(region))} region={region} />}>
      {region.kind === "error" ? (
        <RegionErrorState />
      ) : region.kind === "unsupported" ? (
        <UnsupportedRegionState code={region.code} />
      ) : (
        <EventScreen key={`${id} ${region.region.code}`} id={id} regionCode={region.region.code} />
      )}
    </PageShell>
  );
}
