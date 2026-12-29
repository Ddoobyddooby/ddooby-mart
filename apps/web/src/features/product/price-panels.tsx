import { ChevronRight, ReceiptText } from "lucide-react";
import { WonAmount } from "@/components/money/won";
import { DetailLink } from "@/features/deals/detail-link";
import { FavoriteMark } from "@/features/favorites/favorite-mark";
import { kstDateOf } from "@/lib/kst";
import { storeHref } from "@/lib/consumer/events";
import { SOURCE_LABELS, conditionText, openPeriodText, specText } from "@/lib/consumer/offer-text";
import type { Product } from "@/lib/consumer/product";
import { lowestText, valueText, type Basis, type DealPrice, type ProductPrices, type Rows, type StorePrice } from "@/lib/consumer/product-prices";
import { formatDateLabel } from "@/lib/date";
import { formatPercent } from "@/lib/money";
import { cn } from "@/lib/utils";

type Props = { product: Product; prices: ProductPrices; regionCode: string };

export function SectionHead({ id, title, note, faded }: { id: string; title: string; note?: string; faded?: boolean }) {
  return (
    <div className={cn("flex flex-wrap items-baseline justify-between gap-x-3 border-b-2 pb-2", faded ? "border-muted-foreground/60" : "border-primary")}>
      <h2 id={id} className={cn("text-lg font-extrabold", faded && "text-muted-foreground")}>
        {title}
      </h2>
      {note ? <span className="text-[13px] text-muted-foreground">{note}</span> : null}
    </div>
  );
}

/** 목록 아래 안내. 빈 목록은 "없음"과 "확인할 수 없음"을 구분한다. */
export function RowsNote({ rows, empty }: { rows: Rows<unknown>; empty: string }) {
  if (rows.items.length > 0) return rows.incomplete ? <p className="mt-2.5 text-[13px] text-muted-foreground">확인할 수 없는 정보는 뺐어요.</p> : null;
  return <p className="border-b py-7 text-center text-sm text-muted-foreground">{rows.incomplete ? "가격 정보를 확인할 수 없어요." : empty}</p>;
}

/** 마트별 일반가와 지난 가격. 지난 가격은 순위·평균에 들어가지 않는다. */
export function RegularPanel({ product, prices, regionCode }: Props) {
  const { regular, past, basis } = prices;
  // 지난 가격만 있으면 최근 가격이 없다는 말은 위 요약에 이미 있다
  const showRegular = regular.items.length > 0 || regular.incomplete || past.items.length === 0;
  return (
    <div className="space-y-9">
      {showRegular ? (
        <section aria-labelledby="regular-prices">
          <SectionHead
            id="regular-prices"
            title="마트별 일반가"
            note={regular.items.length > 1 ? `마트 ${regular.store_count}곳 · ${product.quantity === null ? "단위가격" : "가격"} 낮은 순` : undefined}
          />
          <ul className="divide-y border-b empty:hidden">
            {regular.items.map((price) => (
              <PriceRow key={price.price_id} regionCode={regionCode} product={product} price={price} basis={basis} lowest={regular.lowest !== null && price.value === regular.lowest} />
            ))}
          </ul>
          <RowsNote rows={regular} empty="최근 7일 안에 확인한 일반가가 없어요." />
        </section>
      ) : null}
      {past.items.length > 0 ? (
        <section aria-labelledby="past-prices">
          <SectionHead id="past-prices" title="지난 가격 · 재확인 필요" faded />
          <ul className="divide-y border-b">
            {past.items.map((price) => (
              <PriceRow key={price.price_id} regionCode={regionCode} product={product} price={price} basis={basis} faded />
            ))}
          </ul>
          <p className="mt-2.5 text-[13px] text-muted-foreground">확인한 지 7일이 지나 비교에 넣지 않았어요.</p>
        </section>
      ) : null}
    </div>
  );
}

/** 행사가와 조건부 가격. 일반가와 견주거나 가장 싸다고 강조하지 않는다. */
export function DealsPanel({ product, prices, regionCode }: Props) {
  const { promotions, conditional, basis } = prices;
  const sections = [
    { id: "promotion-prices", title: "행사가", rows: promotions },
    { id: "conditional-prices", title: "조건부 가격", rows: conditional },
  ].filter(({ rows }) => rows.items.length > 0 || rows.incomplete);
  if (sections.length === 0) sections.push({ id: "deal-prices", title: "행사·조건부 가격", rows: promotions });
  return (
    <div className="space-y-9">
      {sections.map(({ id, title, rows }) => (
        <section key={id} aria-labelledby={id}>
          <SectionHead id={id} title={title} note={rows.items.length > 0 ? `${rows.items.length}건` : undefined} />
          <ul className="divide-y border-b empty:hidden">
            {rows.items.map((price) => (
              <PriceRow key={price.price_id} regionCode={regionCode} product={product} price={price} basis={basis} deal={price} />
            ))}
          </ul>
          <RowsNote rows={rows} empty="지금 진행 중인 행사나 조건부 가격이 없어요." />
        </section>
      ))}
    </div>
  );
}

/** regionCode가 null이면(오프라인 화면) 마트로 가는 링크를 달지 않는다. */
export function PriceRow({
  product,
  price,
  basis,
  lowest,
  faded,
  deal,
  regionCode,
}: {
  regionCode: string | null;
  product: Pick<Product, "quantity">;
  price: StorePrice;
  basis: Basis;
  lowest?: boolean;
  faded?: boolean;
  deal?: DealPrice;
}) {
  const spec = specText(price);
  const unitPrice = price.value === null ? null : valueText(price.value, basis);
  const condition = deal && conditionText(deal);
  const day = kstDateOf(price.observed_at);
  return (
    <li className={cn("py-3.5", lowest && "-mx-3 bg-accent px-3", faded && "text-muted-foreground")}>
      {/* 이름·금액이 길면 금액이 다음 줄로 내려가 가로로 넘치지 않는다 */}
      <div className="flex flex-wrap items-start justify-between gap-x-3">
        <div className="min-w-0 flex-[1_1_7rem] [overflow-wrap:anywhere]">
          <p className="text-[17px] leading-snug font-bold">
            {/* 줄 높이는 그대로 두고 누를 수 있는 높이만 44px로 넓힌다 */}
            {regionCode === null ? (
              price.store_name
            ) : (
              <DetailLink
                href={storeHref(price.store_id, regionCode)}
                className="relative inline-flex max-w-full items-center rounded-sm before:absolute before:-inset-x-1 before:-inset-y-2.5 hover:underline"
              >
                <span className="min-w-0">{price.store_name}</span>
                <ChevronRight aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />
              </DetailLink>
            )}
            <FavoriteMark storeId={price.store_id} />
            {lowest ? <span className="ml-1 text-[13px] text-primary">{lowestText(product, basis)}</span> : null}
          </p>
          {product.quantity !== null ? <p className="text-[13px] text-muted-foreground">{spec}</p> : null}
        </div>
        <div className="ml-auto text-right">
          <p className={cn("leading-tight", lowest && "text-primary")}>
            {product.quantity === null ? <span className="mr-1 text-sm font-bold">{spec}</span> : null}{" "}
            <WonAmount
              value={price.sale_price}
              className={cn("font-extrabold tracking-tight", faded ? "text-lg" : "text-[22px]")}
              unitClassName="text-sm font-bold"
            />
          </p>
          {unitPrice ? <p className="text-[13px] text-muted-foreground tabular-nums">{unitPrice}</p> : null}
          {price.regular_price ? (
            <p className="text-[13px] text-muted-foreground tabular-nums">
              정상가 <WonAmount value={price.regular_price} />
              {price.discount_rate ? ` · ${formatPercent(price.discount_rate.replace(/\.0+$/, ""))}% 할인` : ""}
            </p>
          ) : null}
        </div>
      </div>
      {condition ? (
        <p className="mt-1.5 flex flex-wrap items-center gap-x-[7px] gap-y-1 text-sm">
          <span
            className={cn(
              "max-w-full min-w-0 rounded-[5px] px-1.5 py-0.5 text-[13px] font-bold [overflow-wrap:anywhere]",
              condition.special ? "bg-[#fff0d8] text-[#904106]" : "bg-accent text-primary",
            )}
          >
            {condition.label}
          </span>
          <span className="text-muted-foreground">기간 {openPeriodText(price.valid_from, price.valid_until) ?? "확인 안 됨"}</span>
          {condition.details.length > 0 ? <span className="w-full [overflow-wrap:anywhere]">{condition.details.join(" · ")}</span> : null}
        </p>
      ) : null}
      <p className="mt-1.5 flex items-start gap-[5px] text-[13px] text-muted-foreground">
        <ReceiptText aria-hidden="true" className={cn("mt-0.5 size-4 shrink-0", !faded && "text-primary")} strokeWidth={1.75} />
        <span>
          출처 · {SOURCE_LABELS[price.source_type]} · {day ? `${formatDateLabel(day)} 확인` : "확인일 알 수 없음"}
        </span>
      </p>
    </li>
  );
}
