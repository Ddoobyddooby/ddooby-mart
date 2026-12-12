"use client";

import { useState, useTransition } from "react";
import Link from "next/link";
import { LoaderCircle } from "lucide-react";

import { loadMorePromotionsAction } from "@/app/admin/price-actions";
import { PeriodBadge, PromotionBadges } from "@/components/admin/prices/promotion-display";
import { Button } from "@/components/ui/button";
import type { ActiveFilter, Page } from "@/lib/admin/catalog";
import { mergeById } from "@/lib/admin/list-state";
import { SOURCE_TYPE_LABELS, type Promotion } from "@/lib/admin/prices";

export function PromotionList({
  initialPage,
  options,
}: {
  initialPage: Page<Promotion>;
  options: { storeId?: string; filter: ActiveFilter; current?: boolean };
}) {
  const [items, setItems] = useState(initialPage.items);
  const [cursor, setCursor] = useState(initialPage.nextCursor);
  const [error, setError] = useState<string | null>(null);
  const [loading, startLoading] = useTransition();

  function loadMore() {
    if (!cursor) return;
    setError(null);
    startLoading(async () => {
      const result = await loadMorePromotionsAction(options, cursor);
      if (!result.ok) return setError(result.message);
      setItems((current) => mergeById(current, result.page.items));
      setCursor(result.page.nextCursor);
    });
  }

  if (items.length === 0) {
    return <p className="rounded-xl border border-dashed bg-surface px-4 py-10 text-center text-sm text-muted-foreground">조건에 맞는 행사가 없어요.</p>;
  }

  return (
    <div className="flex flex-col gap-4">
      <ul className="flex flex-col gap-3" aria-label="행사 목록">
        {items.map((promotion) => (
          <li key={promotion.id} className="rounded-xl border bg-surface p-4">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="min-w-0 font-bold [overflow-wrap:anywhere]">
                <Link href={`/admin/promotions/${promotion.id}`} className="underline-offset-4 hover:underline">
                  {promotion.title}
                </Link>
              </h2>
              <PromotionBadges promotion={promotion} />
            </div>
            <div className="mt-1 flex flex-col gap-1 text-sm text-muted-foreground">
              <PeriodBadge promotion={promotion} />
              <p className="[overflow-wrap:anywhere]">
                {promotion.storeName} · {SOURCE_TYPE_LABELS[promotion.sourceType]} · {promotion.sourceLabel} · 현재 가격 {promotion.currentPriceCount}개
              </p>
            </div>
          </li>
        ))}
      </ul>
      {cursor ? (
        <div className="flex justify-center">
          <Button type="button" variant="outline" onClick={loadMore} disabled={loading} aria-busy={loading}>
            {loading ? (
              <>
                <LoaderCircle aria-hidden className="animate-spin" />
                불러오는 중…
              </>
            ) : (
              "더 보기"
            )}
          </Button>
        </div>
      ) : null}
      {error ? (
        <p role="alert" className="text-center text-sm font-medium text-red-700">
          {error}
        </p>
      ) : null}
    </div>
  );
}
