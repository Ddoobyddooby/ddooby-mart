import type { Metadata } from "next";
import { PageShell } from "@/components/layout/page-shell";
import { RegionErrorState, UnsupportedRegionState } from "@/components/state/region-states";
import { SearchScreen } from "@/features/search/search-screen";
import { fetchCategories } from "@/lib/consumer/public-api";
import { loadRegionState } from "@/lib/consumer/region-server";

export const metadata: Metadata = { title: "가격비교" };

/** 상품·가격은 서버 렌더에 넣지 않는다. 뒤로 가기에서 철회된 가격이 되살아나기 때문이다(T21 리뷰 S1-1). */
export default async function SearchPage({ searchParams }: PageProps<"/search">) {
  const [state, categories] = await Promise.all([loadRegionState(searchParams), fetchCategories()]);
  return (
    <PageShell region={state} showSearch>
      <h1 className="sr-only">가격비교</h1>
      {state.kind === "ok" ? (
        <SearchScreen categories={categories} regionCode={state.region.code} />
      ) : state.kind === "error" ? (
        <RegionErrorState />
      ) : (
        <UnsupportedRegionState code={state.code} />
      )}
    </PageShell>
  );
}
