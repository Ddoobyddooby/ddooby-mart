import { ReceiptText } from "lucide-react";
import { CategoryArt, tileColor } from "@/components/icons";
import { WonAmount } from "@/components/money/won";
import { ProductLink } from "@/features/home/product-link";
import type { Offer } from "@/lib/consumer/deals";
import { checkedText, conditionText, periodText, productText, SOURCE_LABELS, sourceText, unitPriceText } from "@/lib/consumer/offer-text";
import type { PendingRow, StoreRegularPrice } from "@/lib/consumer/price-list";
import { cn } from "@/lib/utils";

type RowProps = { regionCode: string; onOpen?: () => void };
const ROW = "block py-3 hover:bg-muted min-[800px]:py-5";

/** 행사·조건부 가격 한 줄: 상품, 금액, 조건, 기간, 출처(홈·할인·행사·마트) */
export function OfferRow({ offer, ...link }: RowProps & { offer: Offer }) {
  return (
    <ProductLink productId={offer.product.id} className={ROW} {...link}>
      <OfferBody offer={offer} />
    </ProductLink>
  );
}

/** 링크를 뺀 할인 한 줄. 오프라인 화면이 함께 쓴다. */
export function OfferBody({ offer }: { offer: Offer }) {
  const condition = conditionText(offer);
  return (
    <>
      <RowHead product={offer.product} price={offer} />
      <span className="mt-2 flex flex-wrap items-center gap-x-[7px] gap-y-1 text-sm text-muted-foreground min-[800px]:text-[15px]">
        <span
          className={cn(
            "max-w-full min-w-0 rounded-[5px] px-1.5 py-0.5 text-[13px] font-bold [overflow-wrap:anywhere]",
            condition.special ? "bg-[#fff0d8] text-[#904106]" : "bg-accent text-primary",
          )}
        >
          {condition.label}
        </span>
        <span>행사 기간 {periodText(offer.valid_from, offer.valid_until) ?? "확인 불가"}</span>
      </span>
      {condition.details.length > 0 ? (
        <span className="mt-1.5 block text-sm [overflow-wrap:anywhere]">조건 · {condition.details.join(" · ")}</span>
      ) : null}
      <Source>{sourceText(offer)}</Source>
    </>
  );
}

/** 한 마트의 일반가 한 줄. 마트 이름은 화면 제목에 있다. */
export function RegularRow({ price, ...link }: RowProps & { price: StoreRegularPrice }) {
  return (
    <ProductLink productId={price.product.id} className={ROW} {...link}>
      <RowHead product={price.product} price={price} />
      <Source>
        {SOURCE_LABELS[price.source_type]} · {checkedText(price.observed_at)}
      </Source>
    </ProductLink>
  );
}

/** 가격을 다시 확인하는 동안의 줄. 상품은 그대로 두어 보던 자리를 잃지 않게 한다. */
export function PendingPriceRow({ row, ...link }: RowProps & { row: PendingRow }) {
  return (
    <ProductLink productId={row.product.id} className={ROW} {...link}>
      <RowHead product={row.product} price={null} />
    </ProductLink>
  );
}

function RowHead({ product, price }: { product: Offer["product"]; price: Pick<Offer, "sale_price" | "unit_price"> | null }) {
  const unitPrice = price && unitPriceText(price.unit_price);
  return (
    <span className="flex items-center gap-2.5">
      <span className={cn("grid size-11 shrink-0 place-items-center rounded-[14px]", tileColor(product.category_code))}>
        <CategoryArt code={product.category_code} className="size-9" />
      </span>
      {/* 이름·금액이 길면 금액이 다음 줄로 내려가 가로로 넘치지 않는다 */}
      <span className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-x-3">
        <span className="min-w-0 flex-[1_1_7rem] [overflow-wrap:anywhere]">
          <strong className="block text-[17px] leading-snug font-bold">{product.name}</strong>
          <span className="block text-[13px] text-muted-foreground">{productText(product)}</span>
        </span>
        <span className="ml-auto text-right">
          {price ? (
            <WonAmount
              value={price.sale_price}
              className="block text-[22px] leading-tight font-extrabold tracking-tight min-[800px]:text-[28px]"
              unitClassName="text-sm font-bold"
            />
          ) : (
            <span className="block text-sm font-medium text-muted-foreground">가격 확인 중</span>
          )}
          {unitPrice ? <span className="block text-[13px] text-muted-foreground tabular-nums">{unitPrice}</span> : null}
        </span>
      </span>
    </span>
  );
}

function Source({ children }: { children: React.ReactNode }) {
  return (
    <span className="mt-1.5 flex items-start gap-[5px] text-[13px] text-muted-foreground">
      <ReceiptText aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-primary" strokeWidth={1.75} />
      <span className="min-w-0 [overflow-wrap:anywhere]">출처 · {children}</span>
    </span>
  );
}
