"use client";

import Link from "next/link";
import { ChevronRight, ReceiptText, Tag } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { CategoryArt, tileColor } from "@/components/icons";
import { WonAmount } from "@/components/money/won";
import { SectionError } from "@/components/state/section-states";
import { ProductLink } from "@/features/home/product-link";
import { kstDateOf } from "@/lib/admin/kst";
import { createDealsFeed, fetchHomeDeals, type DealsFeed, type DealsState, type Offer } from "@/lib/consumer/deals";
import { cautionText, conditionText, periodText, productText, sourceText, unitPriceText } from "@/lib/consumer/offer-text";
import { withRegion } from "@/lib/consumer/region";
import { formatDateLabel } from "@/lib/date";
import { cn } from "@/lib/utils";

/**
 * 가격은 서버 렌더 결과에 넣지 않고 화면이 열릴 때마다 브라우저가 읽는다. 서버 렌더에 넣으면 Next가
 * 화면 단위로 보관했다가 뒤로·앞으로 가기에서 철회·종료된 가격을 그대로 되살린다(리뷰 S1-1).
 */
export function TodaysDeals({ regionCode }: { regionCode: string }) {
  const router = useRouter();
  const [state, setState] = useState<DealsState>({ kind: "loading" });
  const feedRef = useRef<DealsFeed | null>(null);

  useEffect(() => {
    const feed = createDealsFeed({
      load: (signal) => fetchHomeDeals(regionCode, { signal }),
      onState: setState,
      onRegionGone: () => router.refresh(), // 지역이 비활성으로 바뀜: 미지원 화면으로
    });
    feedRef.current = feed;
    feed.start();
    const onVisible = () => document.visibilityState === "visible" && feed.resume();
    // 브라우저가 화면을 통째로 보관(BFCache)하기 전에 가격을 지워, 되살아난 첫 장면에도 없게 한다
    const onHide = () => flushSync(() => feed.suspend());
    const onShow = () => feed.resume();
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("pagehide", onHide);
    window.addEventListener("pageshow", onShow);
    return () => {
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("pagehide", onHide);
      window.removeEventListener("pageshow", onShow);
      feed.stop();
    };
  }, [regionCode, router]);

  const page = state.kind === "ok" ? state.page : null;
  const asOf = page && kstDateOf(page.as_of);
  return (
    <section aria-labelledby="home-deals" className="px-5 pt-4">
      <div className="flex items-center justify-between">
        <h2 id="home-deals" className="text-[22px] font-extrabold">
          오늘 특가
        </h2>
        <Link
          href={withRegion("/events", regionCode)}
          className="-mr-1 flex min-h-11 items-center gap-0.5 rounded-lg px-1 text-sm font-semibold text-primary"
        >
          할인 전체
          <ChevronRight aria-hidden="true" className="size-4" />
        </Link>
      </div>
      <p className="border-b-2 border-primary pb-2.5 text-[13px] text-muted-foreground">
        {asOf ? `${formatDateLabel(asOf)} 기준 · 종료 임박순` : state.kind === "loading" ? "기준일 확인 중" : "기준일 확인 불가"}
      </p>
      {state.kind === "loading" ? (
        <p role="status" className="border-b py-8 text-center text-sm text-muted-foreground">
          불러오는 중이에요.
        </p>
      ) : page === null ? (
        <SectionError message="오늘 특가를 불러오지 못했어요." onRetry={() => feedRef.current?.start()} />
      ) : (
        <>
          {page.items.length === 0 ? (
            <div className="border-b py-8 text-center text-sm text-muted-foreground">
              <Tag aria-hidden="true" className="mx-auto mb-2.5 size-9 text-primary" strokeWidth={1.75} />
              <p className="mb-1.5 text-[17px] font-bold text-foreground">오늘 등록된 특가가 없어요</p>
              <p>검색으로 상품 가격을 확인해 보세요.</p>
            </div>
          ) : (
            <>
              <ul className="divide-y border-b">
                {page.items.map((offer) => (
                  <li key={offer.price_id}>
                    <DealRow offer={offer} regionCode={regionCode} />
                  </li>
                ))}
              </ul>
              <p className="mt-3.5 text-[13px] text-muted-foreground">{cautionText(page.items)}</p>
            </>
          )}
        </>
      )}
    </section>
  );
}

function DealRow({ offer, regionCode }: { offer: Offer; regionCode: string }) {
  const { product } = offer;
  const spec = productText(product);
  const condition = conditionText(offer);
  const unitPrice = unitPriceText(offer.unit_price);
  return (
    <ProductLink
      product={{ product_id: product.id, name: product.name, spec, category_code: product.category_code }}
      regionCode={regionCode}
      className="block py-3 hover:bg-muted min-[800px]:py-5"
    >
      <span className="flex items-center gap-2.5">
        <span className={cn("grid size-11 shrink-0 place-items-center rounded-[14px]", tileColor(product.category_code))}>
          <CategoryArt code={product.category_code} className="size-9" />
        </span>
        {/* 이름·금액이 길면 금액이 다음 줄로 내려가 가로로 넘치지 않는다 */}
        <span className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-x-3">
          <span className="min-w-0 flex-[1_1_7rem] [overflow-wrap:anywhere]">
            <strong className="block text-[17px] leading-snug font-bold">{product.name}</strong>
            <span className="block text-[13px] text-muted-foreground">{spec}</span>
          </span>
          <span className="ml-auto text-right">
            <WonAmount
              value={offer.sale_price}
              className="block text-[22px] leading-tight font-extrabold tracking-tight min-[800px]:text-[28px]"
              unitClassName="text-sm font-bold"
            />
            {unitPrice ? <span className="block text-[13px] text-muted-foreground tabular-nums">{unitPrice}</span> : null}
          </span>
        </span>
      </span>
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
      <span className="mt-1.5 flex items-start gap-[5px] text-[13px] text-muted-foreground">
        <ReceiptText aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-primary" strokeWidth={1.75} />
        <span className="min-w-0 [overflow-wrap:anywhere]">출처 · {sourceText(offer)}</span>
      </span>
    </ProductLink>
  );
}
