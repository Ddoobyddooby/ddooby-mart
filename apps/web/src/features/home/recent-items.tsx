import Link from "next/link";
import { ChevronRight } from "lucide-react";
import { ItemIcon } from "@/components/icons";
import type { RecentItem } from "@/mocks/home";

export function RecentItems({ items }: { items: readonly RecentItem[] }) {
  return (
    <section aria-labelledby="home-recent" className="px-5 pt-6">
      <h2 id="home-recent" className="text-lg font-bold">
        최근 조회
      </h2>
      {items.length === 0 ? (
        <p className="py-4 text-sm text-muted-foreground">최근 조회한 상품이 없어요.</p>
      ) : (
        <ul className="mt-1 divide-y">
          {items.map((item) => (
            <li key={item.id}>
              <Link
                href={`/search?q=${encodeURIComponent(item.name)}`}
                className="flex min-h-[52px] items-center gap-3 rounded-lg hover:bg-accent"
              >
                <ItemIcon name={item.icon} className="size-5 text-primary" />
                <span className="font-bold">{item.name}</span>
                <span className="text-sm text-muted-foreground">{item.spec}</span>
                <ChevronRight aria-hidden="true" className="ml-auto size-5 text-muted-foreground" />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
