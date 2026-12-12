import { CalendarClock, CircleHelp } from "lucide-react";

import { StatusBadge } from "@/components/admin/catalog/status-badge";
import { formatPeriod } from "@/lib/admin/kst";
import type { Promotion } from "@/lib/admin/prices";

/** 기간 모름 행사 표시(글자·아이콘, 색만으로 구분하지 않음). */
export function PeriodBadge({ promotion }: { promotion: Pick<Promotion, "validFrom" | "validUntil"> }) {
  const unknown = !promotion.validFrom && !promotion.validUntil;
  const Icon = unknown ? CircleHelp : CalendarClock;
  return (
    <span className={unknown ? "inline-flex items-center gap-1 text-sm font-semibold text-amber-800" : "inline-flex items-center gap-1 text-sm"}>
      <Icon aria-hidden className="size-4 shrink-0" />
      {formatPeriod(promotion.validFrom, promotion.validUntil)}
    </span>
  );
}

export function PromotionBadges({ promotion }: { promotion: Promotion }) {
  return (
    <>
      <StatusBadge active={promotion.active} />
      {promotion.replacedById ? (
        <span className="inline-flex items-center rounded-full border border-dashed px-2 py-0.5 text-xs font-semibold text-muted-foreground">기간 확정으로 대체됨</span>
      ) : null}
      {promotion.replacesId ? (
        <span className="inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-semibold">기간 확정본</span>
      ) : null}
    </>
  );
}
