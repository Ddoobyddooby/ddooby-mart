"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { ArrowLeftRight, House, ScanBarcode, Store, Tag, type LucideIcon } from "lucide-react";
import { REGION_PARAM, requestedRegion, withRegion } from "@/lib/consumer/region";
import { isTabActive } from "@/lib/nav";
import { cn } from "@/lib/utils";

type Tab = { href: string; label: string; icon: LucideIcon };

/** 하단 탭 5개 (SPEC 5절, PLAN 4절 라우트) */
export const TABS: readonly Tab[] = [
  { href: "/", label: "홈", icon: House },
  { href: "/search", label: "가격비교", icon: ArrowLeftRight },
  { href: "/price-check", label: "가격 체크", icon: ScanBarcode },
  { href: "/events", label: "할인", icon: Tag },
  { href: "/stores", label: "마트", icon: Store },
];

export function BottomNav() {
  const pathname = usePathname();
  const region = requestedRegion(useSearchParams().get(REGION_PARAM));
  return (
    <nav
      aria-label="주요 메뉴"
      className="fixed inset-x-0 bottom-0 z-20 mx-auto w-full max-w-[480px] border-t min-[800px]:max-w-none bg-surface pb-[env(safe-area-inset-bottom)]"
    >
      <ul className="mx-auto grid max-w-[580px] grid-cols-5">
        {TABS.map(({ href, label, icon: Icon }) => {
          const active = isTabActive(href, pathname);
          return (
            <li key={href}>
              <Link
                href={withRegion(href, region)}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "relative flex h-(--tab-bar-height) flex-col items-center justify-center gap-1 text-xs",
                  "before:absolute before:inset-x-2.5 before:top-0 before:h-[3px] before:rounded-b-sm",
                  active
                    ? "font-bold text-primary before:bg-primary"
                    : "font-medium text-muted-foreground before:bg-transparent hover:text-foreground",
                )}
              >
                <Icon aria-hidden="true" className="size-6" strokeWidth={active ? 2.25 : 1.75} />
                {label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
