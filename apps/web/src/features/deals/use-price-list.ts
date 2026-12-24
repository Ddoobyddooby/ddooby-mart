"use client";

import { useCallback, useEffect, useRef } from "react";
import type { ListPlaceStore } from "@/lib/consumer/list-place";
import type { FeedOptions } from "@/lib/consumer/price-feed";
import { createPriceListFeed, type PendingRow, type PriceList, type PricePage } from "@/lib/consumer/price-list";
import { usePriceFeed } from "@/lib/consumer/use-price-feed";

type Row = PendingRow & { display_until: string };

/**
 * 더 보기와 뒤로 가기가 되는 가격 목록. `list`는 useMemo로 감싸 넘기고, `placeKey`는 지금 주소(events.ts의 hrefOf)와 같아야 한다.
 * `ready`가 false면 보던 자리로 옮기는 일을 미룬다(위쪽 목록이 늦게 차면 자리가 밀린다).
 */
export function usePriceList<T extends Row, H>(list: PriceList<T, H>, place: ListPlaceStore, placeKey: string, ready = true) {
  const create = useCallback(
    (on: Pick<FeedOptions<PricePage<T, H>, PendingRow[]>, "onState" | "onRegionGone">) => createPriceListFeed(list, place, placeKey, on),
    [list, place, placeKey],
  );
  const { state, start, more } = usePriceFeed(create);

  // 더 보기를 누른 자리에 새 상품이 들어온다. 키보드·스크린리더도 거기서 이어 가게 한다
  const listRef = useRef<HTMLUListElement>(null);
  const continueFrom = useRef<number | null>(null);
  useEffect(() => {
    if (state.kind === "ok" && state.more === "loading") return;
    const index = continueFrom.current;
    continueFrom.current = null;
    if (index === null || state.kind !== "ok" || state.more !== "idle") return;
    listRef.current?.children[index]?.querySelector("a")?.focus({ preventScroll: true });
  }, [state]);

  // 불러온 개수를 방문 기록에 남기고, 뒤로 왔을 때 처음 한 번만 연 상품으로 돌아간다
  const arrivedFor = useRef<unknown>(null);
  const returning = useRef<string | null>(null);
  useEffect(() => {
    if (state.kind !== "ok") return;
    const { items } = state.page;
    const opened = place.read(placeKey)?.opened ?? null;
    if (arrivedFor.current !== create) {
      arrivedFor.current = create;
      returning.current = opened;
    }
    const target = returning.current;
    if (target === null || !ready) return place.save(placeKey, { count: items.length, opened });
    returning.current = null;
    place.save(placeKey, { count: items.length, opened: null });
    // 그사이 다른 곳을 쓰고 있거나 그 상품이 목록에서 빠졌으면 움직이지 않는다
    if (document.activeElement !== document.body) return;
    const link = listRef.current?.children[items.findIndex((item) => item.price_id === target)]?.querySelector("a");
    link?.focus({ preventScroll: true });
    link?.scrollIntoView({ block: "center" });
  }, [state, place, placeKey, create, ready]);

  const page = state.kind === "ok" ? state.page : null;
  const rows: (T | PendingRow)[] = page?.items ?? (state.kind === "loading" ? (state.outline ?? []) : []);
  return {
    state,
    page,
    rows,
    start,
    listRef,
    loadMore() {
      if (state.kind !== "ok" || state.more === "loading") return;
      continueFrom.current = state.page.items.length;
      more();
    },
    /** 이 줄에서 다른 화면으로 떠난다 */
    leaveFrom: (priceId: string) => place.save(placeKey, { count: rows.length, opened: priceId }),
  };
}

export type PriceListView<T extends Row, H> = ReturnType<typeof usePriceList<T, H>>;
