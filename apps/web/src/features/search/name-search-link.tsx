"use client";

import Link from "next/link";
import { focusSearchNext } from "@/lib/consumer/open-search";
import { withRegion } from "@/lib/consumer/region";

/** 가격비교 화면으로 가서 검색창에 초점을 둔다. */
export function NameSearchLink({ regionCode, ...props }: { regionCode: string } & Omit<React.ComponentProps<typeof Link>, "href" | "onNavigate">) {
  return <Link href={withRegion("/search", regionCode)} onNavigate={focusSearchNext} {...props} />;
}
