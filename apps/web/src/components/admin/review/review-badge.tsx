import { Ban, CircleAlert, CircleCheck, CircleHelp, CircleMinus, Globe, List, Pause, TriangleAlert } from "lucide-react";

import { DECISION_LABELS, type ItemMatch, type MatchCandidate, type ReviewItem, SPEC_LABELS, canPublish, isOpen, isPublished } from "@/lib/admin/review";
import { cn } from "@/lib/utils";

const TONES = {
  good: "bg-accent text-primary",
  info: "bg-blue-50 text-blue-900",
  warn: "bg-amber-50 text-amber-900",
  bad: "bg-red-50 text-red-800",
  muted: "bg-muted text-muted-foreground",
} as const;

/** 색만이 아니라 아이콘·글자로도 구분한다(SPEC 5절). */
export function Badge({ tone, icon: Icon, children }: { tone: keyof typeof TONES; icon: typeof Pause; children: React.ReactNode }) {
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-semibold whitespace-nowrap", TONES[tone])}>
      <Icon aria-hidden className="size-3.5" />
      {children}
    </span>
  );
}

const DECISION = {
  PRESELECTED: { tone: "good", icon: CircleCheck },
  CANDIDATES: { tone: "info", icon: List },
  HOLD: { tone: "warn", icon: Pause },
  NO_MATCH: { tone: "muted", icon: CircleMinus },
} as const satisfies Record<ItemMatch["decision"], unknown>;

export function DecisionBadge({ decision }: { decision: ItemMatch["decision"] }) {
  return <Badge {...DECISION[decision]}>{DECISION_LABELS[decision]}</Badge>;
}

const SPEC = {
  MATCH: { tone: "good", icon: CircleCheck },
  MISMATCH: { tone: "warn", icon: TriangleAlert },
  UNKNOWN: { tone: "muted", icon: CircleMinus },
} as const satisfies Record<MatchCandidate["spec"], unknown>;

export function SpecBadge({ spec }: { spec: MatchCandidate["spec"] }) {
  return <Badge {...SPEC[spec]}>{SPEC_LABELS[spec]}</Badge>;
}

/** 품목의 검수 상태 + 검수 오류 + AI 불확실. 겹칠 수 있어 모두 보인다. */
export function ItemStateBadges({ item, dirty }: { item: ReviewItem; dirty: boolean }) {
  const badges = [
    canPublish(item) ? <Badge key="status" tone="good" icon={CircleCheck}>승인됨</Badge> : null,
    isPublished(item) ? <Badge key="status" tone="info" icon={Globe}>공개됨</Badge> : null,
    item.status === "REJECTED" ? <Badge key="status" tone="muted" icon={Ban}>반려됨</Badge> : null,
    item.status === "HELD" ? <Badge key="status" tone="warn" icon={Pause}>보류함</Badge> : null,
    item.review_errors.length > 0 ? <Badge key="error" tone="bad" icon={TriangleAlert}>검수 오류</Badge> : null,
    isOpen(item) && item.uncertain_fields.length > 0 ? <Badge key="uncertain" tone="warn" icon={CircleHelp}>AI 불확실</Badge> : null,
    dirty ? <Badge key="dirty" tone="info" icon={CircleAlert}>적용 안 함</Badge> : null,
  ].filter(Boolean);
  return badges.length > 0 ? <span className="flex flex-wrap gap-1">{badges}</span> : <span aria-label="표시할 상태 없음">—</span>;
}
