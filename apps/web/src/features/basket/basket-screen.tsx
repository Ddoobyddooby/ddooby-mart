"use client";

import { Plus, ShoppingBasket, WifiOff } from "lucide-react";
import Link from "next/link";
import { useCallback, useState } from "react";
import { SectionError } from "@/components/state/section-states";
import { Button } from "@/components/ui/button";
import { BasketList } from "@/features/basket/basket-list";
import { BasketTotals } from "@/features/basket/basket-totals";
import { pieceCount, toBasketInfo } from "@/lib/consumer/basket";
import type { Comparison, ItemStatus } from "@/lib/consumer/basket-comparison";
import { basket, type BasketState } from "@/lib/consumer/basket-store";
import { withRegion } from "@/lib/consumer/region";
import { useBasket, useOnline } from "@/lib/consumer/use-basket";

/**
 * 장바구니(T32·T33 시안 A). 휴대폰은 합계 → 담은 상품, 넓은 화면은 왼쪽 상품·오른쪽 합계.
 * `blocked`: 지역을 확인할 수 없어 합계 대신 보일 안내. 목록은 지역과 상관없이 보인다.
 */
export function BasketScreen({ regionCode, blocked }: { regionCode: string; blocked?: React.ReactNode }) {
  const state = useBasket();
  const online = useOnline();
  const [statuses, setStatuses] = useState<ReadonlyMap<string, ItemStatus>>(new Map());
  const onLoaded = useCallback((page: Comparison) => {
    setStatuses(new Map(page.items.map((i) => [i.product_id, i.status])));
    const infos = page.items.flatMap((i) => (i.product ? [toBasketInfo(i.product_id, i.product)] : []));
    void basket.describe(infos);
  }, []);

  const items = state.kind === "ready" ? state.items : [];
  const searchHref = withRegion("/search", regionCode);
  return (
    <div className="px-5 pt-6 max-[365px]:px-3.5">
      <BasketTitle state={state} />
      <BasketBody
        state={state}
        empty={
          <Button asChild size="lg" className="mt-5 h-12 w-full max-w-[440px]">
            <Link href={searchHref}>상품 찾기</Link>
          </Button>
        }
      >
        <div className="mt-6 min-[800px]:grid min-[800px]:grid-cols-[1.05fr_1fr] min-[800px]:items-start min-[800px]:gap-x-12">
          {items.length === 0 ? null : (
            <div className="mb-8 min-w-0 min-[800px]:col-start-2 min-[800px]:row-start-1">
              {!online ? <OfflineNote /> : (blocked ?? <BasketTotals items={items} regionCode={regionCode} onLoaded={onLoaded} />)}
            </div>
          )}
          <div className="min-w-0 min-[800px]:col-start-1 min-[800px]:row-start-1">
            <BasketList
              items={items}
              statuses={statuses}
              action={
                online ? (
                  <Link href={searchHref} className="flex min-h-11 items-center gap-1.5 rounded-lg px-1 font-bold text-primary">
                    <Plus aria-hidden="true" className="size-5" />
                    상품 추가
                  </Link>
                ) : null
              }
            />
          </div>
        </div>
      </BasketBody>
    </div>
  );
}

export function BasketTitle({ state }: { state: BasketState }) {
  const items = state.kind === "ready" ? state.items : [];
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-x-3">
        <h1 className="text-[25px] leading-snug font-extrabold tracking-tight">장바구니</h1>
        {items.length > 0 ? (
          <p className="font-bold text-primary tabular-nums">
            {items.length}종 · 총 {pieceCount(items)}개
          </p>
        ) : null}
      </div>
      {state.kind === "ready" && state.temporary ? (
        <p className="mt-1.5 text-sm font-semibold text-[#85450b]">이 브라우저에서는 저장할 수 없어요. 새로고침하면 사라져요.</p>
      ) : (
        <p className="mt-1.5 text-sm text-muted-foreground">
          가입 없이 이 기기에만 저장돼요.
          <br />
          브라우저 데이터를 지우면 사라져요.
        </p>
      )}
    </>
  );
}

/** 읽는 중·읽지 못함·빈 목록을 구분한다. 마지막 상품을 지워도 되돌리기가 남도록 목록(children)은 늘 그린다. */
export function BasketBody({ state, empty, children }: { state: BasketState; empty?: React.ReactNode; children: React.ReactNode }) {
  if (state.kind === "loading") return <p className="py-12 text-center text-sm text-muted-foreground">담은 상품을 불러오는 중이에요.</p>;
  if (state.kind === "failed") {
    return (
      <div className="pt-6">
        <SectionError message="담은 상품을 읽지 못했어요." onRetry={basket.refresh} />
      </div>
    );
  }
  return (
    <>
      {children}
      {state.items.length === 0 ? (
        <section className="flex flex-col items-center py-14 text-center">
          <ShoppingBasket aria-hidden="true" className="mb-4 size-15 text-primary" strokeWidth={1.75} />
          <h2 className="text-xl font-extrabold">아직 담은 상품이 없어요</h2>
          <p className="mt-1.5 text-sm text-muted-foreground">상품을 담고 한 마트에서 살 때의 합계를 비교해 보세요.</p>
          {empty}
        </section>
      ) : null}
    </>
  );
}

function OfflineNote() {
  return (
    <div role="status" className="rounded-[14px] bg-accent p-4">
      <p className="flex items-center gap-1.5 font-bold">
        <WifiOff aria-hidden="true" className="size-5 text-primary" />
        오프라인
      </p>
      <p className="mt-1 text-sm">목록은 볼 수 있어요. 연결되면 합계를 다시 계산해요.</p>
    </div>
  );
}
