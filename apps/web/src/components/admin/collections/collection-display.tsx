import { Ban, CircleAlert, CircleCheck, CircleCheckBig, CircleX, ClipboardList, LoaderCircle, Upload } from "lucide-react";

import { COLLECTION_STATUS_LABELS, COLLECTION_TYPE_LABELS, type CollectionStatus, type CollectionType } from "@/lib/admin/collections";
import { cn } from "@/lib/utils";

const STATUS_ICON = {
  UPLOADING: Upload,
  UPLOADED: CircleCheck,
  PROCESSING: LoaderCircle,
  PENDING_REVIEW: ClipboardList,
  FAILED: CircleAlert,
  CANCELLED: Ban,
  REJECTED: CircleX,
  COMPLETED: CircleCheckBig,
} as const satisfies Record<CollectionStatus, unknown>;

/** 수집 상태 배지. 색만이 아니라 글자·아이콘·테두리 모양으로도 구분한다(SPEC 5절). */
export function CollectionStatusBadge({ status }: { status: CollectionStatus }) {
  const Icon = STATUS_ICON[status];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-semibold whitespace-nowrap",
        (status === "UPLOADED" || status === "COMPLETED") && "border-primary/30 bg-accent text-primary",
        status === "UPLOADING" && "border-amber-300 bg-amber-50 text-amber-900",
        (status === "CANCELLED" || status === "REJECTED") && "border-dashed border-muted-foreground/50 bg-muted text-muted-foreground line-through decoration-1",
      )}
    >
      <Icon aria-hidden className="size-3.5" />
      {COLLECTION_STATUS_LABELS[status]}
    </span>
  );
}

export function CollectionTypeTag({ type }: { type: CollectionType }) {
  return <span className="inline-flex rounded-md border bg-surface px-1.5 py-0.5 text-xs font-medium whitespace-nowrap">{COLLECTION_TYPE_LABELS[type]}</span>;
}
