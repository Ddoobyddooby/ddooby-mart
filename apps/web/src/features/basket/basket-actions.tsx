"use client";

import { Check, ShoppingBasket } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { BASKET_MAX, toBasketInfo } from "@/lib/consumer/basket";
import { basketHref } from "@/lib/consumer/basket-place";
import { basket } from "@/lib/consumer/basket-store";
import { openDetail } from "@/lib/consumer/events";
import type { Product } from "@/lib/consumer/product";
import { useBasket } from "@/lib/consumer/use-basket";
import { cn } from "@/lib/utils";

function ToBasket({ regionCode, className, children, ref }: { regionCode: string; className?: string; children: React.ReactNode; ref?: React.Ref<HTMLAnchorElement> }) {
  const href = basketHref(regionCode);
  return (
    <Link ref={ref} href={href} onNavigate={() => openDetail(href)} className={className}>
      {children}
    </Link>
  );
}

/** 상품 상세와 가격 체크 결과의 단추 줄: 옆 단추(children)와 "담기". 담을 수 없으면 단추 대신 까닭을 적는다. */
export function BasketActions({ product, regionCode, className, children }: { product: Product; regionCode: string; className?: string; children: React.ReactNode }) {
  const state = useBasket();
  const [notice, setNotice] = useState<"added" | "full" | "failed" | null>(null);
  const info = toBasketInfo(product.id, product);
  const items = state.kind === "ready" ? state.items : [];
  const mine = items.find((i) => i.product_id === info.product_id);
  const full = !mine && items.length >= BASKET_MAX;

  // 누른 단추가 "담김" 링크로 바뀐다. 초점을 이어 받아 키보드로 바로 열 수 있게 한다
  const linkRef = useRef<HTMLAnchorElement>(null);
  const adding = useRef(false);
  const inBasket = mine !== undefined;
  useEffect(() => {
    if (!inBasket || !adding.current) return;
    adding.current = false;
    linkRef.current?.focus({ preventScroll: true });
  }, [inBasket]);

  const add = async () => {
    if (adding.current) return;
    if (full) return setNotice("full");
    adding.current = true;
    const outcome = await basket.dispatch({ type: "add", info });
    if (outcome !== "done" && outcome !== "same") adding.current = false;
    setNotice(outcome === "done" ? "added" : outcome === "same" ? null : outcome);
  };

  const temporary = state.kind === "ready" && state.temporary;
  return (
    <div className={className}>
      <div role="status">
        {notice === "added" && mine ? (
          <div className="mb-3 rounded-xl bg-foreground px-3.5 py-1.5 text-white">
            <p className="flex min-h-11 flex-wrap items-center justify-between gap-x-3 text-[15px]">
              1개 담았어요
              <ToBasket regionCode={regionCode} className="flex min-h-11 items-center rounded-lg font-bold text-[#91f3ca] focus-visible:outline-[#91f3ca]">
                장바구니 보기
              </ToBasket>
            </p>
            {temporary ? <p className="pb-1.5 text-[13px]">이 브라우저에서는 저장할 수 없어요. 새로고침하면 사라져요.</p> : null}
          </div>
        ) : null}
      </div>
      <div className="grid auto-cols-fr grid-flow-col gap-2.5">
        {children}
        {product.quantity === null ? null : mine ? (
          <Button asChild size="lg" className="h-12 min-w-0 px-2">
            <ToBasket ref={linkRef} regionCode={regionCode}>
              <Check aria-hidden="true" className="size-5" />
              담김 · {mine.quantity}개
            </ToBasket>
          </Button>
        ) : (
          <Button type="button" size="lg" aria-disabled={full} className={cn("h-12 min-w-0 px-2", full && "opacity-50")} onClick={() => void add()}>
            <ShoppingBasket aria-hidden="true" className="size-5" />
            담기
          </Button>
        )}
      </div>
      {product.quantity === null ? (
        <p className="mt-2 text-[13px] text-muted-foreground">마트마다 양이 달라 장바구니에 담을 수 없는 상품이에요.</p>
      ) : full ? (
        <p role={notice === "full" ? "alert" : undefined} className="mt-1 flex flex-wrap items-center gap-x-2 text-[13px]">
          장바구니에는 {BASKET_MAX}종까지 담을 수 있어요.
          <ToBasket regionCode={regionCode} className="flex min-h-11 items-center rounded-lg font-bold text-primary">
            장바구니 보기
          </ToBasket>
        </p>
      ) : notice === "failed" || notice === "full" ? (
        <p role="alert" className="mt-2 text-[13px]">
          장바구니에 담지 못했어요. 다시 눌러 주세요.
        </p>
      ) : null}
    </div>
  );
}
