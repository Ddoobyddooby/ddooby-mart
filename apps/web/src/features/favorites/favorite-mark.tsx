"use client";

import { Heart } from "lucide-react";
import { useFavoriteStores } from "@/lib/consumer/use-favorites";

/** 가격 목록의 마트 이름 옆 하트. 알려 주기만 하고 순서나 최저 표시는 바꾸지 않는다. */
export function FavoriteMark({ storeId }: { storeId: string }) {
  const state = useFavoriteStores();
  if (state.kind !== "ready" || !state.items.some((i) => i.id === storeId.toLowerCase())) return null;
  return (
    <span className="ml-1 inline-block whitespace-nowrap">
      <Heart aria-hidden="true" className="inline size-4 align-[-2px] text-primary" fill="currentColor" />
      <span className="sr-only"> 관심 마트 </span>
    </span>
  );
}
