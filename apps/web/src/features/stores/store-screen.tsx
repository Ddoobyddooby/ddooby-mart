"use client";

import { MapPin } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { ListedOffer } from "@/features/deals/listed-offer";
import { PriceListBody } from "@/features/deals/price-list-body";
import { RegularRow } from "@/features/deals/price-rows";
import { usePriceList } from "@/features/deals/use-price-list";
import { FavoriteHeading } from "@/features/favorites/favorite-heading";
import { SectionHead } from "@/features/product/price-panels";
import { storeDealsPlace, storeHref, storePricesPlace } from "@/lib/consumer/events";
import { favoriteStores } from "@/lib/consumer/favorite-store";
import { toFavoriteStore } from "@/lib/consumer/favorites";
import { NO_GUARANTEE, cautionText } from "@/lib/consumer/offer-text";
import { offerList, storePriceList } from "@/lib/consumer/price-list";
import type { Region } from "@/lib/consumer/region";
import { naverMapHref, type Store } from "@/lib/consumer/stores";

/** 휴대폰에서 일반가가 너무 아래로 밀리지 않게 할인은 조금만 먼저 보인다(claude-main 2026-12-25) */
const DEALS_FIRST = 5;

/** 마트 하나. 할인과 일반가는 따로 읽어 한쪽이 실패해도 다른 쪽은 보인다. */
export function StoreScreen({ store, region }: { store: Store; region: Region }) {
  // 할인이 위에 있어, 다 차기 전에 일반가의 보던 자리로 옮기면 다시 밀린다
  const [dealsSettled, setDealsSettled] = useState(false);
  return (
    <div className="px-5 pt-5">
      <FavoriteHeading store={favoriteStores} info={toFavoriteStore(store)} what="관심 마트" regionCode={region.code}>
        <h1 className="text-2xl leading-snug font-extrabold [overflow-wrap:anywhere]">{store.name}</h1>
        <p className="mt-1 text-[15px] text-muted-foreground [overflow-wrap:anywhere]">{store.address ?? "등록된 주소가 없어요."}</p>
      </FavoriteHeading>
      <Button asChild variant="outline" size="lg" className="mt-4 w-full border-[#a5beb3] text-primary min-[800px]:w-auto">
        <a href={naverMapHref(store, region.name)} target="_blank" rel="noopener noreferrer">
          <MapPin aria-hidden="true" className="size-5" />
          네이버 지도에서 찾기
          <span className="sr-only">(새 탭)</span>
        </a>
      </Button>
      <div className="mt-8 grid gap-y-10 lg:grid-cols-2 lg:gap-x-12">
        <Deals storeId={store.id} regionCode={region.code} onSettled={setDealsSettled} />
        <Prices storeId={store.id} regionCode={region.code} ready={dealsSettled} />
      </div>
    </div>
  );
}

function Deals({ storeId, regionCode, onSettled }: { storeId: string; regionCode: string; onSettled: (settled: true) => void }) {
  const list = useMemo(() => ({ ...offerList(regionCode, storeId), first: DEALS_FIRST }), [regionCode, storeId]);
  const view = usePriceList(list, storeDealsPlace, storeHref(storeId, regionCode));
  const settled = view.state.kind !== "loading";
  useEffect(() => {
    if (settled) onSettled(true);
  }, [settled, onSettled]);
  return (
    <section aria-labelledby="store-deals" className="min-w-0">
      <SectionHead id="store-deals" title="진행 중인 할인" note="종료 임박순" />
      <PriceListBody
        view={view}
        regionCode={regionCode}
        name="할인"
        note={(items) => `${items ? `${cautionText(items)} ` : ""}${NO_GUARANTEE}`}
        empty={{ title: "진행 중인 할인이 없어요", body: "새 할인이 확인되면 여기에 표시돼요." }}
      >
        {(offer, leave) => <ListedOffer offer={offer} regionCode={regionCode} onLeave={leave} />}
      </PriceListBody>
    </section>
  );
}

function Prices({ storeId, regionCode, ready }: { storeId: string; regionCode: string; ready: boolean }) {
  const list = useMemo(() => storePriceList(storeId), [storeId]);
  const view = usePriceList(list, storePricesPlace, storeHref(storeId, regionCode), ready);
  return (
    <section aria-labelledby="store-prices" className="min-w-0">
      <SectionHead id="store-prices" title="일반가" note="카테고리 순" />
      <PriceListBody
        view={view}
        regionCode={regionCode}
        name="일반가"
        note={() => `최근 7일 안에 확인한 가격이라 지금 매장 판매가와 다를 수 있어요. ${NO_GUARANTEE}`}
        empty={{ title: "최근에 확인한 일반가가 없어요", body: "최근 7일 안에 확인한 가격만 보여 드려요." }}
      >
        {(price, leave) => <RegularRow price={price} regionCode={regionCode} onOpen={leave} />}
      </PriceListBody>
    </section>
  );
}
