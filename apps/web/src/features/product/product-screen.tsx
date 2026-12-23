"use client";

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Tabs } from "radix-ui";
import { CategoryArt, tileColor } from "@/components/icons";
import { WonAmount } from "@/components/money/won";
import { SectionError } from "@/components/state/section-states";
import { DealsPanel, RegularPanel } from "@/features/product/price-panels";
import { RelatedPanel } from "@/features/product/related-panel";
import { kstDateOf } from "@/lib/admin/kst";
import { productText, specText } from "@/lib/consumer/offer-text";
import { createPriceFeed, type FeedOptions } from "@/lib/consumer/price-feed";
import { toRecent, type Product } from "@/lib/consumer/product";
import { readProductPlace, saveProductPlace } from "@/lib/consumer/product-place";
import {
  TAB_IDS,
  firstTab,
  loadProductPrices,
  missingText,
  tabCounts,
  valueText,
  type ProductPrices,
  type TabId,
} from "@/lib/consumer/product-prices";
import { recordRecent } from "@/lib/consumer/recent";
import { usePriceFeed } from "@/lib/consumer/use-price-feed";
import { formatDateLabel } from "@/lib/date";
import { formatDecimal } from "@/lib/money";
import { cn } from "@/lib/utils";

const TAB_LABELS: Record<TabId, string> = { regular: "일반가", deals: "행사·조건부", others: "다른 상품" };
const WIDE = "(min-width: 1024px)";

function onWideChange(onChange: () => void) {
  const query = window.matchMedia(WIDE);
  query.addEventListener("change", onChange);
  return () => query.removeEventListener("change", onChange);
}
const useWide = () => useSyncExternalStore(onWideChange, () => window.matchMedia(WIDE).matches, () => false);

/** 상품 하나의 가격 비교(시안 B). 휴대폰은 탭 3개, 넓은 화면은 3열이다. */
export function ProductScreen({ product, regionCode }: { product: Product; regionCode: string }) {
  const { id } = product;
  const recorded = useRef<string | null>(null);
  useEffect(() => {
    if (recorded.current === product.id) return;
    recorded.current = product.id;
    void recordRecent(toRecent(product));
  }, [product]);

  const create = useCallback(
    (on: Pick<FeedOptions<ProductPrices, TabId | null>, "onState" | "onRegionGone">) =>
      createPriceFeed<ProductPrices, TabId | null>({ ...on, outlineOf: firstTab, load: (signal) => loadProductPrices(id, regionCode, { signal }) }),
    [id, regionCode],
  );
  const { state, start } = usePriceFeed(create);
  const [picked, setPicked] = useState<TabId | null>(null);
  const wide = useWide();

  const page = state.kind === "ok" ? state.page : null;
  // 가격을 다시 읽는 동안에도 탭을 그대로 두어 보던 자리를 잃지 않게 한다
  const first = page ? firstTab(page) : state.kind === "loading" ? state.outline : null;
  const tab = first && (picked ?? readProductPlace(id).tab ?? first);
  const pick = (next: string) => {
    setPicked(next as TabId);
    saveProductPlace(id, { tab: next as TabId });
  };

  const counts = page && tabCounts(page);
  const panels: Record<TabId, React.ReactNode> = {
    regular: page ? <RegularPanel product={product} prices={page} /> : null,
    deals: page ? <DealsPanel product={product} prices={page} /> : null,
    others: page ? <RelatedPanel productId={id} prices={page} regionCode={regionCode} /> : null,
  };
  const waiting = (
    <p className="py-10 text-center text-sm text-muted-foreground">{first ? "가격을 다시 확인하고 있어요." : "가격을 불러오는 중이에요."}</p>
  );

  return (
    <div className="px-5 pt-6 lg:grid lg:grid-cols-3 lg:grid-rows-[auto_1fr] lg:gap-x-10">
      <div>
        <ProductHead product={product} />
        {page ? <Summary product={product} prices={page} /> : null}
      </div>
      <p className="sr-only" role="status">
        {state.kind === "loading" ? "가격을 불러오는 중이에요." : page ? (missingText(page)?.title ?? `일반가를 마트 ${page.regular.items.length}곳에서 확인했어요.`) : ""}
      </p>
      {state.kind === "error" ? (
        <div className="mt-6 lg:col-span-2 lg:mt-0">
          <SectionError message="가격을 불러오지 못했어요." onRetry={start} />
        </div>
      ) : !tab ? (
        page ? null : <div className="lg:col-span-2">{waiting}</div>
      ) : wide ? (
        page ? (
          <>
            <div>{panels.regular}</div>
            <div className="row-span-2">{panels.deals}</div>
            <div className="col-span-2 mt-10">{panels.others}</div>
          </>
        ) : (
          <div className="col-span-2">{waiting}</div>
        )
      ) : (
        <Tabs.Root value={tab} onValueChange={pick} className="mt-3">
          <Tabs.List aria-label="가격 종류" className="grid grid-cols-3 border-b">
            {TAB_IDS.map((value) => (
              <Tabs.Trigger
                key={value}
                value={value}
                className="-mb-px min-h-12 border-b-[3px] border-transparent px-0.5 text-[15px] font-semibold text-muted-foreground focus-visible:-outline-offset-3 data-[state=active]:border-primary data-[state=active]:font-bold data-[state=active]:text-primary"
              >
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
          </Tabs.List>
          {/* 펼친 목록이 접히지 않게 고르지 않은 탭도 지우지 않고 감춘다 */}
          {TAB_IDS.map((value) => (
            <Tabs.Content key={value} value={value} forceMount className="pt-5 data-[state=inactive]:hidden">
              {page ? panels[value] : waiting}
            </Tabs.Content>
          ))}
        </Tabs.Root>
      )}
    </div>
  );
}

function ProductHead({ product }: { product: Product }) {
  const sold = product.quantity === null ? "규격 없이 판매" : null;
  return (
    <div className="flex items-center gap-3.5">
      <span className={cn("grid size-15 shrink-0 place-items-center rounded-[14px]", tileColor(product.category_code))}>
        <CategoryArt code={product.category_code} className="size-12" />
      </span>
      <div className="min-w-0 [overflow-wrap:anywhere]">
        <h1 className="text-[22px] leading-snug font-extrabold">{product.name}</h1>
        <p className="text-sm text-muted-foreground">{[productText(product), sold].filter(Boolean).join(" · ")}</p>
      </div>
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
