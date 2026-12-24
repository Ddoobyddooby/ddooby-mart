"use client";

import Link from "next/link";
import { openDetail } from "@/lib/consumer/events";

/** 행사·마트 상세로 가는 링크. 상세의 "뒤로"가 보던 화면으로 돌아가게 한다. href에는 지역이 이미 있다. */
export function DetailLink({ href, onOpen, ...props }: Omit<React.ComponentProps<typeof Link>, "href" | "onNavigate"> & { href: string; onOpen?: () => void }) {
  return (
    <Link
      href={href}
      onNavigate={() => {
        openDetail(href);
        onOpen?.();
      }}
      {...props}
    />
  );
}
