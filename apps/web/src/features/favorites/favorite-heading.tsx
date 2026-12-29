"use client";

import { Heart } from "lucide-react";
import { useState } from "react";
import { DetailLink } from "@/features/deals/detail-link";
import type { FavoritesStore } from "@/lib/consumer/favorite-store";
import { favoritesHref } from "@/lib/consumer/favorites-place";
import { useFavorites } from "@/lib/consumer/use-favorites";
import { cn } from "@/lib/utils";

export const HEART = "grid size-11 shrink-0 place-items-center rounded-[10px] text-primary hover:bg-accent";

type Props<I extends { id: string; name: string }> = {
  store: FavoritesStore<I>;
  info: I;
  what: "관심 상품" | "관심 마트";
  regionCode: string;
  /** 상세의 제목 */
  children: React.ReactNode;
};

/** 상세 제목과 그 옆의 하트. 저장한 것은 채운 하트, 아니면 빈 하트다. 읽기 전에는 어느 쪽이라고도 말하지 않는다. */
export function FavoriteHeading<I extends { id: string; name: string }>({ store, info, what, regionCode, children }: Props<I>) {
  const state = useFavorites(store);
  const [notice, setNotice] = useState<"added" | "full" | "failed" | null>(null);
  const known = state.kind === "ready";
  const saved = known && state.items.some((i) => i.id === info.id);
  const unit = what === "관심 상품" ? "개" : "곳";

  const toggle = async () => {
    // 화면이 다시 그려지기 전에 또 눌러도 맞게, 누른 때의 목록을 본다
    const now = store.getState();
    if (now.kind === "loading") return;
    if (now.kind === "failed") return store.refresh();
    const has = now.items.some((i) => i.id === info.id);
    setNotice(null);
    const outcome = await store.dispatch(has ? { type: "remove", id: info.id } : { type: "add", info });
    setNotice(outcome === "full" || outcome === "failed" ? outcome : has ? null : "added");
  };

  const list = (className: string) => (
    <DetailLink href={favoritesHref(regionCode)} className={cn("flex min-h-11 items-center rounded-lg font-bold", className)}>
      관심 목록 보기
    </DetailLink>
  );
  return (
    <div className="min-w-0">
      <div className="flex items-start gap-x-2">
        <div className="min-w-0 flex-1 lg:flex-initial">{children}</div>
        <button
          type="button"
          aria-label={known ? what : state.kind === "failed" ? `${what} 다시 읽기` : `${what} 확인 중`}
          aria-pressed={known ? saved : undefined}
          aria-disabled={state.kind === "loading"}
          onClick={() => void toggle()}
          className={cn(HEART, "-mr-1.5", !known && "opacity-40")}
        >
          <Heart aria-hidden="true" className="size-7" fill={saved ? "currentColor" : "none"} />
        </button>
      </div>
      <div role="status">
        {notice === "added" && saved ? (
          <div className="mt-3 rounded-xl bg-foreground px-3.5 py-1.5 text-white">
            <p className="flex min-h-11 flex-wrap items-center justify-between gap-x-3 text-[15px]">
              {what}에 저장했어요
              {list("text-[#91f3ca] focus-visible:outline-[#91f3ca]")}
            </p>
            {known && state.temporary ? <p className="pb-1.5 text-[13px]">이 브라우저에서는 저장할 수 없어요. 새로고침하면 사라져요.</p> : null}
          </div>
        ) : null}
      </div>
      {state.kind === "failed" ? <p role="alert" className="mt-2 text-[13px]">{what} 목록을 읽지 못했어요. 하트를 누르면 다시 읽어요.</p> : null}
      {notice === "full" && !saved ? (
        <div role="alert" className="mt-1 flex flex-wrap items-center gap-x-2 text-[13px]">
          {what === "관심 상품" ? "관심 상품은" : "관심 마트는"} {store.max}
          {unit}까지 저장할 수 있어요.
          {list("text-primary")}
        </div>
      ) : notice === "failed" ? (
        <p role="alert" className="mt-2 text-[13px]">
          {saved ? "빼지 못했어요." : "저장하지 못했어요."} 다시 눌러 주세요.
        </p>
      ) : null}
    </div>
  );
}
