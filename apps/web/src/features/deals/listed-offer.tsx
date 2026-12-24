import { ChevronRight } from "lucide-react";
import { DetailLink } from "@/features/deals/detail-link";
import { OfferRow } from "@/features/deals/price-rows";
import type { Offer } from "@/lib/consumer/deals";
import { eventHref } from "@/lib/consumer/events";

/** 상품 줄과, 행사가 있으면 그 행사로 가는 링크. 링크 안에 링크를 넣지 않으려고 줄 아래에 따로 둔다. */
export function ListedOffer({ offer, regionCode, onLeave }: { offer: Offer; regionCode: string; onLeave: () => void }) {
  const { promotion } = offer;
  return (
    <>
      <OfferRow offer={offer} regionCode={regionCode} onOpen={onLeave} />
      {promotion ? (
        <DetailLink
          href={eventHref(promotion.id, regionCode)}
          onOpen={onLeave}
          className="-mt-2 mb-1 flex min-h-11 w-fit max-w-full items-center rounded-lg text-sm font-semibold text-primary"
        >
          {/* 무엇이 열리는지가 먼저다. 자리가 모자라면 제목만 줄인다 */}
          <span className="min-w-0 truncate">‘{promotion.title}</span>
          <span className="shrink-0">’ 행사 상품 모두 보기</span>
          <ChevronRight aria-hidden="true" className="size-4 shrink-0" />
        </DetailLink>
      ) : null}
    </>
  );
}
