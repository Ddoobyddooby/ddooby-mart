"use client";

import { useSearchParams } from "next/navigation";
import { useMemo } from "react";
import { SectionError } from "@/components/state/section-states";
import { Button } from "@/components/ui/button";
import { ListedOffer } from "@/features/deals/listed-offer";
import { PriceListBody } from "@/features/deals/price-list-body";
import { usePriceList } from "@/features/deals/use-price-list";
import { kstDateOf } from "@/lib/admin/kst";
import { STORE_PARAM, eventsHref, eventsPlace } from "@/lib/consumer/events";
import { NO_GUARANTEE, cautionText } from "@/lib/consumer/offer-text";
import { offerList } from "@/lib/consumer/price-list";
import type { Store } from "@/lib/consumer/stores";
import { formatDateLabel } from "@/lib/date";
import { cn } from "@/lib/utils";

/** 할인 목록. 고른 마트는 주소(?store=)가 기준이다. stores가 null이면 마트 목록을 읽지 못한 것 */
export function EventsScreen({ stores, regionCode }: { stores: Pick<Store, "id" | "name">[] | null; regionCode: string }) {
  const wanted = useSearchParams().get(STORE_PARAM) ?? "";
  // 이 지역에 없는 마트면 전체를 보여 준다. 목록을 읽지 못했으면 없다고 단정하지 않는다
  const unknown = wanted !== "" && stores !== null && !stores.some((s) => s.id === wanted);
  const store = unknown ? "" : wanted;
  const list = useMemo(() => offerList(regionCode, store), [regionCode, store]);
  const view = usePriceList(list, eventsPlace, eventsHref(wanted, regionCode));
  const { state, page } = view;
  const asOf = page && kstDateOf(page.as_of);

  // 지역과 마트 목록은 그대로라 서버에 화면을 다시 묻지 않고 주소만 바꾼다(open-search.ts와 같은 방식)
  const pick = (id: string) => {
    const href = eventsHref(id, regionCode);
    if (href !== window.location.pathname + window.location.search) window.history.pushState(null, "", href);
  };

  return (
    <div className="mx-auto w-full max-w-[760px] px-5 pt-4">
      <h1 className="text-[22px] font-extrabold">진행 중인 할인</h1>
      <p className="text-[13px] text-muted-foreground">
        {asOf ? `${formatDateLabel(asOf)} 기준 · 종료 임박순` : state.kind === "error" ? "기준일 확인 불가" : "기준일 확인 중 · 종료 임박순"}
      </p>
      {stores === null ? <SectionError message="마트 목록을 불러오지 못했어요." /> : null}
      {stores?.length || (stores === null && wanted) ? (
        <div role="group" aria-label="마트 선택" className="mt-3 flex flex-wrap gap-2">
          {[{ id: "", name: "전체" }, ...(stores ?? [{ id: wanted, name: "고른 마트" }])].map(({ id, name }) => (
            <button
              key={id}
              type="button"
              aria-pressed={id === store}
              onClick={() => pick(id)}
              className={cn(
                "min-h-11 min-w-14 max-w-full rounded-lg border px-3.5 py-2 text-left text-[15px] font-semibold [overflow-wrap:anywhere]",
                id === store ? "border-primary bg-primary text-primary-foreground" : "bg-surface hover:bg-accent",
              )}
            >
              {name}
            </button>
          ))}
        </div>
      ) : null}
      <p role="status" className="mt-3 rounded-lg bg-muted px-3.5 py-2.5 text-sm empty:hidden">
        {unknown ? "이 지역에서 찾을 수 없는 마트예요. 전체 할인을 보여 드려요." : ""}
      </p>
      <h2 className="sr-only">할인 상품</h2>
      <div className="mt-3 border-t-2 border-primary">
        <PriceListBody
          view={view}
          regionCode={regionCode}
          name="할인"
          note={(items) => `${items ? `${cautionText(items)} ` : ""}${NO_GUARANTEE}`}
          empty={
            store
              ? {
                  title: "이 마트에 진행 중인 할인이 없어요",
                  body: "다른 마트의 할인을 확인해 보세요.",
                  action: (
                    <Button type="button" size="lg" onClick={() => pick("")}>
                      전체 할인 보기
                    </Button>
                  ),
                }
              : { title: "진행 중인 할인이 없어요", body: "검색으로 상품 가격을 확인해 보세요." }
          }
        >
          {(offer, leave) => <ListedOffer offer={offer} regionCode={regionCode} onLeave={leave} />}
        </PriceListBody>
      </div>
    </div>
  );
}
