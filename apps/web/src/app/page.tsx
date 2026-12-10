import { PageShell } from "@/components/layout/page-shell";
import { EmptyRegionState } from "@/components/state/empty-region";
import { CategoryGrid } from "@/features/home/category-grid";
import { RecentItems } from "@/features/home/recent-items";
import { TodaysDeals } from "@/features/home/todays-deals";
import { getMockHome, getMockRegion, MOCK_CATEGORIES } from "@/mocks/home";

export default async function HomePage({ searchParams }: PageProps<"/">) {
  const { region: regionParam } = await searchParams;
  const region = getMockRegion(typeof regionParam === "string" ? regionParam : null);
  const home = getMockHome(region);

  return (
    <PageShell region={region} showSearch>
      <h1 className="sr-only">홈 — {region.name}</h1>
      {home === null ? (
        <EmptyRegionState />
      ) : (
        <>
          <CategoryGrid categories={MOCK_CATEGORIES} />
          <TodaysDeals asOf={home.dealsAsOf} deals={home.deals} />
          <RecentItems items={home.recent} />
        </>
      )}
    </PageShell>
  );
}
