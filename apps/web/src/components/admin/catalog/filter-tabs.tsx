import Link from "next/link";

import type { ActiveFilter } from "@/lib/admin/catalog";
import { cn } from "@/lib/utils";

const FILTERS: { value: ActiveFilter; label: string; query: string | null }[] = [
  { value: "all", label: "전체", query: null },
  { value: "active", label: "활성", query: "true" },
  { value: "inactive", label: "비활성", query: "false" },
];

/** 활성/비활성 필터(링크). 현재 선택은 aria-current와 굵은 글씨·밑줄로 표시. 다른 검색 조건은 유지한다. */
export function FilterTabs({
  basePath,
  current,
  keep = {},
}: {
  basePath: string;
  current: ActiveFilter;
  keep?: Record<string, string | undefined>;
}) {
  return (
    <nav aria-label="상태 필터">
      <ul className="flex gap-1 rounded-lg border bg-surface p-1">
        {FILTERS.map((filter) => {
          const params = new URLSearchParams();
          for (const [key, value] of Object.entries(keep)) if (value) params.set(key, value);
          if (filter.query) params.set("active", filter.query);
          const href = params.size ? `${basePath}?${params.toString()}` : basePath;
          const selected = filter.value === current;
          return (
            <li key={filter.value} className="flex-1">
              <Link
                href={href}
                aria-current={selected ? "page" : undefined}
                className={cn(
                  "flex h-9 items-center justify-center rounded-md px-3 text-sm",
                  selected ? "bg-primary font-bold text-primary-foreground underline underline-offset-4" : "text-foreground hover:bg-accent",
                )}
              >
                {filter.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
