import Link from "next/link";
import { ItemIcon } from "@/components/icons";
import type { Category } from "@/mocks/home";

export function CategoryGrid({ categories }: { categories: readonly Category[] }) {
  return (
    <section aria-labelledby="home-categories" className="px-5 pt-5">
      <h2 id="home-categories" className="text-lg font-bold">
        카테고리
      </h2>
      <ul className="mt-2.5 grid grid-cols-4 divide-x rounded-lg border">
        {categories.map((c) => (
          <li key={c.id}>
            <Link
              href={`/search?category=${encodeURIComponent(c.id)}`}
              className="flex min-h-[58px] flex-col items-center justify-center gap-1 py-2 rounded-lg px-1 text-center text-[13px] font-semibold hover:bg-accent"
            >
              <ItemIcon name={c.icon} className="size-6 text-primary" />
              {c.name}
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
