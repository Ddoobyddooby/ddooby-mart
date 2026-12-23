"use client";

import { ChevronDown } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { WonAmount } from "@/components/money/won";
import { Button } from "@/components/ui/button";
import { ProductLink } from "@/features/home/product-link";
import { RowsNote, SectionHead } from "@/features/product/price-panels";
import { kstDateOf } from "@/lib/admin/kst";
import { SOURCE_LABELS, productText, specText } from "@/lib/consumer/offer-text";
import { readProductPlace } from "@/lib/consumer/product-place";
import { differsText, lowestText, valueText, type Basis, type ProductPrices, type Related, type RelatedItem } from "@/lib/consumer/product-prices";
import { formatDateLabel } from "@/lib/date";

const SHOWN = 3;

type RowProps = { productId: string; basis: Basis; regionCode: string };

export function RelatedPanel({ prices, ...rest }: { productId: string; prices: ProductPrices; regionCode: string }) {
  const row = { ...rest, basis: prices.basis };
  return (
    <div className="space-y-9 lg:grid lg:grid-cols-2 lg:space-y-0 lg:gap-x-10">
      <RelatedSection {...row} id="unit-products" title="용량이 다른 상품" related={prices.unit} empty="가격을 확인한 다른 용량이 없어요." />
      <RelatedSection {...row} id="similar-products" title="비슷한 상품" related={prices.similar} empty="가격을 확인한 비슷한 상품이 없어요." />
    </div>
  );
}

function RelatedSection({ id, title, related, empty, ...row }: RowProps & { id: string; title: string; related: Related; empty: string }) {
  const [open, setOpen] = useState(false);
  const listRef = useRef<HTMLUListElement>(null);
  // 누른 단추가 사라진 자리에 들어온 첫 상품에서 이어 가게 한다
  useEffect(() => {
    if (open) listRef.current?.children[SHOWN]?.querySelector("a")?.focus({ preventScroll: true });
  }, [open]);
  const { items, total, received } = related;
  return (
    <section aria-labelledby={id}>
      <SectionHead id={id} title={title} note={items.length > 1 ? "단위가격 낮은 순" : undefined} />
      <ul ref={listRef} className="divide-y border-b empty:hidden">
        {(open ? items : items.slice(0, SHOWN)).map((item) => (
          <li key={item.id}>
            <RelatedRow item={item} {...row} />
          </li>
        ))}
      </ul>
      <RowsNote rows={related} empty={empty} />
      {!open && items.length > SHOWN ? (
        <Button type="button" variant="ghost" className="mt-1 h-11 w-full text-primary" aria-label={`${title} 더 보기`} onClick={() => setOpen(true)}>
          더 보기
          <ChevronDown aria-hidden="true" className="size-4" />
        </Button>
      ) : null}
      {total > received ? (
        <p className="mt-2 text-[13px] text-muted-foreground">
          전체 {total}개 가운데 {received}개까지만 볼 수 있어요.
        </p>
      ) : null}
    </section>
  );
}

function RelatedRow({ item, productId, basis, regionCode }: RowProps & { item: RelatedItem }) {
  const { regular } = item;
  const origin = productText({ ...item, quantity: null });
  const differs = differsText(item.differs);
  const [per, amount] = item.value ? (valueText(item.value, basis)?.split("당 ") ?? []) : [];
  const day = kstDateOf(regular.observed_at);
  return (
    <ProductLink
      productId={item.id}
      regionCode={regionCode}
      searchBack={() => {
        const { back } = readProductPlace(productId);
        return back === 0 ? 0 : back + 1;
      }}
      className="block py-3.5 hover:bg-muted focus-visible:-outline-offset-3"
    >
      <span className="flex flex-wrap items-start justify-between gap-x-3">
        <span className="min-w-0 flex-[1_1_9rem] text-[13px] text-muted-foreground [overflow-wrap:anywhere]">
          <strong className="block text-[17px] leading-snug font-bold text-foreground">{item.name}</strong>
          {origin ? <span className="block">{origin}</span> : null}
          <span className="block font-semibold text-foreground">
            {specText(item.quantity === null ? regular : item)} · <WonAmount value={regular.sale_price} />
          </span>
          {differs ? <span className="block font-semibold text-primary">{differs}</span> : null}
          <span className="block">
            일반가{regular.store_count > 1 ? ` · 마트 ${regular.store_count}곳 중 ${lowestText(item, basis)}` : ""} · {SOURCE_LABELS[regular.source_type]} ·{" "}
            {day ? `${formatDateLabel(day)} 확인` : "확인일 알 수 없음"}
          </span>
          {item.on_deal ? <span className="mt-1 inline-block rounded-[5px] bg-accent px-1.5 py-0.5 font-bold text-primary">행사 중</span> : null}
        </span>
        <span className="ml-auto text-right">
          {amount ? (
            <>
              <span className="block text-[13px] text-muted-foreground">{per}당</span>
              <span className="block text-xl leading-tight font-extrabold tracking-tight text-primary tabular-nums">{amount}</span>
            </>
          ) : (
            <span className="block text-[13px] font-medium text-muted-foreground">단위가격 비교 안 됨</span>
          )}
        </span>
      </span>
    </ProductLink>
  );
}
