"use client";

import Link from "next/link";
import { CategoryArt } from "@/components/icons";
import type { Category } from "@/lib/consumer/public-api";
import { NO_CONDITIONS, searchHref } from "@/lib/consumer/search";

/** 카테고리 바로가기(홈·가격비교). onSelect가 있으면 화면을 옮기지 않고 고른 값만 알린다(새 탭 열기는 그대로 된다). */
export function CategoryLinks({
  categories,
  regionCode,
  onSelect,
}: {
  categories: readonly Category[];
  regionCode: string;
  onSelect?: (code: string) => void;
}) {
  return (
    <ul className="mt-2 grid grid-cols-4 overflow-hidden rounded-lg border">
      {categories.map((c) => (
        // 칸 왼쪽·위쪽 선을 그리고 첫 열·첫 행의 선은 1px 밀어 넣어 가린다(개수와 상관없이 맞는다)
        <li key={c.code} className="-mt-px -ml-px min-w-0 border-t border-l">
          <Link
            href={searchHref({ ...NO_CONDITIONS, category: c.code }, regionCode)}
            onNavigate={
              onSelect &&
              ((event) => {
                event.preventDefault();
                onSelect(c.code);
              })
            }
            className="flex h-full min-h-[66px] flex-col items-center justify-center gap-1 px-1 py-1.5 text-center text-[13px] font-semibold hover:bg-accent focus-visible:-outline-offset-3"
          >
            <CategoryArt code={c.code} className="size-8" />
            <span className="max-w-full [overflow-wrap:anywhere]">{c.name}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
