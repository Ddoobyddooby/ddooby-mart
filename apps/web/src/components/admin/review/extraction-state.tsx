"use client";

import { useState, useTransition } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, CircleAlert, Clock, LoaderCircle, RefreshCw, RotateCcw, ScanText, ShieldAlert } from "lucide-react";

import { Button } from "@/components/ui/button";
import { adminLoginHref } from "@/lib/admin/redirect";
import type { CallResult } from "@/lib/admin/collections-client";
import { extractionFailureText, failureView, type Extraction } from "@/lib/admin/review";
import { createReviewApi, type ReviewApi } from "@/lib/admin/review-client";
import { cn } from "@/lib/utils";

/** 추출 시작·재시도·되돌리기 공통. 실패해도 상태를 다시 읽는다: 추출이 길어 응답만 끊겼으면 '처리 중'으로 바뀌어 있다. */
export function useExtractionRequest(collectionId: string) {
  const router = useRouter();
  const [sending, setSending] = useState(false);
  // 응답 뒤 새 상태를 받을 때까지도 진행 중으로 본다(그 사이 연 가림 편집은 화면이 바뀌며 사라진다)
  const [refreshing, startRefresh] = useTransition();
  const [error, setError] = useState<string | null>(null);
  async function send(request: (api: ReviewApi) => Promise<CallResult<Extraction>>) {
    setSending(true);
    setError(null);
    const result = await request(createReviewApi());
    setSending(false);
    if (!result.ok && result.status === 401) return router.push(adminLoginHref(`/admin/collections/${collectionId}`));
    if (!result.ok) setError(extractionFailureText(result));
    startRefresh(() => router.refresh());
  }
  return { busy: sending || refreshing, error, send };
}

/** 올림 완료 수집의 'AI 추출 시작'. blocked: 저장하지 않은 가림 변경이 있다(시작하면 사라진다). */
export function StartExtraction({ collectionId, blocked, request }: { collectionId: string; blocked: boolean; request: ReturnType<typeof useExtractionRequest> }) {
  const { busy, error, send } = request;
  return (
    <div className="flex flex-col items-start gap-2">
      <Button type="button" disabled={busy || blocked} aria-busy={busy} onClick={() => void send((api) => api.startExtraction(collectionId))}>
        {busy ? <LoaderCircle aria-hidden className="animate-spin" /> : <ScanText aria-hidden />}
        {busy ? "추출하는 중…" : "추출 시작"}
      </Button>
      {blocked ? <p className="text-sm text-muted-foreground">가림 변경을 저장하거나 버린 뒤 시작할 수 있어요.</p> : null}
      {error ? (
        <p role="alert" className="text-sm font-medium text-red-700">
          {error}
        </p>
      ) : null}
    </div>
  );
}

function StateCard({ icon: Icon, tone, title, children, actions, error }: { icon: typeof Clock; tone: "good" | "bad"; title: string; children: React.ReactNode; actions?: React.ReactNode; error?: string | null }) {
  return (
    <section aria-labelledby="extraction-state-title" className="mx-auto mt-10 mb-8 flex w-full max-w-2xl flex-col items-center gap-3 rounded-xl border bg-surface px-6 py-12 text-center">
      <span className={cn("flex size-16 items-center justify-center rounded-full", tone === "good" ? "bg-accent text-primary" : "bg-red-50 text-red-700")}>
        <Icon aria-hidden className="size-8" />
      </span>
      <h2 id="extraction-state-title" className="text-xl font-bold">
        {title}
      </h2>
      <div className="flex flex-col gap-1 text-sm text-muted-foreground">{children}</div>
      {error ? (
        <p role="alert" className="text-sm font-medium text-red-700">
          {error}
        </p>
      ) : null}
      <div className="mt-4 flex flex-wrap justify-center gap-2">
        <Button asChild variant="outline">
          <Link href="/admin/collections">
            <ArrowLeft aria-hidden />
            수집 목록
          </Link>
        </Button>
        {actions}
      </div>
    </section>
  );
}

/** 처리 중. 진행률은 알 수 없어 보여 주지 않고, 새로고침으로 상태를 확인한다. */
export function ProcessingState() {
  const router = useRouter();
  const [pending, start] = useTransition();
  return (
    <StateCard
      icon={LoaderCircle}
      tone="good"
      title="AI가 사진을 읽는 중이에요"
      actions={
        <Button type="button" disabled={pending} onClick={() => start(() => router.refresh())}>
          <RefreshCw aria-hidden className={cn(pending && "animate-spin")} />
          새로고침
        </Button>
      }
    >
      <p>끝나면 이 화면에서 품목을 검수할 수 있어요.</p>
      <p>10분이 지나도 끝나지 않으면 실패로 바뀌고 다시 추출할 수 있어요.</p>
    </StateCard>
  );
}

/** 추출 실패. 다시 추출 / 가림 수정으로 되돌리기 / 목록만 — 해당하는 하나만 보인다. */
export function FailedState({ extraction }: { extraction: Extraction }) {
  const { busy, error, send } = useExtractionRequest(extraction.collection_id);
  const view = failureView(extraction);
  const recover = (action: "retry" | "revert") => send((api) => api.recover(extraction.collection_id, action, extraction.current_attempt_id));

  return (
    <StateCard
      icon={view.action === "revert" ? ShieldAlert : view.action === "retry" ? Clock : CircleAlert}
      tone="bad"
      title={view.title}
      error={error}
      actions={
        view.action === "list" ? null : (
          <Button type="button" disabled={busy} aria-busy={busy} onClick={() => void recover(view.action === "retry" ? "retry" : "revert")}>
            {busy ? <LoaderCircle aria-hidden className="animate-spin" /> : view.action === "retry" ? <RefreshCw aria-hidden /> : <RotateCcw aria-hidden />}
            {view.action === "retry" ? (busy ? "추출하는 중…" : `다시 추출(남은 횟수 ${view.remaining}/${extraction.attempts_limit})`) : "가림 수정으로 되돌리기"}
          </Button>
        )
      }
    >
      <p>{view.reason}</p>
      {view.action === "retry" ? <p>같은 사진으로 다시 추출해요.</p> : null}
      {view.action === "revert" ? <p>되돌린 뒤 사진과 가림을 확인해 주세요. 추출 횟수는 줄지 않았어요.</p> : null}
    </StateCard>
  );
}
