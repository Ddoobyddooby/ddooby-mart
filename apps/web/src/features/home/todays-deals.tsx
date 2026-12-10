import Link from "next/link";
import { ArrowDown, ArrowUp, ChevronRight } from "lucide-react";
import { ItemIcon } from "@/components/icons";
import { WonAmount } from "@/components/money/won";
import { formatDateLabel } from "@/lib/date";
import { formatPercent } from "@/lib/money";
import type { Deal, DealComparison } from "@/mocks/home";
import { MOCK_NOTICE } from "@/mocks/home";

export function TodaysDeals({ asOf, deals }: { asOf: string; deals: readonly Deal[] }) {
  const asOfLabel = formatDateLabel(asOf);
  return (
    <section aria-labelledby="home-deals" className="px-5 pt-5">
      <div className="flex items-center justify-between">
        <h2 id="home-deals" className="text-[22px] font-bold">
          오늘 특가
        </h2>
        <Link href="/events" className="-mr-1 flex min-h-11 items-center gap-0.5 rounded-lg px-1 text-sm font-semibold text-primary">
          할인 전체
          <ChevronRight aria-hidden="true" className="size-4" />
        </Link>
      </div>
      <div className="flex items-center justify-between border-b-2 border-primary pb-2.5 text-sm text-muted-foreground">
        <p>기준 {asOfLabel ?? "확인 불가"}</p>
        <MockBadge />
      </div>
      <ul className="divide-y border-b">
        {deals.map((d) => (
          <li key={d.id}>
            <DealRow deal={d} />
          </li>
        ))}
      </ul>
    </section>
  );
}

export function MockBadge() {
  return (
    <span className="rounded-md bg-muted px-2 py-1 text-xs font-semibold text-foreground ring-1 ring-border">{MOCK_NOTICE}</span>
  );
}

function DealRow({ deal }: { deal: Deal }) {
  return (
    <article className="flex gap-3 py-2.5">
      <span className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-md bg-accent ring-1 ring-border">
        <ItemIcon name={deal.icon} className="size-5 text-primary" />
      </span>
      <div className="min-w-0 flex-1">
        {/* 금액이 길면(최대 40자리) 금액이 다음 줄로 내려가고 그 안에서도 줄바꿈해 가로로 넘치지 않는다 */}
        <div className="flex flex-wrap items-start justify-between gap-x-3">
          <div className="min-w-0 flex-[1_1_8rem]">
            <h3 className="text-[17px] leading-snug font-bold">{deal.name}</h3>
            <p className="text-[13px] text-muted-foreground">{deal.spec}</p>
          </div>
          <WonAmount value={deal.price} className="ml-auto max-w-full text-right text-[26px] leading-tight font-extrabold tracking-tight [overflow-wrap:anywhere]" unitClassName="text-sm font-bold" />
        </div>
        {deal.comparison ? <ComparisonLine comparison={deal.comparison} /> : null}
        <p className="mt-0.5 text-[13px] text-muted-foreground">
          <span className="sr-only">출처 </span>
          {deal.source}
        </p>
      </div>
    </article>
  );
}

function ComparisonLine({ comparison }: { comparison: DealComparison }) {
  const percent = formatPercent(comparison.percent);
  if (percent === null) {
    return <p className="mt-1 text-[13px] text-muted-foreground">비교 정보 확인 불가</p>;
  }
  const lower = comparison.direction === "lower";
  const Arrow = lower ? ArrowDown : ArrowUp;
  return (
    <p className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-[13px]">
      <span className={lower ? "flex items-center gap-0.5 font-bold text-saving" : "flex items-center gap-0.5 font-bold"}>
        <Arrow aria-hidden="true" className="size-3.5" strokeWidth={2.5} />
        {comparison.basis} 대비 {percent}% {lower ? "저렴" : "비쌈"}
      </span>
      <span className="text-muted-foreground">확인된 {comparison.storeCount}곳</span>
    </p>
  );
}
