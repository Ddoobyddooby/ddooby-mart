"use client";

import { Fragment, useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { ScanBarcode } from "lucide-react";
import Link from "next/link";
import { Tabs } from "radix-ui";
import { WonAmount } from "@/components/money/won";
import { SectionError } from "@/components/state/section-states";
import { Button } from "@/components/ui/button";
import { BasketActions } from "@/features/basket/basket-actions";
import { FavoriteHeading } from "@/features/favorites/favorite-heading";
import { HistoryPanel } from "@/features/product/history-panel";
import { DealsPanel, RegularPanel } from "@/features/product/price-panels";
import { ProductHead } from "@/features/product/product-head";
import { RelatedPanel } from "@/features/product/related-panel";
import { kstDateOf } from "@/lib/kst";
import { favoriteProducts } from "@/lib/consumer/favorite-store";
import { toFavoriteProduct } from "@/lib/consumer/favorites";
import { specText } from "@/lib/consumer/offer-text";
import { checkHref } from "@/lib/consumer/price-check-place";
import { createPriceFeed, type FeedOptions } from "@/lib/consumer/price-feed";
import { toRecent, type Product } from "@/lib/consumer/product";
import { readProductPlace, saveProductPlace } from "@/lib/consumer/product-place";
import {
  TAB_IDS,
  firstTab,
  missingText,
  tabCounts,
  valueText,
  type ProductPrices,
  type TabId,
  type ViewId,
} from "@/lib/consumer/product-prices";
import { recordRecent } from "@/lib/consumer/recent";
import { usePriceFeed } from "@/lib/consumer/use-price-feed";
import { formatDateLabel } from "@/lib/date";
import { formatDecimal } from "@/lib/money";
import { loadProductAndSave } from "@/lib/offline/load";
import { cn } from "@/lib/utils";

const TAB_LABELS: Record<TabId, string> = { regular: "일반가", deals: "행사·조건부", others: "다른 상품" };
const WIDE = "(min-width: 1024px)";

function onWideChange(onChange: () => void) {
  const query = window.matchMedia(WIDE);
  query.addEventListener("change", onChange);
  return () => query.removeEventListener("change", onChange);
}
const useWide = () => useSyncExternalStore(onWideChange, () => window.matchMedia(WIDE).matches, () => false);

const noChange = () => () => {};
const TRIGGER =
  "-mb-px min-h-12 border-b-[3px] border-transparent px-1.5 text-[15px] font-semibold text-muted-foreground focus-visible:-outline-offset-3 data-[state=active]:border-primary data-[state=active]:font-bold data-[state=active]:text-primary";
const NARROW = "max-[359px]:px-0.5 max-[359px]:text-[13px] max-[359px]:tracking-tight";

/**
 * 상품 하나의 가격 비교(T23 시안 B)와 가격 이력(T27 시안 A). 휴대폰은 탭 4개, 넓은 화면은 비교(3열)와 이력을 바꿔 본다.
 * 이력은 따로 조회하므로 지금 가격을 못 읽었거나 비교할 가격이 없어도 볼 수 있다.
 */
export function ProductScreen({ product, regionCode, regionName }: { product: Product; regionCode: string; regionName: string }) {
  const { id } = product;
  const recorded = useRef<string | null>(null);
  useEffect(() => {
    if (recorded.current === product.id) return;
    recorded.current = product.id;
    void recordRecent(toRecent(product));
  }, [product]);

  // 읽은 가격의 사본은 오프라인 화면만 쓴다. 이 화면은 저장한 가격을 읽지 않는다
  const load = useCallback(
    (signal: AbortSignal) => loadProductAndSave(product, { code: regionCode, name: regionName }, { signal }),
    [product, regionCode, regionName],
  );
  const create = useCallback(
    (on: Pick<FeedOptions<ProductPrices, TabId | null>, "onState" | "onRegionGone">) =>
      createPriceFeed<ProductPrices, TabId | null>({ ...on, outlineOf: firstTab, load }),
    [load],
  );
  const { state, start } = usePriceFeed(create);
  const [picked, setPicked] = useState<ViewId | null>(null);
  const saved = useSyncExternalStore(noChange, () => readProductPlace(id).tab, () => null);
  const wide = useWide();

  const page = state.kind === "ok" ? state.page : null;
  const loading = state.kind === "loading";
  // 가격을 다시 읽는 동안에도 탭을 그대로 두어 보던 자리를 잃지 않게 한다. 처음 읽는 동안에는 고른 탭이 없다
  const first = page ? (firstTab(page) ?? "regular") : loading ? state.outline : "regular";
  const tab = picked ?? saved ?? first;
  const history = tab === "history";
  // 넓은 화면에서 이력을 보고 비교로 돌아오면 앞서 보던 비교 탭을 되살린다
  const [compared, setCompared] = useState<TabId | null>(null);
  if (tab && tab !== "history" && tab !== compared) setCompared(tab);
  // 이력은 처음 열 때 만들고(그때 조회한다) 그 뒤로는 창 크기나 탭을 바꿔도 그대로 둔다
  const [opened, setOpened] = useState(false);
  if (history && !opened) setOpened(true);

  const pick = (next: string) => {
    const view = next === "compare" ? (compared ?? first ?? "regular") : (next as ViewId);
    setPicked(view);
    saveProductPlace(id, { tab: view });
  };

  const counts = page && tabCounts(page);
  const panels: Record<TabId, React.ReactNode> = {
    regular: page ? <RegularPanel product={product} prices={page} regionCode={regionCode} /> : null,
    deals: page ? <DealsPanel product={product} prices={page} regionCode={regionCode} /> : null,
    others: page ? <RelatedPanel productId={id} prices={page} regionCode={regionCode} /> : null,
  };
  const pending =
    state.kind === "error" ? (
      <SectionError message="가격을 불러오지 못했어요." onRetry={start} />
    ) : (
      <p className="py-10 text-center text-sm text-muted-foreground">{first ? "가격을 다시 확인하고 있어요." : "가격을 불러오는 중이에요."}</p>
    );
  const summary = page ? <Summary product={product} prices={page} /> : null;

  return (
    <div className="px-5 pt-6">
      <div className="lg:flex lg:items-center lg:justify-between lg:gap-x-10">
        <FavoriteHeading store={favoriteProducts} info={toFavoriteProduct(product)} what="관심 상품" regionCode={regionCode}>
          <ProductHead product={product} />
        </FavoriteHeading>
        <BasketActions product={product} regionCode={regionCode} className="mt-4 lg:mt-0 lg:w-[340px] lg:shrink-0">
          <Button asChild variant="outline" size="lg" className="h-12 min-w-0 border-[#a5beb3] px-2 text-primary">
            <Link href={checkHref(id, regionCode)}>
              <ScanBarcode aria-hidden="true" className="size-5" />
              가격 체크
            </Link>
          </Button>
        </BasketActions>
      </div>
      {wide ? null : summary}
      <p className="sr-only" role="status">
        {loading ? "가격을 불러오는 중이에요." : page ? (missingText(page)?.title ?? `일반가를 마트 ${page.regular.items.length}곳에서 확인했어요.`) : ""}
      </p>
      <Tabs.Root value={wide ? (history ? "history" : "compare") : (tab ?? "")} onValueChange={pick} className="mt-3 lg:mt-6">
        {wide ? (
          <Tabs.List key="wide" aria-label="가격 보기" className="flex gap-x-6 border-b">
            <Tabs.Trigger value="compare" className={TRIGGER}>
              가격 비교
            </Tabs.Trigger>
            <Tabs.Trigger value="history" className={TRIGGER}>
              가격 이력
            </Tabs.Trigger>
          </Tabs.List>
        ) : (
          // 칸 너비를 글자 수에 맞춰 좁은 화면에서도 건수가 옆 탭과 겹치지 않게 한다. 건수가 더 길면 다음 줄로 내려간다
          <Tabs.List key="narrow" aria-label="가격 종류" className="flex justify-between border-b">
            {TAB_IDS.map((value) => (
              <Tabs.Trigger key={value} value={value} className={cn(TRIGGER, NARROW)}>
                {TAB_LABELS[value]}
                {counts?.[value] ? (
                  <>
                    {" "}
                    <span className="tabular-nums">{counts[value]}</span>
                    <span className="sr-only">건</span>
                  </>
                ) : null}
              </Tabs.Trigger>
            ))}
            <Tabs.Trigger value="history" className={cn(TRIGGER, NARROW)}>
              가격 이력
            </Tabs.Trigger>
          </Tabs.List>
        )}
        {wide ? (
          <Tabs.Content key="compare" value="compare" forceMount className="pt-6 data-[state=inactive]:hidden">
            {page ? (
              <div className="grid grid-cols-3 grid-rows-[auto_1fr] gap-x-10">
                <div className="-mt-6">{summary}</div>
                <div>{panels.regular}</div>
                <div className="row-span-2">{panels.deals}</div>
                <div className="col-span-2 mt-10">{panels.others}</div>
              </div>
            ) : history ? null : (
              pending
            )}
          </Tabs.Content>
        ) : (
          <Fragment key="tabs">
            {/* 펼친 목록이 접히지 않게 고르지 않은 탭도 지우지 않고 감춘다 */}
            {TAB_IDS.map((value) => (
              <Tabs.Content key={value} value={value} forceMount className="pt-5 data-[state=inactive]:hidden">
                {page ? panels[value] : value === tab ? pending : null}
              </Tabs.Content>
            ))}
            {tab ? null : pending}
          </Fragment>
        )}
        {opened ? (
          <Tabs.Content key="history" value="history" forceMount className="pt-5 data-[state=inactive]:hidden">
            <HistoryPanel productId={id} regionCode={regionCode} />
          </Tabs.Content>
        ) : null}
      </Tabs.Root>
    </div>
  );
}

/** 일반가 요약. 1곳이면 그 가격만, 2곳 이상이면 최저와 평균을 같은 기준으로 보여 준다. */
function Summary({ product, prices }: { product: Product; prices: ProductPrices }) {
  const { regular, basis } = prices;
  const missing = missingText(prices);
  const asOf = kstDateOf(prices.as_of);
  const only = regular.store_count === 1 ? regular.items[0] : undefined;
  return (
    <>
      {missing ? (
        <div className="mt-6 rounded-xl bg-muted px-4 py-7 text-center">
          <p className="text-[17px] font-bold">{missing.title}</p>
          <p className="mt-1 text-sm text-muted-foreground">{missing.body}</p>
        </div>
      ) : regular.stats ? (
        <dl className="mt-6 grid grid-cols-2 border-b pb-4">
          <Stat label="최저 일반가" by={regular.stats.by} value={regular.stats.lowest} basis={basis} strong />
          <Stat label="평균 일반가" by={regular.stats.by} value={regular.stats.average} basis={basis} className="border-l pl-4" />
        </dl>
      ) : only ? (
        <dl className="mt-6 border-b pb-4">
          <dt className="text-[13px] font-semibold text-muted-foreground">일반가 · 마트 1곳에서 확인</dt>
          <dd className="mt-0.5">
            {product.quantity === null ? <span className="mr-1 text-[15px] font-bold">{specText(only)}</span> : null}
            <WonAmount value={only.sale_price} className="text-[26px] leading-tight font-extrabold tracking-tight" unitClassName="text-base font-bold" />
          </dd>
        </dl>
      ) : null}
      <p className="pt-3 text-[13px] text-muted-foreground">
        {asOf ? `${formatDateLabel(asOf)} 기준` : "기준일 확인 불가"}
        {regular.items.length > 0 ? " · 최근 7일 안에 확인한 일반가예요" : ""}. 매장 판매가와 다를 수 있어요.
        {regular.stats && regular.store_count === 2 ? " 마트 2곳만 확인해 평균은 참고만 해 주세요." : ""}
      </p>
    </>
  );
}

function Stat({
  label,
  by,
  value,
  basis,
  strong,
  className,
}: {
  label: string;
  by: "sale" | "unit";
  value: string;
  basis: ProductPrices["basis"];
  strong?: boolean;
  className?: string;
}) {
  // "100g당 1,900.40원" → 기준은 이름 앞에, 금액은 크게
  const [per, amount] = by === "unit" ? (valueText(value, basis)?.split("당 ") ?? []) : [];
  const size = "text-[26px] leading-tight font-extrabold tracking-tight";
  return (
    <div className={cn("min-w-0 pr-2", className)}>
      <dt className={cn("text-[13px] font-semibold", strong ? "text-primary" : "text-muted-foreground")}>{per ? `${per}당 ${label}` : label}</dt>
      <dd className={cn("mt-0.5 [overflow-wrap:anywhere]", strong && "text-primary")}>
        {by === "sale" ? (
          <WonAmount value={value} className={size} unitClassName="text-base font-bold" />
        ) : (
          <span className={cn(size, "tabular-nums")}>{amount ?? formatDecimal(value)}</span>
        )}
      </dd>
    </div>
  );
}
