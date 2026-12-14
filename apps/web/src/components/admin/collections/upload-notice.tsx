"use client";

import Link from "next/link";
import { CircleAlert, CircleCheck, Info } from "lucide-react";

import { adminLoginHref } from "@/lib/admin/redirect";
import { overallProgress, type MachineState } from "@/lib/admin/upload-machine";

const CREATE_MESSAGES = {
  store_missing: "마트를 골라 주세요.",
  store_inactive: "비활성 마트(또는 비활성 지역의 마트)에는 올릴 수 없어요. 다른 마트를 골라 주세요.",
  unavailable: "지금은 수집을 만들 수 없어요. 연결을 확인하고 다시 '올리기'를 눌러 주세요.",
  invalid: "요청을 처리할 수 없어요. 화면을 새로 고친 뒤 다시 시도해 주세요.",
} as const;

/** 수집 단위 알림(생성 실패·완료 실패·취소 실패·로그인 만료·다른 곳에서 바뀜). 장별 오류는 각 장 자리에 따로. */
export function UploadNotice({ state, retryPath }: { state: MachineState; retryPath: string }) {
  const { notice, phase } = state;
  if (notice?.kind === "unauthenticated") {
    return (
      <Alert tone="error">
        로그인이 끝났어요. 이 화면은 그대로 두고{" "}
        <Link href={adminLoginHref(retryPath)} target="_blank" className="underline underline-offset-4">
          새 창에서 다시 로그인
        </Link>
        한 뒤 실패한 사진을 다시 올려 주세요.
      </Alert>
    );
  }
  if (notice?.kind === "create_failed") return <Alert tone="error">{CREATE_MESSAGES[notice.reason]}</Alert>;
  if (notice?.kind === "finalize_failed") return <Alert tone="error">모든 사진을 확인했지만 완료 처리를 하지 못했어요. &lsquo;다시 완료하기&rsquo;를 눌러 주세요.</Alert>;
  if (notice?.kind === "cancel_failed") return <Alert tone="error">수집을 취소하지 못했어요. 잠시 후 다시 눌러 주세요.</Alert>;
  if (phase === "stale") return <Alert tone="info">이 수집은 다른 곳에서 완료·취소됐어요. 수집 화면에서 현재 상태를 확인해 주세요.</Alert>;
  // 삭제 결과(objects_deleted)에 따른 안내는 상세 화면이 한다(CancelledNotice)
  if (phase === "cancelled") return <Alert tone="info">수집을 취소했어요.</Alert>;
  if (phase === "done") return <Alert tone="success">모든 사진을 올렸어요.</Alert>;
  return null;
}

function Alert({ tone, children }: { tone: "error" | "info" | "success"; children: React.ReactNode }) {
  const Icon = tone === "error" ? CircleAlert : tone === "success" ? CircleCheck : Info;
  return (
    <p
      role={tone === "error" ? "alert" : "status"}
      className={
        tone === "error"
          ? "flex items-start gap-2 rounded-lg border border-red-300 bg-red-50 p-3 text-sm font-medium text-red-800"
          : "flex items-start gap-2 rounded-lg border bg-accent p-3 text-sm font-medium"
      }
    >
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
      <span>{children}</span>
    </p>
  );
}

/** 전체 진행(스크린리더는 완료·실패 장수만 읽게 live 영역은 문장으로). */
export function UploadProgressSummary({ state }: { state: MachineState }) {
  const total = state.slots.length;
  if (total === 0 || state.phase === "cancelled") return null;
  const verified = state.slots.filter((slot) => slot.state.kind === "verified").length;
  const failed = state.slots.filter((slot) => slot.state.kind === "failed" || slot.state.kind === "needs_file" || slot.state.kind === "on_server").length;
  const percent = overallProgress(state.slots);
  return (
    <div className="flex flex-col gap-1.5">
      <p className="text-sm font-medium" aria-live="polite">
        {total}장 중 {verified}장 확인{failed ? `, ${failed}장은 다시 하거나 골라야 해요` : ""}
        {state.phase === "finalizing" ? " · 완료 처리 중…" : ""}
      </p>
      <div role="progressbar" aria-label="전체 진행" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} className="h-2 overflow-hidden rounded-full bg-muted">
        <div className="h-full bg-primary transition-[width]" style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}
