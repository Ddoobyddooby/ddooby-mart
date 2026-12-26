"use client";

import Link from "next/link";
import { ChevronRight, Tag } from "lucide-react";
import { useCallback } from "react";
import { SectionError } from "@/components/state/section-states";
import { OfferRow } from "@/features/deals/price-rows";
import { kstDateOf } from "@/lib/admin/kst";
import { createDealsFeed, fetchHomeDeals, type OfferPage } from "@/lib/consumer/deals";
import { cautionText } from "@/lib/consumer/offer-text";
import type { FeedOptions } from "@/lib/consumer/price-feed";
import { withRegion } from "@/lib/consumer/region";
import { usePriceFeed } from "@/lib/consumer/use-price-feed";
import { formatDateLabel } from "@/lib/date";
import { savedHome } from "@/lib/offline/saved";
import { saveOffline } from "@/lib/offline/store";

/**
 * 가격은 서버 렌더 결과에 넣지 않고 화면이 열릴 때마다 브라우저가 읽는다. 서버 렌더에 넣으면 Next가
 * 화면 단위로 보관했다가 뒤로·앞으로 가기에서 철회·종료된 가격을 그대로 되살린다(리뷰 S1-1).
 */
export function TodaysDeals({ regionCode, regionName }: { regionCode: string; regionName: string }) {
  const create = useCallback(
    (on: Pick<FeedOptions<OfferPage>, "onState" | "onRegionGone">) =>
      createDealsFeed({
        ...on,
        load: async (signal) => {
          const askedAt = Date.now();
          const result = await fetchHomeDeals(regionCode, { signal });
          if (result.kind === "ok") void saveOffline(savedHome({ code: regionCode, name: regionName }, result.page, askedAt));
          return result;
        },
      }),
    [regionCode, regionName],
  );
  const { state, start } = usePriceFeed(create);

  const page = state.kind === "ok" ? state.page : null;
  const asOf = page && kstDateOf(page.as_of);
  return (
    <section aria-labelledby="home-deals" className="px-5 pt-4">
      <div className="flex items-center justify-between">
        <h2 id="home-deals" className="text-[22px] font-extrabold">
          오늘 특가
        </h2>
        <Link
          href={withRegion("/events", regionCode)}
          className="-mr-1 flex min-h-11 items-center gap-0.5 rounded-lg px-1 text-sm font-semibold text-primary"
        >
          할인 전체
          <ChevronRight aria-hidden="true" className="size-4" />
        </Link>
      </div>
      <p className="border-b-2 border-primary pb-2.5 text-[13px] text-muted-foreground">
        {asOf ? `${formatDateLabel(asOf)} 기준 · 종료 임박순` : state.kind === "loading" ? "기준일 확인 중" : "기준일 확인 불가"}
      </p>
      {state.kind === "loading" ? (
        <p role="status" className="border-b py-8 text-center text-sm text-muted-foreground">
          불러오는 중이에요.
        </p>
      ) : page === null ? (
        <SectionError message="오늘 특가를 불러오지 못했어요." onRetry={start} />
      ) : (
        <>
          {page.items.length === 0 ? (
            <div className="border-b py-8 text-center text-sm text-muted-foreground">
              <Tag aria-hidden="true" className="mx-auto mb-2.5 size-9 text-primary" strokeWidth={1.75} />
              <p className="mb-1.5 text-[17px] font-bold text-foreground">오늘 등록된 특가가 없어요</p>
              <p>검색으로 상품 가격을 확인해 보세요.</p>
            </div>
          ) : (
            <>
              <ul className="divide-y border-b">
                {page.items.map((offer) => (
                  <li key={offer.price_id}>
                    <OfferRow offer={offer} regionCode={regionCode} />
                  </li>
                ))}
              </ul>
              <p className="mt-3.5 text-[13px] text-muted-foreground">{cautionText(page.items)}</p>
            </>
          )}
        </>
      )}
    </section>
  );
}
