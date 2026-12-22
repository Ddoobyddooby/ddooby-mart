"use client";

import { useState, useTransition } from "react";
import Link from "next/link";
import { CircleAlert, CircleCheck, CircleHelp, LoaderCircle } from "lucide-react";

import { loadMoreAttemptsAction } from "@/app/admin/operations-actions";
import { CollectionTypeTag } from "@/components/admin/collections/collection-display";
import { Facts } from "@/components/admin/operations/section-parts";
import { Badge } from "@/components/admin/review/review-badge";
import { Button } from "@/components/ui/button";
import { formatKstDateTime } from "@/lib/admin/kst";
import { mergeById } from "@/lib/admin/list-state";
import { ATTEMPT_STATE_LABELS, attemptState, costText, type AttemptLog, type AttemptPage } from "@/lib/admin/operations";
import { failureReasonText } from "@/lib/admin/review";

const STATE_BADGE = {
  succeeded: { tone: "good", icon: CircleCheck },
  failed: { tone: "bad", icon: CircleAlert },
  running: { tone: "info", icon: LoaderCircle },
  unknown: { tone: "warn", icon: CircleHelp },
} as const;

/** 추출 기록 + '더 보기'(시작 시각 최신순). */
export function AttemptList({ initialPage, failedOnly }: { initialPage: AttemptPage; failedOnly: boolean }) {
  const [items, setItems] = useState(initialPage.items);
  const [cursor, setCursor] = useState(initialPage.next_cursor);
  const [error, setError] = useState<string | null>(null);
  const [loading, startLoading] = useTransition();

  function loadMore() {
    if (!cursor) return;
    setError(null);
    startLoading(async () => {
      // 액션 호출 자체가 실패해도(연결 끊김) 화면 전체 오류로 번지지 않게 한다
      const result = await loadMoreAttemptsAction(failedOnly, cursor).catch(() => null);
      if (!result) return setError("기록을 더 불러오지 못했어요. 잠시 후 다시 시도해 주세요.");
      if (!result.ok) return setError(result.message);
      setItems((current) => mergeById(current, result.page.items));
      setCursor(result.page.next_cursor);
    });
  }

  if (items.length === 0) {
    return <p className="rounded-xl border border-dashed bg-surface px-4 py-8 text-center text-sm text-muted-foreground">{failedOnly ? "실패한 추출이 없어요." : "추출한 기록이 없어요."}</p>;
  }
  return (
    <div className="flex flex-col gap-4">
      <ul aria-label="추출 기록" className="flex flex-col divide-y rounded-xl border bg-surface">
        {items.map((item) => (
          <AttemptRow key={item.id} item={item} />
        ))}
      </ul>
      {cursor ? (
        <Button type="button" variant="outline" className="self-center" onClick={loadMore} disabled={loading} aria-busy={loading}>
          {loading ? <LoaderCircle aria-hidden className="animate-spin" /> : null}
          {loading ? "불러오는 중…" : "더 보기"}
        </Button>
      ) : null}
      {error ? (
        <p role="alert" className="text-center text-sm font-medium text-red-700">
          {error}
        </p>
      ) : null}
    </div>
  );
}

export function AttemptRow({ item, compact = false }: { item: AttemptLog; compact?: boolean }) {
  const state = attemptState(item);
  const facts: [string, React.ReactNode][] = [["시작", formatKstDateTime(item.started_at) ?? "확인 불가"]];
  if (!compact) {
    if (item.finished_at) facts.push(["끝", formatKstDateTime(item.finished_at) ?? "확인 불가"]);
    facts.push(["모델", item.extraction_model ?? "—"], ["비용", costText(item.cost_micro)]);
  }
  return (
    <li className="flex min-w-0 flex-col gap-1.5 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Link href={`/admin/collections/${item.collection_id}`} className="min-w-0 font-bold underline-offset-4 [overflow-wrap:anywhere] hover:underline">
          {item.store_name}
        </Link>
        <CollectionTypeTag type={item.collection_type} />
        <Badge {...STATE_BADGE[state]}>{ATTEMPT_STATE_LABELS[state]}</Badge>
        {item.is_current ? null : <span className="text-xs text-muted-foreground">지난 시도</span>}
      </div>
      {state === "failed" ? <p className="text-sm">{failureReasonText(item.failure_reason)}</p> : null}
      {!compact && !item.called && state !== "running" ? <p className="text-sm text-muted-foreground">AI로 보내기 전에 멈췄어요.</p> : null}
      <Facts items={facts} />
    </li>
  );
}
