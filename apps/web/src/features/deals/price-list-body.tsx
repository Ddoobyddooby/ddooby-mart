"use client";

import { PendingPriceRow } from "@/features/deals/price-rows";
import type { PriceListView } from "@/features/deals/use-price-list";
import { SectionError } from "@/components/state/section-states";
import { Button } from "@/components/ui/button";
import type { PendingRow } from "@/lib/consumer/price-list";

type Row = PendingRow & { display_until: string };

/** 가격 목록의 본문: 불러오는 중, 실패, 없음, 줄, 더 보기. 제목은 부르는 쪽이 둔다. */
export function PriceListBody<T extends Row, H>({
  view,
  regionCode,
  name,
  note,
  empty,
  children,
}: {
  view: PriceListView<T, H>;
  regionCode: string;
  /** 안내에 쓰는 이름. 예: "할인" */
  name: string;
  /** 줄 위의 안내. 가격을 다시 확인하는 동안에는 page가 null */
  note: (items: readonly T[] | null) => string;
  empty: { title: string; body: string; action?: React.ReactNode };
  children: (item: T, leave: () => void) => React.ReactNode;
}) {
  const { state, page, rows, start, listRef, loadMore, leaveFrom } = view;
  const isEmpty = page?.items.length === 0;
  return (
    <>
      <p className="sr-only" role="status">
        {state.kind === "loading"
          ? `${name} 불러오는 중이에요.`
          : page
            ? isEmpty
              ? empty.title
              : `${name} ${page.items.length}개를 표시했어요.${page.next_cursor ? " 더 볼 상품이 있어요." : ""}`
            : ""}
      </p>
      {state.kind === "error" ? (
        <SectionError message={`${name} 정보를 불러오지 못했어요.`} onRetry={start} />
      ) : isEmpty ? (
        <div className="border-b px-2 py-9 text-center text-sm text-muted-foreground">
          <p className="mb-1.5 text-[17px] font-bold text-foreground">{empty.title}</p>
          <p>{empty.body}</p>
          {empty.action ? <div className="mt-5">{empty.action}</div> : null}
        </div>
      ) : (
        <>
          <p className="py-2.5 text-[13px] text-muted-foreground">{note(page && page.items)}</p>
          {rows.length === 0 ? (
            <p className="border-y py-8 text-center text-sm text-muted-foreground">불러오는 중이에요.</p>
          ) : (
            <ul ref={listRef} className="divide-y border-y">
              {rows.map((row) => (
                <li key={row.price_id}>
                  {page ? (
                    children(row as T, () => leaveFrom(row.price_id))
                  ) : (
                    <PendingPriceRow row={row} regionCode={regionCode} onOpen={() => leaveFrom(row.price_id)} />
                  )}
                </li>
              ))}
            </ul>
          )}
          {state.kind === "ok" && state.more === "error" ? (
            <p role="alert" className="mt-4 text-center text-sm">
              더 불러오지 못했어요. 다시 눌러 주세요.
            </p>
          ) : null}
          {state.kind === "ok" && state.page.next_cursor ? (
            <Button
              type="button"
              variant="outline"
              size="lg"
              className="mt-4 w-full"
              aria-label={state.more === "loading" ? undefined : `${name} 더 보기`}
              aria-disabled={state.more === "loading"}
              onClick={loadMore}
            >
              {state.more === "loading" ? "불러오는 중" : "더 보기"}
            </Button>
          ) : null}
        </>
      )}
    </>
  );
}
