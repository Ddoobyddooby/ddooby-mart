"use client";

import { ChevronRight, Heart, Store as StoreIcon, WifiOff } from "lucide-react";
import Link from "next/link";
import { useEffect } from "react";
import { SectionError } from "@/components/state/section-states";
import { useUndo } from "@/components/state/use-undo";
import { Button } from "@/components/ui/button";
import { DetailLink } from "@/features/deals/detail-link";
import { HEART } from "@/features/favorites/favorite-heading";
import { FavoriteProductRow } from "@/features/favorites/favorite-product-row";
import { useFavoritePrices } from "@/features/favorites/use-favorite-prices";
import { SectionHead } from "@/features/product/price-panels";
import { PriceNote } from "@/features/search/product-row";
import { storeHref } from "@/lib/consumer/events";
import { favoriteProducts, favoriteStores, type FavoritesStore } from "@/lib/consumer/favorite-store";
import { splitStores, toFavoriteStore, type Favorite, type FavoriteStore } from "@/lib/consumer/favorites";
import { withRegion } from "@/lib/consumer/region";
import type { Store } from "@/lib/consumer/stores";
import { useOnline } from "@/lib/consumer/use-basket";
import { useFavoriteProducts, useFavoriteStores } from "@/lib/consumer/use-favorites";

/**
 * 관심 상품과 관심 마트(T34). `stores`는 이 지역의 마트 목록이고 읽지 못했으면 null이다.
 * `blocked`: 지역을 확인할 수 없어 가격 대신 보일 안내. 저장한 이름은 지역과 상관없이 보인다.
 */
export function FavoritesScreen({ regionCode, stores, blocked }: { regionCode: string; stores: Store[] | null; blocked?: React.ReactNode }) {
  const online = useOnline();
  return (
    <div className="px-5 pt-6 max-[365px]:px-3.5">
      <FavoritesTitle />
      {online ? blocked : <OfflineNote />}
      <div className="mt-7 grid gap-y-10 min-[800px]:grid-cols-[1.3fr_1fr] min-[800px]:items-start min-[800px]:gap-x-12">
        <FavoriteProducts regionCode={regionCode} priced={online && !blocked} />
        <FavoriteStores regionCode={regionCode} stores={stores} checked={online && !blocked} />
      </div>
    </div>
  );
}

/** 오프라인 화면의 관심 목록. 이름만 보이고, 이 문서에서는 화면 전환을 쓰지 않으므로 링크도 없다. */
export function OfflineFavorites({ regionCode }: { regionCode: string }) {
  return (
    <>
      <FavoritesTitle />
      <div className="mt-7 grid gap-y-10">
        <FavoriteProducts regionCode={regionCode} priced={false} linked={false} />
        <FavoriteStores regionCode={regionCode} stores={null} checked={false} linked={false} />
      </div>
    </>
  );
}

function FavoritesTitle() {
  const [products, stores] = [useFavoriteProducts(), useFavoriteStores()];
  const temporary = [products, stores].some((s) => s.kind === "ready" && s.temporary);
  return (
    <>
      <h1 className="text-[25px] leading-snug font-extrabold tracking-tight">관심 목록</h1>
      {temporary ? (
        <p className="mt-1.5 text-sm font-semibold text-[#85450b]">이 브라우저에서는 저장할 수 없어요. 새로고침하면 사라져요.</p>
      ) : (
        <p className="mt-1.5 text-sm text-muted-foreground">
          가입 없이 이 기기에만 저장돼요.
          <br />
          브라우저 데이터를 지우면 사라져요.
        </p>
      )}
    </>
  );
}

function FavoriteProducts({ regionCode, priced, linked = true }: { regionCode: string; priced: boolean; linked?: boolean }) {
  const state = useFavoriteProducts();
  const items = state.kind === "ready" ? state.items : [];
  const { priceOf, asOf, failed, loading, retry } = useFavoritePrices(items.map((i) => i.id), regionCode, priced);
  const some = items.length > 0;
  return (
    <section aria-labelledby="favorite-products" className="min-w-0">
      <SectionHead id="favorite-products" title="관심 상품" note={some ? `${items.length}개` : undefined} />
      <p role="status" className="sr-only">
        {!priced || !some ? "" : loading ? "가격을 불러오는 중이에요." : failed ? "" : "가격을 확인했어요."}
      </p>
      {state.kind === "loading" ? (
        <Loading>관심 상품을 불러오는 중이에요.</Loading>
      ) : state.kind === "failed" ? (
        <SectionError message="관심 상품을 읽지 못했어요." onRetry={favoriteProducts.refresh} />
      ) : (
        <>
          {!priced || !some ? null : failed ? <SectionError message="가격을 불러오지 못했어요." onRetry={retry} /> : <PriceNote asOf={asOf} />}
          <RemovableList store={favoriteProducts} items={items} what="관심 상품" full="50개가 차서 되돌릴 수 없어요.">
            {(item) => <FavoriteProductRow item={item} price={priceOf(item.id)} regionCode={linked ? regionCode : null} />}
          </RemovableList>
          {some ? null : (
            <Empty title="아직 저장한 상품이 없어요" body="상품 화면에서 이름 옆 하트를 누르면 여기에 모여요." href={linked ? withRegion("/search", regionCode) : null} action="상품 찾기" />
          )}
        </>
      )}
    </section>
  );
}

function FavoriteStores({ regionCode, stores, checked, linked = true }: { regionCode: string; stores: Store[] | null; checked: boolean; linked?: boolean }) {
  const state = useFavoriteStores();
  const ready = state.kind === "ready";
  useEffect(() => {
    if (ready && stores) void favoriteStores.describe(stores.map(toFavoriteStore));
  }, [ready, stores]);

  const items = ready ? state.items : [];
  const { here, gone, elsewhere } = splitStores(items, regionCode, checked ? stores : null);
  return (
    <section aria-labelledby="favorite-stores" className="min-w-0">
      <SectionHead id="favorite-stores" title="관심 마트" note={here.length > 0 ? `${here.length}곳` : undefined} />
      {state.kind === "loading" ? (
        <Loading>관심 마트를 불러오는 중이에요.</Loading>
      ) : state.kind === "failed" ? (
        <SectionError message="관심 마트를 읽지 못했어요." onRetry={favoriteStores.refresh} />
      ) : (
        <>
          {checked && stores === null && here.length > 0 ? <SectionError message="마트 목록을 불러오지 못해 지금 볼 수 있는 마트인지 확인하지 못했어요." /> : null}
          <RemovableList store={favoriteStores} items={here} what="관심 마트" full="20곳이 차서 되돌릴 수 없어요.">
            {(item) => <StoreRow item={item} gone={gone.has(item.id)} href={linked ? storeHref(item.id, regionCode) : null} />}
          </RemovableList>
          {here.length > 0 ? null : (
            <Empty
              title={elsewhere > 0 ? "이 지역에 저장한 마트가 없어요" : "아직 저장한 마트가 없어요"}
              body="마트 화면에서 이름 옆 하트를 누르면 여기에 모여요."
              href={linked ? withRegion("/stores", regionCode) : null}
              action="마트 보기"
            />
          )}
          {elsewhere > 0 ? (
            <p className="mt-3 text-[13px] text-muted-foreground">다른 지역에 저장한 마트가 {elsewhere}곳 더 있어요. 지역을 바꾸면 볼 수 있어요.</p>
          ) : null}
        </>
      )}
    </section>
  );
}

function StoreRow({ item: { name, address }, gone, href }: { item: FavoriteStore; gone: boolean; href: string | null }) {
  const body = (
    <>
      <span className="grid size-11 shrink-0 place-items-center rounded-[14px] bg-accent text-primary">
        <StoreIcon aria-hidden="true" className="size-6" strokeWidth={1.75} />
      </span>
      <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
        <strong className="block text-[17px] leading-snug font-bold">{name}</strong>
        <span className="block text-sm text-muted-foreground">{address ?? "등록된 주소가 없어요."}</span>
        {gone ? <span className="mt-1 block text-[13px] font-semibold text-[#85450b]">지금 볼 수 없는 마트예요.</span> : null}
      </span>
    </>
  );
  const row = "flex min-h-[68px] items-center gap-3 py-3";
  if (gone || href === null) return <div className={row}>{body}</div>;
  return (
    <DetailLink href={href} className={`${row} hover:bg-muted focus-visible:-outline-offset-3`}>
      {body}
      <ChevronRight aria-hidden="true" className="size-5 shrink-0 text-muted-foreground" />
    </DetailLink>
  );
}

/** 줄마다 하트를 두고, 누르면 그 자리에서 빼고 되돌릴 수 있게 한다. */
function RemovableList<I extends { id: string; name: string }>({
  store,
  items,
  what,
  full,
  children,
}: {
  store: FavoritesStore<I>;
  items: Favorite<I>[];
  what: string;
  full: string;
  children: (item: Favorite<I>) => React.ReactNode;
}) {
  const buttonId = (id: string) => `favorite-${id}`;
  const { gone, undoRow, spoken, failure, remove } = useUndo<Favorite<I>>({
    items,
    idOf: (item) => item.id,
    buttonId,
    remove: (item) => store.dispatch({ type: "remove", id: item.id }),
    restore: (item) => store.dispatch({ type: "restore", item }),
    texts: { removed: "뺐어요", removeFailed: "빼지 못했어요. 다시 눌러 주세요.", full },
  });
  const rows = items.map((item) => (
    <li key={item.id} className="flex items-center gap-x-1 border-b">
      <div className="min-w-0 flex-1">{children(item)}</div>
      <button type="button" id={buttonId(item.id)} aria-label={`${item.name} ${what}`} aria-pressed="true" onClick={() => void remove(item)} className={`${HEART} -mr-2.5`}>
        <Heart aria-hidden="true" className="size-6" fill="currentColor" />
      </button>
    </li>
  ));
  // 최근에 저장한 것이 위다
  if (gone && undoRow) rows.splice(items.filter((i) => i.position > gone.position).length, 0, undoRow);
  return (
    <>
      <p role="status" className="sr-only">
        {spoken}
      </p>
      {failure ? (
        <p role="alert" className="mt-2.5 text-sm font-semibold text-[#85450b]">
          {failure}
        </p>
      ) : null}
      {rows.length > 0 ? <ul aria-label={what}>{rows}</ul> : null}
    </>
  );
}

const Loading = ({ children }: { children: React.ReactNode }) => <p className="py-10 text-center text-sm text-muted-foreground">{children}</p>;

function Empty({ title, body, href, action }: { title: string; body: string; href: string | null; action: string }) {
  return (
    <div className="flex flex-col items-center border-b py-9 text-center">
      <Heart aria-hidden="true" className="mb-2.5 size-9 text-primary" strokeWidth={1.75} />
      <p className="text-[17px] font-bold">{title}</p>
      <p className="mt-1 text-sm text-muted-foreground">{body}</p>
      {href ? (
        <Button asChild variant="outline" size="lg" className="mt-4">
          <Link href={href}>{action}</Link>
        </Button>
      ) : null}
    </div>
  );
}

function OfflineNote() {
  return (
    <div role="status" className="mt-5 rounded-[14px] bg-accent p-4">
      <p className="flex items-center gap-1.5 font-bold">
        <WifiOff aria-hidden="true" className="size-5 text-primary" />
        오프라인
      </p>
      <p className="mt-1 text-sm">저장한 이름은 볼 수 있어요. 연결되면 가격을 다시 확인해요.</p>
    </div>
  );
}
