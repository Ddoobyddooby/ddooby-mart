import { SectionError } from "@/components/state/section-states";
import { CategoryLinks } from "@/features/home/category-links";
import { fetchCategories } from "@/lib/consumer/public-api";

export async function CategorySection({ regionCode }: { regionCode: string }) {
  const categories = await fetchCategories();
  return (
    <section aria-labelledby="home-categories" className="px-5 pt-4">
      <h2 id="home-categories" className="text-[17px] font-bold min-[800px]:text-[19px]">
        카테고리
      </h2>
      {categories === null ? (
        <SectionError message="카테고리를 불러오지 못했어요." />
      ) : categories.length === 0 ? (
        <p className="py-4 text-sm text-muted-foreground">등록된 카테고리가 없어요.</p>
      ) : (
        <CategoryLinks categories={categories} regionCode={regionCode} />
      )}
    </section>
  );
}
