"use client";

import { ChevronDown, ChevronRight } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { WonAmount } from "@/components/money/won";
import { BusyNotice } from "@/components/state/busy-notice";
import { SectionError } from "@/components/state/section-states";
import { Button } from "@/components/ui/button";
import { BasketActions } from "@/features/basket/basket-actions";
import { ProductLink } from "@/features/home/product-link";
import { RowsNote, SectionHead } from "@/features/product/price-panels";
import { ProductHead } from "@/features/product/product-head";
import { kstDateOf } from "@/lib/kst";
import { UNIT_LABELS, conditionText, openPeriodText, specText } from "@/lib/consumer/offer-text";
import {
  checkTitle,
  comparedValue,
  differenceText,
  loadPriceCheck,
  ratioText,
  readDraft,
  wonText,
  type CheckDraft,
  type PriceCheck,
} from "@/lib/consumer/price-check";
import { CHECK_PATH } from "@/lib/consumer/price-check-place";
import { createPriceFeed, type FeedOptions } from "@/lib/consumer/price-feed";
import type { Product } from "@/lib/consumer/product";
import { valueText, type DealPrice, type Rows, type StorePrice } from "@/lib/consumer/product-prices";
import { withRegion } from "@/lib/consumer/region";
import { usePriceFeed } from "@/lib/consumer/use-price-feed";
import { formatDateLabel } from "@/lib/date";
import { formatDecimal } from "@/lib/money";
import { cn } from "@/lib/utils";

const DEALS_SHOWN = 3;
const LINK = "flex min-h-11 items-center gap-1 rounded-lg text-[15px] font-bold text-primary";

/** 비교 결과(시안 A). 기한이 지나거나 화면으로 돌아오면 앞 결과를 숨기고 같은 값으로 다시 비교한다. */
export function CheckResult({
  product,
  regionCode,
  draft,
  measure,
  onEdit,
}: {
  product: Product;
  regionCode: string;
  draft: CheckDraft;
  measure: { missing: string } | null;
  onEdit: () => void;
}) {
  const { id } = product;
  const create = useCallback(
    (on: Pick<FeedOptions<PriceCheck>, "onState" | "onRegionGone">) =>
      createPriceFeed<PriceCheck>({
        ...on,
        load: async (signal) => {
          const read = readDraft(draft, measure);
          return "input" in read ? loadPriceCheck(id, regionCode, read.input, { signal }) : { kind: "rejected" };
        },
      }),
    [id, regionCode, draft, measure],
  );
  const { state, start } = usePriceFeed(create);
  const check = state.kind === "ok" ? state.page : null;
  const per = check?.mode === "UNIT_PRICE" ? valueText("1.00", check.basis)?.split("당 ")[0] : undefined;

  // 결과가 처음 나오면 제목으로 옮긴다. 다시 비교했을 때는 다른 곳을 보고 있으면 옮기지 않는다
  const titleRef = useRef<HTMLHeadingElement>(null);
  const announced = useRef(false);
  useEffect(() => {
    if (!check || (announced.current && document.activeElement !== document.body)) return;
    announced.current = true;
    titleRef.current?.focus({ preventScroll: true });
  }, [check]);

  return (
    <div className="px-5 pt-5 min-[800px]:grid min-[800px]:grid-cols-[2fr_3fr] min-[800px]:gap-x-[7%] min-[800px]:pt-10">
      <div className="min-w-0">
        <ProductHead product={product} />
        <BasketActions product={product} regionCode={regionCode} className="mt-4">
          <Button type="button" variant="outline" size="lg" className="h-12 min-w-0 border-[#a5beb3] px-2 text-primary" onClick={onEdit}>
            가격 수정
          </Button>
        </BasketActions>
        <div className="py-4">
          <p className="text-sm text-muted-foreground">
            입력한 가격{measure ? ` · ${formatDecimal(draft.quantity.normalize("NFKC")) ?? draft.quantity}${UNIT_LABELS[draft.unit]}` : ""}
          </p>
          <WonAmount value={draft.amount} className="text-[30px] leading-tight font-extrabold tracking-tight" unitClassName="text-lg font-bold" />
          {per && check ? <p className="text-sm text-muted-foreground tabular-nums">{`${per}당 ${wonText(check.input)}`}</p> : null}
        </div>
        <p role="status" className="sr-only">
          {state.kind === "loading" ? "가격을 비교하고 있어요." : ""}
        </p>
        {check ? (
          <Verdict check={check} per={per} titleRef={titleRef} />
        ) : state.kind === "loading" ? (
          <p aria-hidden="true" className="grid min-h-[150px] place-items-center rounded-xl bg-muted px-4 text-sm text-muted-foreground">
            가격을 비교하고 있어요.
          </p>
        ) : state.kind === "error" && state.rejected ? (
          <p role="alert" className="border-y py-8 text-center text-sm">
            입력한 값으로는 비교할 수 없어요. 가격 수정을 눌러 다시 확인해 주세요.
          </p>
        ) : state.kind === "error" && state.wait ? (
          <BusyNotice wait={state.wait} onRetry={start} />
        ) : (
          <SectionError message="가격을 비교하지 못했어요." onRetry={start} />
        )}
        <div className="flex flex-wrap justify-between gap-x-3 pt-1">
          <Link href={withRegion(CHECK_PATH, regionCode)} className={LINK}>
            다른 상품 확인하기
          </Link>
          <ProductLink productId={id} regionCode={regionCode} className={LINK}>
            상품 상세
            <ChevronRight aria-hidden="true" className="size-4" />
          </ProductLink>
        </div>
      </div>
      {check ? (
        <div className="mt-6 min-w-0 space-y-8 min-[800px]:mt-0">
          {check.store_count > 0 ? <Prices check={check} per={per} /> : null}
          {check.deals.items.length > 0 || check.deals.incomplete ? <Deals deals={check.deals} product={product} /> : null}
        </div>
      ) : null}
    </div>
  );
}

/** 판단 상자. 색이 아니라 문구로 구분한다. */
function Verdict({ check, per, titleRef }: { check: PriceCheck; per?: string; titleRef: React.Ref<HTMLHeadingElement> }) {
  const { store_count: count, stats, single, prices } = check;
  return (
    <section aria-labelledby="check-title" className="rounded-xl bg-accent px-4 py-[18px] min-[800px]:p-6">
      <p id="check-scope" className="text-sm font-bold text-primary">
        확인된 마트 {count}곳 기준{per && count > 0 ? ` · ${per}당` : ""}
      </p>
      <h2 ref={titleRef} id="check-title" tabIndex={-1} aria-describedby="check-scope" className="mt-0.5 text-[25px] leading-snug font-extrabold focus:outline-none">
        {checkTitle(check)}
      </h2>
      {count === 0 ? <p className="mt-1 text-sm text-muted-foreground">최근 7일 안에 확인된 일반가가 없어요.</p> : null}
      {count === 2 ? <p className="mt-1 text-sm font-semibold text-[#85450b]">마트 2곳뿐이라 참고만 해 주세요.</p> : null}
      {count > 0 ? (
        <dl className="mt-2.5 space-y-2">
          <Metric label={stats ? "최저가" : (prices.items[0]?.store_name ?? "확인한 가격")} value={wonText(stats?.lowest ?? single!)} result={differenceText(check)} />
          {stats ? <Metric label="평균" value={wonText(stats.average)} result={ratioText(check)} /> : null}
        </dl>
      ) : null}
    </section>
  );
}

function Metric({ label, value, result }: { label: string; value: string; result: string }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-3">
      <dt className="min-w-0 text-sm text-[#37564c] tabular-nums [overflow-wrap:anywhere]">
        {label} {value}
      </dt>
      <dd className="ml-auto text-base font-bold tabular-nums">{result}</dd>
    </div>
  );
}

function Prices({ check, per }: { check: PriceCheck; per?: string }) {
  const { items } = check.prices;
  return (
    <section aria-labelledby="check-prices">
      <SectionHead id="check-prices" title="마트별 일반가" note={items.length > 1 ? `${per ? `${per}당 · ` : ""}가격 낮은 순` : per && `${per}당`} />
      <ul className="divide-y border-b empty:hidden">
        {items.map((price) => (
          <PriceRow key={price.price_id} price={price} mode={check.mode} />
        ))}
      </ul>
      <RowsNote rows={check.prices} empty="" />
      {items.length > 0 ? <p className="mt-2.5 text-[13px] text-muted-foreground">최근 7일 안에 확인한 일반가예요. 지금 매장 판매가와 다를 수 있어요.</p> : null}
    </section>
  );
}

function PriceRow({ price, mode }: { price: StorePrice; mode: PriceCheck["mode"] }) {
  const day = kstDateOf(price.observed_at);
  return (
    <li className="flex flex-wrap items-center justify-between gap-x-3 py-3">
      <div className="min-w-0 flex-[1_1_7rem] [overflow-wrap:anywhere]">
        <p className="text-[17px] leading-snug font-bold">{price.store_name}</p>
        <p className="text-[13px] text-muted-foreground">{day ? `${formatDateLabel(day)} 확인` : "확인일 알 수 없음"}</p>
      </div>
      <div className="ml-auto text-right tabular-nums">
        <p className="text-[22px] leading-tight font-extrabold tracking-tight">{wonText(comparedValue(mode, price))}</p>
        {mode === "UNIT_PRICE" ? (
          <p className="text-[13px] text-muted-foreground">
            {specText(price)} · <WonAmount value={price.sale_price} />
          </p>
        ) : null}
      </div>
    </li>
  );
}

/** 비교에 넣지 않은 행사·조건부 가격. 판단과 견주지 않는다. */
function Deals({ deals, product }: { deals: Rows<DealPrice>; product: Product }) {
  const [open, setOpen] = useState(false);
  const listRef = useRef<HTMLUListElement>(null);
  // 누른 단추가 사라진 자리에 들어온 첫 행에서 이어 가게 한다
  useEffect(() => {
    if (open) (listRef.current?.children[DEALS_SHOWN] as HTMLElement | undefined)?.focus({ preventScroll: true });
  }, [open]);
  const { items } = deals;
  return (
    <section aria-labelledby="check-deals">
      <h2 id="check-deals" className="text-lg font-extrabold">
        참고 행사
      </h2>
      <p className="mt-0.5 mb-3 text-sm text-muted-foreground">행사·조건부 가격은 비교에서 제외했어요.</p>
      <ul ref={listRef} className="divide-y border-y border-t-[#98aca3] empty:hidden">
        {(open ? items : items.slice(0, DEALS_SHOWN)).map((deal) => (
          <DealRow key={deal.price_id} deal={deal} withSpec={product.quantity === null} />
        ))}
      </ul>
      <RowsNote rows={deals} empty="" />
      {!open && items.length > DEALS_SHOWN ? (
        <Button type="button" variant="ghost" className="mt-1 h-11 w-full text-primary" aria-label={`참고 행사 ${items.length - DEALS_SHOWN}건 더 보기`} onClick={() => setOpen(true)}>
          {items.length - DEALS_SHOWN}건 더 보기
          <ChevronDown aria-hidden="true" className="size-4" />
        </Button>
      ) : null}
    </section>
  );
}

function DealRow({ deal, withSpec }: { deal: DealPrice; withSpec: boolean }) {
  const { label, special, details } = conditionText(deal);
  return (
    <li tabIndex={-1} className="py-3 text-sm focus:outline-none">
      <p className="flex flex-wrap items-baseline justify-between gap-x-3 text-base font-bold">
        <span className="min-w-0 [overflow-wrap:anywhere]">{deal.store_name}</span>
        <span className="ml-auto text-right font-semibold">
          {withSpec ? `${specText(deal)} · ` : ""}
          <WonAmount value={deal.sale_price} />
        </span>
      </p>
      <p className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1">
        <span
          className={cn(
            "max-w-full min-w-0 rounded-[5px] px-1.5 py-0.5 text-[13px] font-bold [overflow-wrap:anywhere]",
            special ? "bg-[#fff0d8] text-[#904106]" : "bg-accent text-primary",
          )}
        >
          {label}
        </span>
        <span className="text-muted-foreground">기간 {openPeriodText(deal.valid_from, deal.valid_until) ?? "확인 안 됨"}</span>
      </p>
      {/* 라벨이 조건의 전부인 가격(마감 할인)은 되풀이하지 않는다 */}
      {details.length > 0 || !special ? (
        <p className="mt-1 text-muted-foreground [overflow-wrap:anywhere]">조건 · {details.join(" · ") || "없음"}</p>
      ) : null}
    </li>
  );
}
