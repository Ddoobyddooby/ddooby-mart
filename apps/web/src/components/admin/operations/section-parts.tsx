import { CircleAlert, LoaderCircle } from "lucide-react";

import { RetryButton } from "@/components/state/retry-button";
import { cn } from "@/lib/utils";

export function OperationsSection({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="flex min-w-0 scroll-mt-4 flex-col gap-3">
      <h2 id={`${id}-title`} className="text-lg font-bold">
        {title}
      </h2>
      {children}
    </section>
  );
}

const FRAME = "rounded-xl border bg-surface px-4 py-8";

/** bare: 이미 테두리가 있는 카드 안 */
export function PartLoading({ bare = false }: { bare?: boolean }) {
  return (
    <p role="status" className={cn("flex items-center justify-center gap-2 text-sm text-muted-foreground", bare ? "py-4" : FRAME)}>
      <LoaderCircle aria-hidden className="size-4 animate-spin" />
      불러오는 중이에요.
    </p>
  );
}

/** 한 영역만의 조회 실패. 다시 시도는 화면을 새로 읽으므로 권한이 없어졌으면 권한 없음 화면이 나온다. */
export function PartFailed({ status, message, bare = false }: { status: number | null; message: string; bare?: boolean }) {
  return (
    <div role="alert" className={cn("flex flex-col items-center gap-3 text-center text-sm", bare ? "py-2" : FRAME)}>
      <CircleAlert aria-hidden className="size-6 text-muted-foreground" />
      <p>{status === 403 ? "이 계정에는 관리자 권한이 없어요." : message}</p>
      <RetryButton />
    </div>
  );
}

export function Facts({ items }: { items: [term: string, value: React.ReactNode][] }) {
  return (
    <dl className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
      {items.map(([term, value]) => (
        <div key={term} className="flex min-w-0 gap-1.5">
          <dt className="shrink-0 text-muted-foreground">{term}</dt>
          <dd className="min-w-0 tabular-nums [overflow-wrap:anywhere]">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
