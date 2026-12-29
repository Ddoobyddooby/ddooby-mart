import { CategoryArt, tileColor } from "@/components/icons";
import { WonAmount } from "@/components/money/won";
import { ProductLink } from "@/features/home/product-link";
import { SOURCE_LABELS, checkedText, unitPriceText } from "@/lib/consumer/offer-text";
import { priceText, type SearchItem } from "@/lib/consumer/search";
import { formatDateLabel } from "@/lib/date";
import { kstDateOf } from "@/lib/kst";
import { cn } from "@/lib/utils";

/** loading: 다시 확인하는 중(상품은 그대로 두어 보던 자리를 잃지 않게 한다). unknown: 읽지 못함. none: 가격 자리를 비운다(오프라인) */
export type RowPrice = Pick<SearchItem, "regular" | "on_deal" | "quantity"> | "loading" | "unknown" | "none";
export type RowProduct = { id: string; name: string; spec: string; category_code: string };

/** 목록 위의 기준일과 주의(검색 결과·관심 상품) */
export function PriceNote({ asOf }: { asOf?: string }) {
  const day = asOf && kstDateOf(asOf);
  return (
    <p className="py-2.5 text-[13px] text-muted-foreground">
      {day ? `${formatDateLabel(day)} 기준 · ` : ""}최근 7일 안에 확인한 일반가예요. 매장 판매가와 다를 수 있어요.
    </p>
  );
}

/** 상품과 이 지역의 일반가 요약 한 줄(contract 5.16의 항목). 검색 결과와 관심 상품이 함께 쓴다. */
export function ProductRow({ product, price, regionCode, onOpen }: { product: RowProduct; price: RowPrice; regionCode: string; onOpen?: () => void }) {
  return (
    <ProductLink
      productId={product.id}
      regionCode={regionCode}
      onOpen={onOpen}
      className="block py-3 hover:bg-muted focus-visible:-outline-offset-3 min-[800px]:py-4"
    >
      <ProductRowBody product={product} price={price} />
    </ProductLink>
  );
}

/** 링크를 뺀 한 줄. note는 가격 대신 보일 안내다. */
export function ProductRowBody({ product, price, note }: { product: RowProduct; price: RowPrice; note?: string }) {
  const item = typeof price === "object" ? price : null;
  const regular = item && item.regular !== "invalid" ? item.regular : null;
  const text = item && regular ? priceText(item, regular) : null;
  const unitPrice = regular ? unitPriceText(regular.unit_price) : null;
  const missing = item
    ? item.regular === "invalid" ? "가격 확인 불가" : item.on_deal ? "일반가 없음" : "최근 가격 없음"
    : price === "loading" ? "가격 확인 중" : price === "unknown" ? "가격 확인 불가" : null;
  return (
    <>
      <span className="flex items-center gap-2.5">
        <span className={cn("grid size-11 shrink-0 place-items-center rounded-[14px]", tileColor(product.category_code))}>
          <CategoryArt code={product.category_code} className="size-9" />
        </span>
        {/* 이름·금액이 길면 금액이 다음 줄로 내려가 가로로 넘치지 않는다 */}
        <span className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-x-3">
          <span className="min-w-0 flex-[1_1_7rem] [overflow-wrap:anywhere]">
            <strong className="block text-[17px] leading-snug font-bold">{product.name}</strong>
            {product.spec ? <span className="block text-[13px] text-muted-foreground">{product.spec}</span> : null}
            {note ? <span className="mt-1 block text-[13px] font-semibold text-[#85450b]">{note}</span> : null}
          </span>
          <span className="ml-auto text-right">
            {regular ? (
              <span className="block leading-tight">
                {text?.amount ? <span className="mr-1 text-sm font-bold">{text.amount}</span> : null}{" "}
                <WonAmount value={regular.sale_price} className="text-[22px] font-extrabold tracking-tight" unitClassName="text-sm font-bold" />
                <span className="text-sm font-bold">{text?.suffix}</span>
              </span>
            ) : missing ? (
              <span className="block text-sm font-medium text-muted-foreground">{missing}</span>
            ) : null}
            {unitPrice ? <span className="block text-[13px] text-muted-foreground tabular-nums">{unitPrice}</span> : null}
          </span>
        </span>
      </span>
      {item && (item.on_deal || regular) ? (
        <span className="mt-1.5 flex flex-wrap items-center gap-x-[7px] gap-y-1 text-[13px] text-muted-foreground">
          {item.on_deal ? <span className="rounded-[5px] bg-accent px-1.5 py-0.5 font-bold text-primary">행사 중</span> : null}
          {regular ? (
            <span>
              일반가 · {text?.stores} · {SOURCE_LABELS[regular.source_type]} {checkedText(regular.observed_at)}
            </span>
          ) : item.regular === null ? (
            <span>지금은 행사 가격만 있어요</span>
          ) : null}
        </span>
      ) : null}
    </>
  );
}
