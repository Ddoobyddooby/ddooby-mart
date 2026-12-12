import Link from "next/link";
import { CircleCheck, History, Ban } from "lucide-react";

import { WonAmount } from "@/components/money/won";
import { formatKstDateTime, formatPeriod } from "@/lib/admin/kst";
import { PRICE_STATE_LABELS, PRICE_TYPE_LABELS, SOURCE_TYPE_LABELS, formatConditions, type PriceRecord, type PriceState } from "@/lib/admin/prices";
import { formatSpec } from "@/lib/admin/products";
import { cn } from "@/lib/utils";

const STATE_ICON = { CURRENT: CircleCheck, SUPERSEDED: History, REVOKED: Ban } as const;

/** 가격 상태 배지. 색만이 아니라 글자·아이콘·테두리 모양으로도 구분한다(SPEC 5절). */
export function PriceStateBadge({ state }: { state: PriceState }) {
  const Icon = STATE_ICON[state];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-semibold whitespace-nowrap",
        state === "CURRENT" && "border-primary/30 bg-accent text-primary",
        state === "SUPERSEDED" && "border-dashed border-muted-foreground/50 bg-muted text-muted-foreground",
        state === "REVOKED" && "border-red-300 bg-red-50 text-red-800 line-through decoration-1",
      )}
    >
      <Icon aria-hidden className="size-3.5" />
      {PRICE_STATE_LABELS[state]}
    </span>
  );
}

export function PriceTypeTag({ record }: { record: Pick<PriceRecord, "priceType"> }) {
  return <span className="inline-flex rounded-md border bg-surface px-1.5 py-0.5 text-xs font-medium whitespace-nowrap">{PRICE_TYPE_LABELS[record.priceType]}</span>;
}

/** 가격 규격 "120g × 5". 산술 없이 저장 값 그대로(formatSpec). */
export function priceSpec(record: Pick<PriceRecord, "quantity" | "quantityUnit" | "packCount">): string {
  return formatSpec(record) ?? "확인 불가";
}

/** 판매가(크게)·정상가(취소선, 있으면). 금액은 formatWon만(WonAmount). */
export function PriceAmounts({ record, large = false }: { record: Pick<PriceRecord, "salePrice" | "regularPrice">; large?: boolean }) {
  return (
    <span className="inline-flex flex-wrap items-baseline gap-x-2">
      <span className="sr-only">판매가</span>
      <WonAmount value={record.salePrice} className={cn("font-bold", large ? "text-2xl" : "text-lg")} />
      {record.regularPrice ? (
        <span className="text-sm text-muted-foreground">
          <span className="sr-only">정상가</span>
          <s>
            <WonAmount value={record.regularPrice} />
          </s>
        </span>
      ) : null}
    </span>
  );
}

/** 목록·이력 한 행의 세부(조건·기간·출처·관측 시각). */
export function PriceFacts({ record, showProduct = true }: { record: PriceRecord; showProduct?: boolean }) {
  const conditions = formatConditions(record);
  const rows: [string, React.ReactNode][] = [];
  if (showProduct) rows.push(["마트", record.storeName]);
  rows.push(["규격", priceSpec(record)]);
  if (conditions) rows.push(["조건", conditions]);
  if (record.promotionTitle && record.promotionId) {
    rows.push([
      "행사",
      <Link key="p" href={`/admin/promotions/${record.promotionId}`} className="underline underline-offset-4">
        {record.promotionTitle}
      </Link>,
    ]);
  }
  // 가격의 기간 없음은 "모름"이 아니라 정하지 않은 것(행사의 '기간 모름'과 구분)
  rows.push(["기간", record.validFrom || record.validUntil ? formatPeriod(record.validFrom, record.validUntil) : record.promotionId ? "기간 모름(행사 기간 미정)" : "정하지 않음"]);
  rows.push(["출처", `${SOURCE_TYPE_LABELS[record.sourceType]} · ${record.sourceLabel}`]);
  rows.push(["확인", formatKstDateTime(record.observedAt)]);
  return (
    <dl className="mt-2 grid gap-x-4 gap-y-1 text-sm text-muted-foreground sm:grid-cols-2">
      {rows.map(([label, value]) => (
        <div key={label} className="flex min-w-0 gap-2">
          <dt className="w-8 shrink-0">{label}</dt>
          <dd className="min-w-0 font-medium text-foreground [overflow-wrap:anywhere]">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
