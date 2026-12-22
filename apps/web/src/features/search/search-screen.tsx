"use client";

import { useSearchParams } from "next/navigation";
import { SectionError } from "@/components/state/section-states";
import { CategoryLinks } from "@/features/home/category-links";
import { openSearch } from "@/lib/consumer/open-search";
import { SearchFilters } from "@/features/search/search-filters";
import { SearchResults } from "@/features/search/search-results";
import type { Category } from "@/lib/consumer/public-api";
import { hasConditions, readConditions } from "@/lib/consumer/search";

export function SearchScreen({ categories, regionCode }: { categories: Category[] | null; regionCode: string }) {
  const { q, category, group } = readConditions(useSearchParams());
  const conditions = { q, category, group };
  const categoryName = categories?.find((c) => c.code === category)?.name;
  return (
    <div className="min-[800px]:grid min-[800px]:grid-cols-[1.85fr_1fr] min-[800px]:gap-x-12">
      <section aria-labelledby="search-filters" className="px-5 pt-4 min-[800px]:col-start-2">
        <h2 id="search-filters" className="text-[17px] font-bold min-[800px]:text-[19px]">
          카테고리
        </h2>
        {categories === null ? <SectionError message="카테고리를 불러오지 못했어요." /> : null}
        {categories?.length === 0 ? <p className="py-4 text-sm text-muted-foreground">등록된 카테고리가 없어요.</p> : null}
        {hasConditions(conditions) ? (
          <SearchFilters categories={categories ?? []} conditions={conditions} regionCode={regionCode} />
        ) : categories?.length ? (
          <CategoryLinks categories={categories} regionCode={regionCode} onSelect={(code) => openSearch({ ...conditions, category: code }, regionCode)} />
        ) : null}
      </section>
      <div className="min-w-0 min-[800px]:col-start-1 min-[800px]:row-start-1">
        <SearchResults q={q} category={category} group={group} categoryName={categoryName} regionCode={regionCode} />
      </div>
    </div>
  );
}
