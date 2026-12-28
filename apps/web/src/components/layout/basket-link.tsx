"use client";

import { ShoppingBasket } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { BASKET_PATH, basketHref } from "@/lib/consumer/basket-place";
import { countOf } from "@/lib/consumer/basket-store";
import { openDetail } from "@/lib/consumer/events";
import { useBasket } from "@/lib/consumer/use-basket";

/** 상단의 장바구니 아이콘과 담은 종류 수. 읽기 전이거나 읽지 못했으면 수를 적지 않는다(0종이라고 말하지 않는다). */
export function BasketLink({ regionCode }: { regionCode: string }) {
  const state = useBasket();
  const here = usePathname() === BASKET_PATH;
  const count = countOf(state);
  const href = basketHref(regionCode);
  return (
    <Link
      href={href}
      aria-label={count === null ? "장바구니" : `장바구니 ${count}종`}
      aria-current={here ? "page" : undefined}
      onNavigate={(event) => {
        if (here) event.preventDefault(); // 같은 화면을 다시 열면 뒤로 갈 곳을 잊는다
        else openDetail(href);
      }}
      className="relative flex size-11 shrink-0 items-center justify-center rounded-lg border bg-surface text-primary hover:bg-accent"
    >
      <ShoppingBasket aria-hidden="true" className="size-6" />
      {count === null ? null : (
        <span aria-hidden="true" className="absolute -top-1.5 -right-1.5 min-w-5 rounded-full bg-primary px-1 text-center text-xs leading-5 font-bold text-primary-foreground tabular-nums">
          {count}
        </span>
      )}
    </Link>
  );
}
