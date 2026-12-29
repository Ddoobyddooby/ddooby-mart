"use client";

import { ChevronDown, Clock } from "lucide-react";
import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { WonAmount } from "@/components/money/won";
import { BusyNotice } from "@/components/state/busy-notice";
import { SectionError } from "@/components/state/section-states";
import { FavoriteMark } from "@/features/favorites/favorite-mark";
import type { BasketItem } from "@/lib/consumer/basket";
import {
  SETTLE_MS,
  excludedText,
  headline,
  loadComparison,
  offerText,
  partialText,
  pastText,
  settle,
  shortDay,
  type Asked,
  type Comparison,
  type Line,
  type Store,
} from "@/lib/consumer/basket-comparison";
import { specText } from "@/lib/consumer/offer-text";
import { createPriceFeed, type FeedOptions } from "@/lib/consumer/price-feed";
import { calculationLimit } from "@/lib/consumer/rate-limit";
import { usePriceFeed } from "@/lib/consumer/use-price-feed";
import { formatKstDay, kstDateOf } from "@/lib/kst";
import { cn } from "@/lib/utils";

/**
 * 마트별 합계(시안 A). 상품이나 수량이 바뀌면 그 순간 앞 합계를 지우고 새로 묻는다.
 * 옛 조회는 끊기므로 늦게 온 답이 새 수량의 합계로 보이지 않는다.
 */
export function BasketTotals({ items, regionCode, onLoaded }: { items: BasketItem[]; regionCode: string; onLoaded: (page: Comparison) => void }) {
  // 이름만 새로 맞춘 것으로는 다시 묻지 않는다
  const key = JSON.stringify(items.map(({ product_id, quantity }) => ({ product_id, quantity })));
  const lastKey = useRef<string | null>(null);
  const create = useCallback(
    (on: Pick<FeedOptions<Comparison>, "onState" | "onRegionGone">) =>
      createPriceFeed<Comparison>({
        ...on,
        load: async (signal) => {
          const changed = lastKey.current !== null && lastKey.current !== key;
          lastKey.current = key;
          if (changed && !calculationLimit.current()) await settle(SETTLE_MS, signal);
          const result = await loadComparison(regionCode, JSON.parse(key) as Asked, { signal });
          if (result.kind === "ok" && !signal.aborted) onLoaded(result.page);
          return result;
        },
      }),
    [key, regionCode, onLoaded],
  );
  const { state, start } = usePriceFeed(create);
  const page = state.kind === "ok" ? state.page : null;
  const [open, setOpen] = useState<string | null>(null);

  // 휴대폰에서는 합계가 목록 위에 있다. 다시 묻는 동안 자리가 줄면 누르던 단추가 손가락 밑에서 움직인다
  const boxRef = useRef<HTMLElement>(null);
  const height = useRef(0);
  useLayoutEffect(() => {
    const box = boxRef.current;
    if (!box) return;
    box.style.minHeight = page ? "" : `${height.current}px`;
    if (page) height.current = box.getBoundingClientRect().height;
  });

  const head = page && headline(page);
  return (
    <section ref={boxRef} aria-labelledby="basket-totals" className="min-w-0">
      <h2 id="basket-totals" className="border-b-2 border-primary pb-2.5 text-xl leading-[34px] font-extrabold">
        {head?.title ?? "마트별 합계"}
      </h2>
      <p role="status" className="sr-only">
        {head ? `${head.title}. ${head.note ?? ""}` : state.kind === "loading" ? "마트별 합계를 확인하고 있어요." : ""}
      </p>
      {page ? (
        <Stores page={page} note={head!.note} open={open} onToggle={(id) => setOpen(open === id ? null : id)} />
      ) : state.kind === "loading" ? (
        <p aria-hidden="true" className="py-10 text-center text-sm text-muted-foreground">
          마트별 합계를 확인하고 있어요.
        </p>
      ) : state.kind === "error" && state.wait ? (
        <BusyNotice wait={state.wait} onRetry={start} />
      ) : (
        <SectionError message={state.kind === "error" && state.rejected ? "담은 목록으로 합계를 계산하지 못했어요." : "합계를 불러오지 못했어요."} onRetry={start} />
      )}
    </section>
  );
}

function Stores({ page, note, open, onToggle }: { page: Comparison; note: string | null; open: string | null; onToggle: (id: string) => void }) {
  const { stores, as_of, stores_without_prices: without } = page;
  const [full, partial] = [stores.filter((s) => s.complete), stores.filter((s) => !s.complete)];
  const tied = full.filter((s) => s.lowest).length > 1;
  const day = kstDateOf(as_of);
  const row = (store: Store) => <StoreRow key={store.store_id} store={store} page={page} tied={tied} open={open === store.store_id} onToggle={() => onToggle(store.store_id)} />;
  return (
    <>
      {note ? <p className="py-2 text-sm text-muted-foreground">{note}</p> : null}
      {full.length > 0 ? <ul>{full.map(row)}</ul> : null}
      {partial.length > 0 ? (
        <>
          <h3 className="mt-6 border-b border-muted-foreground pb-2 text-[17px] font-bold">일부 가격 없음 · 비교 제외</h3>
          <ul>{partial.map(row)}</ul>
        </>
      ) : null}
      <div className="mt-3.5 space-y-1 text-[13px] leading-relaxed text-muted-foreground">
        {without > 0 ? <p>담은 상품의 가격이 하나도 없는 마트 {without}곳은 뺐어요.</p> : null}
        <p>
          <Clock aria-hidden="true" className="mr-1 inline size-4 align-[-3px]" />
          {day ? `${formatKstDay(day)!.replace(/^\d+년 /, "")} 기준 · ` : ""}실제 매장 가격과 다를 수 있어요.
        </p>
        <p>
          같은 상품의 진행 중인 행사가를 먼저 쓰고, 없으면 일반가를 써요. 확인한 지 7일이 넘은 일반가와 회원가·카드가·1+1·묶음·마감 할인처럼 조건이 있는 가격은 합계에 넣지
          않아요.
        </p>
      </div>
    </>
  );
}

function StoreRow({ store, page, tied, open, onToggle }: { store: Store; page: Comparison; tied: boolean; open: boolean; onToggle: () => void }) {
  const { store_id, store_name, complete, lowest, total, difference, oldest_observed_at: oldest, lines } = store;
  const panel = `basket-store-${store_id}`;
  const facts = [oldest && `가장 오래된 확인일 ${shortDay(oldest, page.as_of) ?? "알 수 없음"}`, excludedText(store)].filter(Boolean).join(" · ");
  return (
    <li className="border-b">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={open ? panel : undefined}
        onClick={onToggle}
        className={cn("block w-full py-3.5 text-left focus-visible:-outline-offset-3", complete && "px-2.5", lowest ? "bg-accent" : "hover:bg-muted")}
      >
        <span className="flex flex-wrap items-center justify-between gap-x-3 gap-y-0.5">
          <span className={cn("min-w-0 text-[17px] leading-snug font-bold [overflow-wrap:anywhere]", lowest ? "text-primary" : !complete && "text-muted-foreground")}>
            {store_name}
            <FavoriteMark storeId={store_id} />
            {lowest ? <span className="ml-1.5 inline-block rounded-[5px] bg-primary px-1.5 py-0.5 align-[2px] text-xs whitespace-nowrap text-primary-foreground">{tied ? "공동 최저" : "최저"}</span> : null}
          </span>
          <span className="ml-auto flex items-center gap-x-1.5">
            {complete && total !== null ? <WonAmount value={total} className={cn("text-[22px] leading-tight font-extrabold tracking-tight", lowest && "text-primary")} /> : null}
            <ChevronDown aria-hidden="true" className={cn("size-[18px] shrink-0", open && "rotate-180")} />
          </span>
        </span>
        {complete ? null : <span className="mt-1 block text-sm tabular-nums">{partialText(store)}</span>}
        <span className="mt-1 block text-[13px] text-muted-foreground tabular-nums">
          {difference !== null && !lowest ? (
            <>
              <strong className="font-bold text-primary">
                +<WonAmount value={difference} />
              </strong>
              {facts ? " · " : ""}
            </>
          ) : null}
          {facts}
        </span>
      </button>
      {open ? (
        <ul id={panel} aria-label={`${store_name} 상품별 금액`} className="divide-y border-t bg-muted px-3">
          {lines.map((line, n) => (
            <LineRow key={line.product_id} line={line} product={page.items[n]!.product} asOf={page.as_of} />
          ))}
        </ul>
      ) : null}
    </li>
  );
}

function LineRow({ line, product, asOf }: { line: Line; product: Comparison["items"][number]["product"]; asOf: string }) {
  const { price, past, offers, quantity } = line;
  return (
    <li className="flex items-center justify-between gap-x-3 py-3 text-[15px]">
      <div className="min-w-0 [overflow-wrap:anywhere]">
        <p className="leading-snug font-bold">{product ? `${product.name} ${specText(product)}`.trim() : "지금은 보여 주지 않는 상품"}</p>
        {price ? (
          <p className="mt-1 text-[13px] text-muted-foreground tabular-nums">
            {price.price_type === "PROMOTION" ? <strong className="mr-1 font-bold text-primary">행사</strong> : null}
            <WonAmount value={price.sale_price} /> × {quantity}개
          </p>
        ) : (
          <p className="mt-1 text-[13px] font-semibold text-[#85450b]">{offers.length > 0 ? "합계에 쓸 수 있는 가격 없음" : "가격 없음"}</p>
        )}
        {past ? <p className="mt-0.5 text-[13px] text-muted-foreground tabular-nums">{pastText(past, asOf)}</p> : null}
        {offers.map((offer) => {
          const { title, reason } = offerText(offer, quantity);
          return (
            <p key={offer.price_id} className="mt-1 text-[13px] text-[#85450b] tabular-nums">
              <strong className="font-semibold">{title}</strong> · {reason}
            </p>
          );
        })}
      </div>
      {price ? <WonAmount value={price.subtotal} className="shrink-0 font-bold" /> : null}
    </li>
  );
}
