"use client";

import { useState, useTransition } from "react";
import Link from "next/link";
import { LoaderCircle } from "lucide-react";

import { loadMorePricesAction, type PriceListQuery } from "@/app/admin/price-actions";
import { PriceAmounts, PriceFacts, PriceStateBadge, PriceTypeTag } from "@/components/admin/prices/price-display";
import { Button } from "@/components/ui/button";
import type { Page } from "@/lib/admin/catalog";
import { mergeById } from "@/lib/admin/list-state";
import type { PriceRecord } from "@/lib/admin/prices";

/** 가격 목록 + '더 보기'(게시 시각 최신순, 계약 D). 변경은 상세에서 한다. */
export function PriceList({ initialPage, query }: { initialPage: Page<PriceRecord>; query: PriceListQuery }) {
  const [items, setItems] = useState(initialPage.items);
  const [cursor, setCursor] = useState(initialPage.nextCursor);
  const [error, setError] = useState<string | null>(null);
  const [loading, startLoading] = useTransition();

  function loadMore() {
    if (!cursor) return;
    setError(null);
    startLoading(async () => {
      const result = await loadMorePricesAction(query, cursor);
      if (!result.ok) return setError(result.message);
      setItems((current) => mergeById(current, result.page.items));
      setCursor(result.page.nextCursor);
    });
  }

  if (items.length === 0) {
    return (
      <p className="rounded-xl border border-dashed bg-surface px-4 py-10 text-center text-sm text-muted-foreground">
        {query.state === "current" ? "조건에 맞는 현재 가격이 없어요. '전체'를 누르면 정정·철회된 기록도 볼 수 있어요." : "조건에 맞는 가격 기록이 없어요."}
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <ul className="flex flex-col gap-3" aria-label="가격 목록">
        {items.map((record) => (
          <li key={record.id} className={record.state === "CURRENT" ? "rounded-xl border bg-surface p-4" : "rounded-xl border border-dashed bg-muted/40 p-4"}>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="min-w-0 font-bold [overflow-wrap:anywhere]">
                <Link href={`/admin/prices/${record.id}`} className="underline-offset-4 hover:underline">
                  {record.productName}
                </Link>
              </h2>
              <PriceTypeTag record={record} />
              <PriceStateBadge state={record.state} />
            </div>
            <div className="mt-1">
              <PriceAmounts record={record} />
            </div>
            <PriceFacts record={record} />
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
