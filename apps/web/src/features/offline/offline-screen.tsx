"use client";

import { ChevronRight, Heart, ShoppingBasket, WifiOff, type LucideIcon } from "lucide-react";
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { CategoryArt } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { BasketList } from "@/features/basket/basket-list";
import { BasketBody, BasketTitle } from "@/features/basket/basket-screen";
import { OfflineFavorites } from "@/features/favorites/favorites-screen";
import { OfferBody } from "@/features/deals/price-rows";
import { PriceRow, SectionHead } from "@/features/product/price-panels";
import { ProductHead } from "@/features/product/product-head";
import { formatKstDateTime } from "@/lib/kst";
import { BASKET_PATH, basketHref } from "@/lib/consumer/basket-place";
import { FAVORITES_PATH, favoritesHref } from "@/lib/consumer/favorites-place";
import { productText } from "@/lib/consumer/offer-text";
import { stopwatch } from "@/lib/consumer/price-feed";
import { REGION_PARAM, requestedRegion, withRegion } from "@/lib/consumer/region";
import { useBasket } from "@/lib/consumer/use-basket";
import { useFavoriteProducts, useFavoriteStores } from "@/lib/consumer/use-favorites";
import { askedProduct, visibleAt, type Saved, type SavedHome, type SavedProduct, type Visible, type VisibleProduct } from "@/lib/offline/saved";
import { readOffline } from "@/lib/offline/store";

const noChange = () => () => {};
const MAX_DELAY_MS = 24 * 60 * 60 * 1000;
/** 이 문서의 라우터는 /offline을 그렸다고 알고 있어 화면 전환(Link)을 쓰지 않는다. 모든 이동은 문서를 새로 연다. */
const productHref = (s: SavedProduct) => withRegion(`/products/${s.product.id}`, s.region.code);

/** 저장한 가격을 읽고, 기한이 되면 열어 둔 채로도 숨긴다. null: 읽는 중 */
function useSaved() {
  const [view, setView] = useState<{ visible: Visible; readable: boolean } | null>(null);
  useEffect(() => {
    let saved: Saved[] = [];
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    // 열어 둔 동안 시계를 되돌려도 기한이 늘어나지 않게 한다
    const [openedAt, elapsed] = [Date.now(), stopwatch()];
    const show = (readable: boolean) => {
      clearTimeout(timer);
      const now = openedAt + elapsed();
      const visible = visibleAt(saved, now);
      setView({ visible, readable });
      if (visible.nextAt !== Infinity) timer = setTimeout(() => show(readable), Math.min(Math.max(visible.nextAt - now, 0) + 1, MAX_DELAY_MS));
    };
    const read = async () => {
      if (saved.length > 0) show(true); // 멈춰 있던 화면: 지난 것부터 지우고 다시 읽는다
      const result = await readOffline();
      if (stopped) return;
      saved = result.ok ? result.value : [];
      show(result.ok);
    };
    const onVisible = () => document.visibilityState === "visible" && void read();
    void read();
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("pageshow", onVisible);
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("pageshow", onVisible);
    };
  }, []);
  return view;
}

export function OfflineScreen() {
  const view = useSaved();
  const [online, setOnline] = useState(false);
  useEffect(() => {
    const [on, off] = [() => setOnline(true), () => setOnline(false)];
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => {
      window.removeEventListener("online", on);
      window.removeEventListener("offline", off);
    };
  }, []);
  // 주소는 그대로이므로 새로 열면 보려던 화면이 나온다
  // 서버가 그린 화면에는 주소가 없으므로 붙은 뒤에 읽는다
  const path = useSyncExternalStore(noChange, () => location.pathname, () => null);
  const [basketAsked, favoritesAsked] = [path === BASKET_PATH, path === FAVORITES_PATH];
  const retry = useCallback(() => (location.pathname === "/offline" ? location.replace("/") : location.reload()), []);

  return (
    <>
      <header className="bg-header px-5 pt-6 pb-5">
        <div className="mx-auto max-w-[640px]">
          <p className="flex items-center gap-2 text-[21px] font-extrabold">
            <WifiOff aria-hidden="true" className="size-6 shrink-0 text-primary" />
            <span role="status">{online ? "인터넷에 다시 연결됐어요" : "인터넷에 연결할 수 없어요"}</span>
          </p>
          <p className="mt-1.5 text-sm">
            {online ? "보려던 화면을 열어 지금 가격을 확인해 주세요." : basketAsked
                ? "담은 상품은 볼 수 있어요. 마트별 합계는 연결되면 다시 계산해요."
                : favoritesAsked
                  ? "저장한 이름은 볼 수 있어요. 가격은 연결되면 다시 확인해요."
                  : "저장해 둔 가격만 볼 수 있어요. 가격 비교·검색·바코드 스캔은 인터넷이 필요해요."}
          </p>
          <Button type="button" variant={online ? "default" : "outline"} size="lg" className="mt-4 w-full" onClick={retry}>
            {online ? "보려던 화면 열기" : "다시 연결하기"}
          </Button>
        </div>
      </header>
      <main className="mx-auto w-full max-w-[680px] px-5">
        {basketAsked ? <BasketView /> : favoritesAsked ? <FavoritesView /> : view ? <SavedBody {...view} /> : <p className="py-10 text-center text-sm text-muted-foreground">저장한 가격을 찾고 있어요.</p>}
      </main>
    </>
  );
}

/** 담은 상품. 가격은 저장하지 않으므로 합계 자리가 없다. */
function BasketView() {
  const state = useBasket();
  return (
    <div className="pt-6">
      <BasketTitle state={state} />
      <BasketBody state={state}>
        <div className="mt-6">
          <BasketList items={state.kind === "ready" ? state.items : []} />
        </div>
      </BasketBody>
      <ToSaved />
    </div>
  );
}

/** 관심 상품과 마트의 이름. 가격은 저장하지 않는다. */
function FavoritesView() {
  return (
    <div className="pt-6">
      <OfflineFavorites regionCode={askedRegion()} />
      <ToSaved />
    </div>
  );
}

const ToSaved = () => (
  <Button asChild variant="outline" size="lg" className="mt-6 w-full">
    <a href={withRegion("/", askedRegion())}>저장한 가격 보기</a>
  </Button>
);

/** 다른 화면에서 끊겼을 때 장바구니와 관심 목록으로 가는 길. 저장한 것이 없으면 두지 않는다. */
function SavedEntries() {
  const [basket, products, stores] = [useBasket(), useFavoriteProducts(), useFavoriteStores()].map((s) => (s.kind === "ready" ? s.items.length : 0));
  const favorites = [products ? `상품 ${products}개` : null, stores ? `마트 ${stores}곳` : null].filter(Boolean).join(" · ");
  if (!basket && !favorites) return null;
  return (
    <div className="mt-6 grid gap-2.5">
      {basket ? (
        <Entry href={basketHref(askedRegion())} icon={ShoppingBasket}>
          장바구니 {basket}종 보기
        </Entry>
      ) : null}
      {favorites ? (
        <Entry href={favoritesHref(askedRegion())} icon={Heart}>
          관심 {favorites} 보기
        </Entry>
      ) : null}
    </div>
  );
}
const Entry = ({ href, icon: Icon, children }: { href: string; icon: LucideIcon; children: React.ReactNode }) => (
  <a href={href} className="flex min-h-14 items-center gap-2.5 rounded-lg border px-4 font-bold hover:bg-muted">
    <Icon aria-hidden="true" className="size-6 shrink-0 text-primary" />
    <span>{children}</span>
    <ChevronRight aria-hidden="true" className="ml-auto size-4 shrink-0 text-primary" />
  </a>
);
const askedRegion = () => requestedRegion(new URLSearchParams(location.search).get(REGION_PARAM));

/** 읽은 뒤에만 그리므로 주소를 바로 읽어도 서버가 그린 화면과 어긋나지 않는다. */
function SavedBody({ visible, readable }: { visible: Visible; readable: boolean }) {
  const asked = askedProduct(location);
  const product = asked && visible.products.find((s) => s.product.id.toLowerCase() === asked.id && s.region.code === asked.regionCode);
  if (product) return <ProductView saved={product} trimmed={visible.trimmed.has(product.key)} />;
  const { home, products } = visible;
  return (
    <>
      <h1 className="sr-only">저장한 가격</h1>
      {asked ? <p className="mt-6 rounded-lg bg-muted px-4 py-3.5 text-[15px] font-semibold">이 상품은 저장한 가격이 없어요.</p> : null}
      <SavedEntries />
      {home ? <HomeView saved={home} trimmed={visible.trimmed.has(home.key)} savedIds={new Set(products.map(productHref))} /> : null}
      {products.length > 0 ? (
        <section aria-labelledby="saved-products" className="pt-8">
          <SectionHead id="saved-products" title="저장한 상품" note={`${products.length}개`} />
          <ul>
            {products.map((s) => (
              <li key={s.key} className="border-b">
                <a href={productHref(s)} className="flex min-h-14 items-center gap-2.5 py-2.5 hover:bg-muted">
                  <CategoryArt code={s.product.category_code} className="size-8 shrink-0" />
                  <span className="min-w-0 [overflow-wrap:anywhere]">
                    <strong className="font-bold">{s.product.name}</strong> <span className="ml-1 text-[13px] text-muted-foreground">{productText(s.product)}</span>
                    <span className="block text-[13px] text-muted-foreground">
                      {s.region.name} · {formatKstDateTime(s.as_of)} 확인
                    </span>
                  </span>
                  <ChevronRight aria-hidden="true" className="ml-auto size-4 shrink-0 text-primary" />
                </a>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {home || products.length > 0 ? null : (
        <div className="py-12 text-center">
          <p className="text-[17px] font-bold">{readable ? "저장한 가격이 없어요" : "저장한 가격을 읽지 못했어요"}</p>
          <p className="mt-1 text-sm text-muted-foreground">
            {readable ? "인터넷이 될 때 본 상품과 홈의 할인을 7일 동안 저장해요." : "인터넷에 연결한 뒤 다시 확인해 주세요."}
          </p>
        </div>
      )}
    </>
  );
}

/** 마지막 확인 시각과 주의(BR-012). 가격보다 먼저, 크게 보인다. */
function CheckedAt({ saved }: { saved: Saved }) {
  return (
    <div className="mt-5 rounded-lg bg-[#fff0d8] px-4 py-3.5">
      <p className="text-[13px] font-semibold text-[#904106]">마지막 확인 · {saved.region.name}</p>
      <p className="mt-0.5 text-xl leading-snug font-extrabold tabular-nums">{formatKstDateTime(saved.as_of)}</p>
      <p className="mt-1 text-sm">그사이 가격이 바뀌거나 취소됐을 수 있어요.</p>
    </div>
  );
}

const Trimmed = () => <p className="mt-2.5 text-[13px] text-muted-foreground">표시 기한이 지난 할인은 뺐어요.</p>;
const Nothing = ({ children }: { children: React.ReactNode }) => <p className="border-b py-7 text-center text-sm text-muted-foreground">{children}</p>;

function HomeView({ saved, trimmed, savedIds }: { saved: SavedHome; trimmed: boolean; savedIds: ReadonlySet<string> }) {
  return (
    <section aria-labelledby="saved-deals" className="pt-7">
      <SectionHead id="saved-deals" title="홈에서 본 할인" />
      <CheckedAt saved={saved} />
      <ul className="mt-2 divide-y border-b empty:hidden">
        {saved.deals.map(({ price }) => {
          const href = withRegion(`/products/${price.product.id}`, saved.region.code);
          return (
            <li key={price.price_id}>
              {savedIds.has(href) ? (
                <a href={href} className="block py-3 hover:bg-muted">
                  <OfferBody offer={price} />
                </a>
              ) : (
                <div className="py-3">
                  <OfferBody offer={price} />
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {saved.deals.length === 0 ? <Nothing>보여 줄 수 있는 할인이 없어요.</Nothing> : null}
      {trimmed ? <Trimmed /> : null}
    </section>
  );
}

function ProductView({ saved, trimmed }: { saved: VisibleProduct; trimmed: boolean }) {
  const { product, basis, regular, deals, past } = saved;
  const groups = [
    { id: "saved-regular", title: "마트별 일반가", rows: regular.map(({ price }) => <PriceRow key={price.price_id} regionCode={null} product={product} price={price} basis={basis} />) },
    { id: "saved-product-deals", title: "행사·조건부 가격", rows: deals.map(({ price }) => <PriceRow key={price.price_id} regionCode={null} product={product} price={price} basis={basis} deal={price} />) },
  ].filter(({ rows }) => rows.length > 0);
  return (
    <div className="pt-6">
      <ProductHead product={product} />
      <CheckedAt saved={saved} />
      {groups.map(({ id, title, rows }) => (
        <section key={id} aria-labelledby={id} className="pt-7">
          <SectionHead id={id} title={title} note={`${rows.length}건`} />
          <ul className="divide-y border-b">{rows}</ul>
        </section>
      ))}
      {past.length > 0 ? (
        <section aria-labelledby="saved-past" className="pt-7">
          <SectionHead id="saved-past" title="지난 가격 · 재확인 필요" faded />
          <ul className="divide-y border-b">
            {past.map(({ price }) => (
              <PriceRow key={price.price_id} regionCode={null} product={product} price={price} basis={basis} faded />
            ))}
          </ul>
          <p className="mt-2.5 text-[13px] text-muted-foreground">확인한 지 7일이 지난 가격이에요.</p>
        </section>
      ) : null}
      {groups.length + past.length === 0 ? <Nothing>보여 줄 수 있는 가격이 없어요.</Nothing> : null}
      {trimmed ? <Trimmed /> : null}
      <Button asChild variant="outline" size="lg" className="mt-6 w-full">
        <a href={withRegion("/", saved.region.code)}>저장한 목록 보기</a>
      </Button>
    </div>
  );
}
