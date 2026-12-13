"use client";

import { useState, useTransition } from "react";
import Link from "next/link";
import { Images, LoaderCircle } from "lucide-react";

import { loadMoreCollectionsAction } from "@/app/admin/collection-actions";
import { CollectionStatusBadge, CollectionTypeTag } from "@/components/admin/collections/collection-display";
import { Button } from "@/components/ui/button";
import type { CollectionPage } from "@/lib/admin/collections";
import type { CollectionListQuery } from "@/lib/admin/collections-server";
import { formatKstDateTime } from "@/lib/admin/kst";
import { mergeById } from "@/lib/admin/list-state";

/** 수집 목록 + '더 보기'(만든 시각 최신순, contract 5.5.2). 이어 올리기·취소는 상세에서 한다. */
export function CollectionList({ initialPage, query }: { initialPage: CollectionPage; query: CollectionListQuery }) {
  const [items, setItems] = useState(initialPage.items);
  const [cursor, setCursor] = useState(initialPage.next_cursor);
  const [error, setError] = useState<string | null>(null);
  const [loading, startLoading] = useTransition();

  function loadMore() {
    if (!cursor) return;
    setError(null);
    startLoading(async () => {
      const result = await loadMoreCollectionsAction(query, cursor);
      if (!result.ok) return setError(result.message);
      setItems((current) => mergeById(current, result.page.items));
      setCursor(result.page.next_cursor);
    });
  }

  if (items.length === 0) {
    return (
      <div className="rounded-xl border border-dashed bg-surface px-4 py-10 text-center">
        <Images aria-hidden className="mx-auto size-8 text-muted-foreground" />
        <p className="mt-2 text-sm text-muted-foreground">조건에 맞는 수집이 없어요.</p>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <ul className="flex flex-col gap-3" aria-label="수집 목록">
        {items.map((item) => (
          <li key={item.id} className={item.status === "CANCELLED" ? "rounded-xl border border-dashed bg-muted/40 p-4" : "rounded-xl border bg-surface p-4"}>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="min-w-0 font-bold [overflow-wrap:anywhere]">
                <Link href={`/admin/collections/${item.id}`} className="underline-offset-4 hover:underline">
                  {item.store_name}
                </Link>
              </h2>
              <CollectionTypeTag type={item.collection_type} />
              <CollectionStatusBadge status={item.status} />
            </div>
            <dl className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted-foreground">
              <div className="flex gap-1">
                <dt>사진</dt>
                <dd className="font-medium text-foreground">
                  {item.status === "UPLOADING" ? `${item.verified_count}/${item.image_count}장 확인` : `${item.image_count}장`}
                </dd>
              </div>
              <div className="flex gap-1">
                <dt>{item.uploaded_at ? "올린 시각" : "만든 시각"}</dt>
                <dd>{formatKstDateTime(item.uploaded_at ?? item.created_at) ?? "확인 불가"}</dd>
              </div>
              {item.created_by_name ? (
                <div className="flex gap-1">
                  <dt>올린 사람</dt>
                  <dd>{item.created_by_name}</dd>
                </div>
              ) : null}
            </dl>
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
