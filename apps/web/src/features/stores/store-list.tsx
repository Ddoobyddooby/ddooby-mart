"use client";

import { ChevronRight, Store as StoreIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { DetailLink } from "@/features/deals/detail-link";
import { FavoriteMark } from "@/features/favorites/favorite-mark";
import { storeHref } from "@/lib/consumer/events";
import { favoritesOnTop } from "@/lib/consumer/favorites";
import type { Store } from "@/lib/consumer/stores";
import { useFavoriteStores } from "@/lib/consumer/use-favorites";
import { cn } from "@/lib/utils";

/** 저장소가 답하지 않아도 이만큼만 기다리고 이름순으로 보인다 */
const WAIT_MS = 1_000;
const NONE: ReadonlySet<string> = new Set();

/**
 * 관심 마트를 맨 위에 둔 마트 목록. 누르려는 순간 줄이 바뀌지 않게, 저장소를 읽을 때까지 자리만 잡아 두고
 * 한 번 정한 순서는 화면을 떠날 때까지 바꾸지 않는다. 스크립트를 쓰지 않는 곳에서는 이름순으로 바로 보인다.
 */
export function StoreList({ stores, regionCode }: { stores: Store[]; regionCode: string }) {
  const state = useFavoriteStores();
  const [top, setTop] = useState<ReadonlySet<string> | null>(null);
  if (top === null && state.kind !== "loading") setTop(state.kind === "ready" ? new Set(state.items.map((i) => i.id)) : NONE);
  useEffect(() => {
    const timer = setTimeout(() => setTop((decided) => decided ?? NONE), WAIT_MS);
    return () => clearTimeout(timer);
  }, []);
  return (
    <ul className={cn("divide-y border-b", top === null && "invisible [@media(scripting:none)]:visible")}>
      {favoritesOnTop(stores, top ?? NONE).map(({ id, name, address }) => (
        <li key={id}>
          <DetailLink href={storeHref(id, regionCode)} className="flex min-h-[68px] items-center gap-3 py-3 hover:bg-muted focus-visible:-outline-offset-3">
            <span className="grid size-11 shrink-0 place-items-center rounded-[14px] bg-accent text-primary">
              <StoreIcon aria-hidden="true" className="size-6" strokeWidth={1.75} />
            </span>
            <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
              <strong className="block text-[17px] leading-snug font-bold">
                {name}
                <FavoriteMark storeId={id} />
              </strong>
              <span className="block text-sm text-muted-foreground">{address ?? "등록된 주소가 없어요."}</span>
            </span>
            <ChevronRight aria-hidden="true" className="size-5 shrink-0 text-muted-foreground" />
          </DetailLink>
        </li>
      ))}
    </ul>
  );
}
