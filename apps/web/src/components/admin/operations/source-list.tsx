import { CircleAlert, CircleCheck, CircleHelp, CircleMinus, FlaskConical, LoaderCircle } from "lucide-react";

import { Facts } from "@/components/admin/operations/section-parts";
import { Badge } from "@/components/admin/review/review-badge";
import { formatKstDateTime, formatKstDay } from "@/lib/admin/kst";
import { SOURCE_LABELS, countText, syncState, type SourceStatus, type SyncLog } from "@/lib/admin/operations";

const SYNC_BADGE = {
  succeeded: { tone: "good", icon: CircleCheck },
  failed: { tone: "bad", icon: CircleAlert },
  running: { tone: "info", icon: LoaderCircle },
  stalled: { tone: "warn", icon: CircleHelp },
} as const;

const MockBadge = ({ log }: { log: SyncLog | null }) =>
  log?.origin === "mock" ? (
    <Badge tone="warn" icon={FlaskConical}>
      모의 자료
    </Badge>
  ) : null;

export function successFacts(log: SyncLog): [string, string][] {
  return [
    ["마지막 성공", formatKstDateTime(log.finished_at ?? log.started_at) ?? "확인 불가"],
    ["자료 기준일", (log.observed_on && formatKstDay(log.observed_on)) || "확인 불가"],
  ];
}

export function SourceList({ sources, readAt }: { sources: SourceStatus[]; readAt: number }) {
  return (
    <ul className="grid gap-3 md:grid-cols-2">
      {sources.map((source) => {
        const { last_success: success, last_attempt: attempt } = source;
        const state = attempt ? syncState(attempt, readAt) : null;
        return (
          <li key={source.source} className="flex min-w-0 flex-col gap-4 rounded-xl border bg-surface p-4">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="font-bold">{SOURCE_LABELS[source.source]}</h3>
                {source.enabled ? (
                  <Badge tone="good" icon={CircleCheck}>
                    수집 설정됨
                  </Badge>
                ) : (
                  <Badge tone="muted" icon={CircleMinus}>
                    수집 꺼짐
                  </Badge>
                )}
                <MockBadge log={success ?? attempt} />
              </div>
              <p className="mt-1 text-xs text-muted-foreground">출처: {source.attribution}</p>
              {source.enabled ? null : <p className="mt-1 text-sm text-muted-foreground">서버에서 수집을 껐거나 키가 설정되지 않았어요.</p>}
            </div>
            {success ? (
              <Facts items={[...successFacts(success), ["받은 품목", success.item_count === null ? "—" : `${countText(success.item_count)}개`]]} />
            ) : (
              <p className="text-sm text-muted-foreground">아직 성공한 수집이 없어요.</p>
            )}
            {attempt && state ? (
              <div className="border-t pt-3">
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <span className="text-muted-foreground">최근 시도</span>
                  <Badge {...SYNC_BADGE[state.kind]}>{state.label}</Badge>
                  <span className="tabular-nums">{formatKstDateTime(attempt.started_at) ?? "확인 불가"}</span>
                </div>
                {state.detail ? <p className="mt-1 text-sm">{state.detail}</p> : null}
              </div>
            ) : (
              <p className="border-t pt-3 text-sm text-muted-foreground">아직 수집을 시도하지 않았어요.</p>
            )}
          </li>
        );
      })}
    </ul>
  );
}
