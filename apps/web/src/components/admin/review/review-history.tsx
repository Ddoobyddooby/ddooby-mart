"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { ArrowRight, ChevronDown, ChevronUp, History, LoaderCircle, RefreshCw } from "lucide-react";

import { Button } from "@/components/ui/button";
import type { CallResult } from "@/lib/admin/collections-client";
import { formatKstDateTime } from "@/lib/admin/kst";
import { mergeById } from "@/lib/admin/list-state";
import { adminLoginHref } from "@/lib/admin/redirect";
import { createReviewApi } from "@/lib/admin/review-client";
import { actionText, changesOf, targetText, type ReviewLog, type ReviewLogPage } from "@/lib/admin/review-log";

/**
 * 검수 이력(T19). 열 때마다 처음부터 읽는다. 검수 화면과 상태를 나누지 않고, 실패해도 화면을 옮기거나 새로 고치지 않는다
 * (로그인 만료도 링크로만 안내한다). 적용하지 않은 수정과 체크가 그대로 남아야 하기 때문이다.
 */
export function ReviewHistory({ collectionId }: { collectionId: string }) {
  const [api] = useState(() => createReviewApi());
  const [open, setOpen] = useState(false);
  const [page, setPage] = useState<ReviewLogPage | null>(null);
  const [loading, setLoading] = useState(false);
  const [failure, setFailure] = useState<Extract<CallResult<never>, { ok: false }> | null>(null);
  /** 닫거나 다시 읽기 시작하면 늦게 온 앞 응답을 버린다 */
  const latest = useRef(0);

  async function load(cursor?: string) {
    const mine = ++latest.current;
    setLoading(true);
    setFailure(null);
    const result = await api.reviewLogs(collectionId, cursor);
    if (latest.current !== mine) return;
    setLoading(false);
    if (!result.ok) return setFailure(result);
    setPage((current) => (cursor && current ? { ...result.data, items: mergeById(current.items, result.data.items) } : result.data));
  }

  function toggle() {
    if (open) {
      latest.current += 1;
      setLoading(false);
    } else {
      setPage(null);
      void load();
    }
    setOpen(!open);
  }

  return (
    <section aria-labelledby="review-history-title" className="mb-6 rounded-xl border bg-surface">
      <h2 id="review-history-title">
        <button type="button" aria-expanded={open} aria-controls="review-history" onClick={toggle} className="flex w-full items-center gap-2 rounded-xl px-5 py-3 text-left font-bold hover:bg-accent">
          <History aria-hidden className="size-4 text-primary" />
          검수 이력
          {open ? <ChevronUp aria-hidden className="ml-auto size-4" /> : <ChevronDown aria-hidden className="ml-auto size-4" />}
        </button>
      </h2>
      <div id="review-history" hidden={!open} className="border-t px-5 py-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <p className="text-sm text-muted-foreground">최근에 바꾼 것부터 보여요. 가격 공개는 가격 기록에서 확인해 주세요.</p>
          <Button type="button" variant="outline" size="sm" disabled={loading} onClick={() => void load()}>
            <RefreshCw aria-hidden />
            새로고침
          </Button>
        </div>
        {page?.items.length === 0 ? <p className="py-4 text-center text-sm text-muted-foreground">아직 검수한 기록이 없어요.</p> : null}
        {page && page.items.length > 0 ? (
          <ol aria-label="검수 이력" className="flex flex-col divide-y">
            {page.items.map((log) => (
              <LogRow key={log.id} log={log} />
            ))}
          </ol>
        ) : null}
        {loading ? (
          <p role="status" className="flex items-center justify-center gap-2 py-4 text-sm text-muted-foreground">
            <LoaderCircle aria-hidden className="size-4 animate-spin" />
            불러오는 중이에요.
          </p>
        ) : failure ? (
          <div role="alert" className="flex flex-col items-center gap-3 py-4 text-center text-sm">
            <p>{failure.status === 401 ? "로그인이 만료됐어요." : failure.status === 403 ? "이 계정에는 관리자 권한이 없어요." : "검수 이력을 불러오지 못했어요."}</p>
            {failure.status === 401 ? (
              <Button asChild variant="outline">
                <Link href={adminLoginHref(`/admin/collections/${collectionId}`)}>다시 로그인</Link>
              </Button>
            ) : (
              <Button type="button" variant="outline" onClick={() => void load(page?.next_cursor ?? undefined)}>
                다시 시도
              </Button>
            )}
          </div>
        ) : page?.next_cursor ? (
          <div className="flex justify-center pt-4">
            <Button type="button" variant="outline" onClick={() => void load(page.next_cursor ?? undefined)}>
              더 보기
            </Button>
          </div>
        ) : null}
      </div>
    </section>
  );
}

function LogRow({ log }: { log: ReviewLog }) {
  const changes = changesOf(log);
  return (
    <li className="flex min-w-0 flex-col gap-1.5 py-3 text-sm">
      <p className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
        <strong>{actionText(log.action)}</strong>
        <span className="min-w-0 [overflow-wrap:anywhere]">{targetText(log)}</span>
        <span className="text-muted-foreground [overflow-wrap:anywhere]">
          {log.admin_name?.trim() || "이름 없는 관리자"} · {formatKstDateTime(log.created_at) ?? "시각 확인 불가"}
        </span>
      </p>
      {changes.length > 0 ? (
        <dl className="flex flex-col gap-1">
          {changes.map((change) => (
            <div key={change.key} className="flex flex-wrap gap-x-2">
              <dt className="text-muted-foreground">{change.label}</dt>
              <dd className="flex min-w-0 flex-wrap items-center gap-x-1.5 [overflow-wrap:anywhere]">
                <span className="min-w-0">{change.before}</span>
                <ArrowRight aria-label="에서" className="size-3.5 shrink-0 text-muted-foreground" />
                <span className="min-w-0 font-semibold">{change.after}</span>
              </dd>
            </div>
          ))}
        </dl>
      ) : null}
    </li>
  );
}
