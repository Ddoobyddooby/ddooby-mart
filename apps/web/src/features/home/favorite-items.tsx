"use client";

import { ChevronRight } from "lucide-react";
import { SectionError } from "@/components/state/section-states";
import { DetailLink } from "@/features/deals/detail-link";
import { FavoriteProductRow } from "@/features/favorites/favorite-product-row";
import { useFavoritePrices } from "@/features/favorites/use-favorite-prices";
import { PriceNote } from "@/features/search/product-row";
import { favoriteProducts } from "@/lib/consumer/favorite-store";
import { FAVORITES_SHOWN } from "@/lib/consumer/favorites";
import { favoritesHref } from "@/lib/consumer/favorites-place";
import { useOnline } from "@/lib/consumer/use-basket";
import { useFavoriteProducts } from "@/lib/consumer/use-favorites";

/** 홈의 관심 상품(최근에 저장한 5개). 저장한 상품이 없거나 아직 모르면 자리를 두지 않는다. */
export function FavoriteItems({ regionCode }: { regionCode: string }) {
  const state = useFavoriteProducts();
  const online = useOnline();
  const items = state.kind === "ready" ? state.items.slice(0, FAVORITES_SHOWN) : [];
  const { priceOf, asOf, failed, retry } = useFavoritePrices(items.map((i) => i.id), regionCode, online);
  if (state.kind === "loading" || (state.kind === "ready" && items.length === 0)) return null;
  return (
    <section aria-labelledby="home-favorites" className="px-5 pt-7 min-[800px]:pt-5">
      <div className="flex items-center justify-between border-b">
        <h2 id="home-favorites" className="text-[17px] font-bold min-[800px]:text-[19px]">
          관심 상품
        </h2>
        <DetailLink href={favoritesHref(regionCode)} aria-label="관심 목록 전체 보기" className="-mr-1 flex min-h-11 items-center gap-0.5 rounded-lg px-1 text-sm font-semibold text-primary">
          전체 보기
          <ChevronRight aria-hidden="true" className="size-4" />
        </DetailLink>
      </div>
      {state.kind === "failed" ? (
        <SectionError message="관심 상품을 읽지 못했어요." onRetry={favoriteProducts.refresh} />
      ) : (
        <>
          <ul className="divide-y border-b">
            {items.map((item) => (
              <li key={item.id}>
                <FavoriteProductRow item={item} price={priceOf(item.id)} regionCode={regionCode} />
              </li>
            ))}
          </ul>
          {!online ? (
            <p className="py-2.5 text-[13px] text-muted-foreground">오프라인이에요. 연결되면 가격을 확인해요.</p>
          ) : failed ? (
            <SectionError message="가격을 불러오지 못했어요." onRetry={retry} />
          ) : (
            <PriceNote asOf={asOf} />
          )}
        </>
      )}
    </section>
  );
}
