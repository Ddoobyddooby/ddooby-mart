"use client";

import Link from "next/link";
import { ChevronRight, Store as StoreIcon } from "lucide-react";
import { useMemo } from "react";
import { NoIndex } from "@/components/state/no-index";
import { Button } from "@/components/ui/button";
import { DetailLink } from "@/features/deals/detail-link";
import { PriceListBody } from "@/features/deals/price-list-body";
import { OfferRow } from "@/features/deals/price-rows";
import { usePriceList } from "@/features/deals/use-price-list";
import { eventHref, eventPlace, eventsHref, storeHref } from "@/lib/consumer/events";
import { NO_GUARANTEE, cautionText, periodText } from "@/lib/consumer/offer-text";
import { eventList } from "@/lib/consumer/price-list";

/** 행사 하나와 그 상품. 제목과 기간도 가격처럼 브라우저가 읽고, 다시 확인하는 동안 숨긴다. */
export function EventScreen({ id, regionCode }: { id: string; regionCode: string }) {
  const list = useMemo(() => eventList(id, regionCode), [id, regionCode]);
  const view = usePriceList(list, eventPlace, eventHref(id, regionCode));
  const { state, page } = view;

  if (state.kind === "error" && state.rejected) {
    return (
      <section role="alert" className="px-5 pt-20 pb-12 text-center">
        <NoIndex />
        <h1 className="text-[22px] font-bold">끝났거나 볼 수 없는 행사예요</h1>
        <p className="mt-2 mb-6 text-sm text-muted-foreground">지금 진행 중인 다른 할인을 확인해 보세요.</p>
        <Button asChild size="lg">
          <Link href={eventsHref("", regionCode)}>할인 목록 보기</Link>
        </Button>
      </section>
    );
  }
  const head = page?.head;
  return (
    <div className="mx-auto w-full max-w-[760px] px-5 pt-5">
      <h1 className="text-2xl leading-snug font-extrabold [overflow-wrap:anywhere]">{head ? head.title : "행사"}</h1>
      {head ? (
        <>
          <p className="mt-1 text-[15px] text-muted-foreground">행사 기간 {periodText(head.valid_from, head.valid_until) ?? "확인 불가"}</p>
          <DetailLink
            href={storeHref(head.store.id, regionCode)}
            className="mt-1 flex min-h-11 w-fit max-w-full items-center gap-1.5 rounded-lg font-semibold text-primary"
          >
            <StoreIcon aria-hidden="true" className="size-5 shrink-0" strokeWidth={1.75} />
            <span className="min-w-0 [overflow-wrap:anywhere]">{head.store.name}</span>
            <ChevronRight aria-hidden="true" className="size-4 shrink-0" />
          </DetailLink>
        </>
      ) : null}
      <h2 className="mt-5 border-b-2 border-primary pb-2 text-lg font-extrabold">행사 상품</h2>
      <PriceListBody
        view={view}
        regionCode={regionCode}
        name="행사 상품"
        note={(items) => `${items ? `${cautionText(items)} ` : ""}${NO_GUARANTEE}`}
        empty={{
          title: "지금 보여 줄 행사 가격이 없어요",
          body: "진행 중인 다른 할인을 확인해 보세요.",
          action: (
            <Button asChild size="lg">
              <Link href={eventsHref("", regionCode)}>할인 목록 보기</Link>
            </Button>
          ),
        }}
      >
        {(offer, leave) => <OfferRow offer={offer} regionCode={regionCode} onOpen={leave} />}
      </PriceListBody>
    </div>
  );
}
