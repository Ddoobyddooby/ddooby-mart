import Link from "next/link";
import { CategoryArt } from "@/components/icons";
import { SectionError } from "@/components/state/section-states";
import { fetchCategories } from "@/lib/consumer/public-api";
import { withRegion } from "@/lib/consumer/region";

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
        <ul className="mt-2 grid grid-cols-4 overflow-hidden rounded-lg border">
          {categories.map((c) => (
            // 칸 왼쪽·위쪽 선을 그리고 첫 열·첫 행의 선은 1px 밀어 넣어 가린다(개수와 상관없이 맞는다)
            <li key={c.code} className="-mt-px -ml-px min-w-0 border-t border-l">
              <Link
                href={withRegion(`/search?category=${encodeURIComponent(c.code)}`, regionCode)}
                className="flex h-full min-h-[66px] flex-col items-center justify-center gap-1 px-1 py-1.5 text-center text-[13px] font-semibold hover:bg-accent focus-visible:-outline-offset-3"
              >
                <CategoryArt code={c.code} className="size-8" />
                <span className="max-w-full [overflow-wrap:anywhere]">{c.name}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
