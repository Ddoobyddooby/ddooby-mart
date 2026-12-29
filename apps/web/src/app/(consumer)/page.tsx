import { Suspense } from "react";
import { PageShell } from "@/components/layout/page-shell";
import { RegionErrorState, UnsupportedRegionState } from "@/components/state/region-states";
import { SectionLoading } from "@/components/state/section-states";
import { CategorySection } from "@/features/home/category-grid";
import { FavoriteItems } from "@/features/home/favorite-items";
import { RecentItems } from "@/features/home/recent-items";
import { TodaysDeals } from "@/features/home/todays-deals";
import { loadRegionState } from "@/lib/consumer/region-server";

export default async function HomePage({ searchParams }: PageProps<"/">) {
  const state = await loadRegionState(searchParams);

  if (state.kind !== "ok") {
    return (
      <PageShell region={state} showSearch>
        <h1 className="sr-only">홈</h1>
        {state.kind === "error" ? <RegionErrorState /> : <UnsupportedRegionState code={state.code} />}
      </PageShell>
    );
  }

  const { code, name } = state.region;
  return (
    <PageShell region={state} showSearch>
      <h1 className="sr-only">홈 — {name}</h1>
      <div className="min-[800px]:grid min-[800px]:grid-cols-[1.85fr_1fr] min-[800px]:grid-rows-[auto_1fr] min-[800px]:gap-x-12">
        <div className="min-[800px]:col-start-2">
          <Suspense fallback={<SectionLoading title="카테고리" />}>
            <CategorySection regionCode={code} />
          </Suspense>
        </div>
        <div className="min-[800px]:col-start-1 min-[800px]:row-span-2 min-[800px]:row-start-1">
          {/* key: 지역이 바뀌면 앞 지역의 가격과 진행 중인 요청을 함께 버린다 */}
          <TodaysDeals key={code} regionCode={code} regionName={name} />
        </div>
        <div className="min-[800px]:col-start-2">
          <FavoriteItems key={code} regionCode={code} />
          <RecentItems regionCode={code} />
        </div>
      </div>
    </PageShell>
  );
}
