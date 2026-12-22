"use client";

import { useCallback, useState } from "react";
import { Download, EyeOff, ShieldAlert, ShieldCheck, ShieldOff } from "lucide-react";

import { RedactionEditor } from "@/components/admin/collections/redaction-editor";
import { useLeaveGuard } from "@/components/admin/collections/use-leave-guard";
import { StartExtraction, useExtractionRequest } from "@/components/admin/review/extraction-state";
import { Button } from "@/components/ui/button";
import { contentHref, formatBytes } from "@/lib/admin/collections";
import type { AdminCollection, AdminCollectionImage } from "@/lib/admin/collections-types";
import { canStartExtraction } from "@/lib/admin/review";
import { switchDecision } from "@/lib/admin/redaction-switch";
import { aiReadyCount, REDACTION_STATUS_LABELS, redactionStatus, type RedactionStatus } from "@/lib/admin/redaction";
import { cn } from "@/lib/utils";

const STATUS_ICON: Record<RedactionStatus, typeof ShieldCheck> = { needed: ShieldAlert, done: ShieldCheck, no_pii: ShieldCheck, optional: ShieldOff, applied: ShieldCheck };

function RedactionBadge({ status }: { status: RedactionStatus }) {
  const Icon = STATUS_ICON[status];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-semibold whitespace-nowrap",
        status === "needed" && "border-amber-300 bg-amber-50 text-amber-900",
        (status === "done" || status === "no_pii" || status === "applied") && "border-primary/30 bg-accent text-primary",
        status === "optional" && "border-dashed border-muted-foreground/50 bg-muted text-muted-foreground",
      )}
    >
      <Icon aria-hidden className="size-3.5" />
      {REDACTION_STATUS_LABELS[status]}
    </span>
  );
}

/**
 * '올림 완료' 수집의 사진 목록 + 가림 편집(T12). 영수증은 가림이 끝나야 AI 전송 준비가 된다(실제 전송은 T13).
 * 원본은 내려받기 링크로만(위치 정보가 있을 수 있음). 화면에는 보기용·가린 본만 그린다.
 */
export function RedactionGallery({ collection }: { collection: AdminCollection }) {
  const [images, setImages] = useState<AdminCollectionImage[]>(() => (collection.images ?? []).filter((image) => image.status === "VERIFIED"));
  const [editingId, setEditingId] = useState<string | null>(null);
  // 열려 있는 편집기가 알려 주는 상태. 저장 안 한 변경(dirty)이 있으면 전환 전에 묻고, 저장·해제 중(busy)이면 전환을 막는다
  const [status, setStatus] = useState({ dirty: false, busy: false });
  const [pendingTo, setPendingTo] = useState<{ to: string | null } | null>(null);
  const extraction = useExtractionRequest(collection.id);
  const guard = useLeaveGuard(editingId !== null && (status.dirty || status.busy));
  const { ready, total } = aiReadyCount({ ...collection, images });
  const receipt = collection.collection_type === "RECEIPT";

  const update = useCallback((next: AdminCollectionImage) => setImages((current) => current.map((image) => (image.id === next.id ? next : image))), []);
  const onStatus = useCallback((next: { dirty: boolean; busy: boolean }) => {
    setStatus((current) => (current.dirty === next.dirty && current.busy === next.busy ? current : next));
    // 저장·해제·조회가 시작되면 열려 있던 전환 확인은 닫는다(확인한 상태와 달라졌다)
    if (next.busy) setPendingTo(null);
  }, []);

  const switchTo = (to: string | null) => {
    if (switchDecision(status, false) === "blocked") return; // 확인 창에서도 진행 중에는 옮기지 못한다
    setEditingId(to);
    setStatus({ dirty: false, busy: false });
    setPendingTo(null);
  };
  /** 다른 사진으로 옮기거나 닫는다. 진행 중이면 막고, 저장 안 한 변경이 있으면 먼저 묻는다. */
  const request = (to: string | null) => {
    const decision = switchDecision(status, editingId !== null);
    if (decision === "blocked") return;
    if (decision === "ask") setPendingTo({ to });
    else switchTo(to);
  };

  return (
    <div className="flex flex-col gap-4">
      <p role="status" className={cn("flex items-center gap-2 rounded-lg border p-3 text-sm font-medium", ready === total && total > 0 ? "bg-accent" : "bg-amber-50 text-amber-900")}>
        {ready === total && total > 0 ? <ShieldCheck aria-hidden className="size-4 text-primary" /> : <ShieldAlert aria-hidden className="size-4" />}
        AI 전송 준비 {ready}/{total}장
        {receipt && ready < total ? <span className="font-normal">· 영수증은 모든 사진의 가림을 마쳐야 해요</span> : null}
      </p>
      {canStartExtraction(collection.status) ? <StartExtraction collectionId={collection.id} blocked={editingId !== null && (status.dirty || status.busy)} request={extraction} /> : null}
      {pendingTo && !status.busy ? (
        <div role="alertdialog" aria-label="저장하지 않은 변경" className="flex flex-col gap-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          <p>저장하지 않은 변경이 있어요. {pendingTo.to === null ? "닫으면" : "다른 사진으로 옮기면"} 그린 상자가 사라져요.</p>
          <div className="flex gap-2">
            <Button type="button" variant="outline" autoFocus onClick={() => setPendingTo(null)}>
              계속 편집
            </Button>
            <Button type="button" className="bg-red-700 text-white hover:bg-red-800" onClick={() => switchTo(pendingTo.to)}>
              버리고 {pendingTo.to === null ? "닫기" : "옮기기"}
            </Button>
          </div>
        </div>
      ) : null}
      {guard.attempt ? (
        <div role="alertdialog" aria-label="화면 이동 확인" className="flex flex-col gap-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          <p>{status.busy ? "지금 저장하거나 불러오는 중이에요. 나가면 결과를 확인하지 못할 수 있어요." : "저장하지 않은 변경이 있어요. 나가면 그린 상자가 사라져요."}</p>
          <div className="flex gap-2">
            <Button type="button" variant="outline" autoFocus onClick={guard.stay}>
              머무르기
            </Button>
            <Button type="button" className="bg-red-700 text-white hover:bg-red-800" onClick={guard.leave}>
              나가기
            </Button>
          </div>
        </div>
      ) : null}
      {/* 추출을 시작하는 동안에는 가림 편집을 막는다: 그때 그린 상자는 상태가 바뀌면 사라진다 */}
      <ol className={cn("grid gap-4 sm:grid-cols-2", extraction.busy && "opacity-60")} aria-label="사진" inert={extraction.busy}>
        {images.map((image) => {
          const editing = editingId === image.id;
          const redactionState = redactionStatus(collection.collection_type, image);
          const display = contentHref(collection.id, image.id, "display");
          const redacted = image.redaction ? contentHref(collection.id, image.id, "redacted") : null;
          const original = contentHref(collection.id, image.id, "original");
          return (
            <li key={image.id} className={cn("flex flex-col gap-2 rounded-xl border bg-surface p-3", editing && "sm:col-span-2")}>
              <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                <span className="font-bold">{image.position}번</span>
                <RedactionBadge status={redactionState} />
              </div>
              {editing ? (
                <RedactionEditor
                  collectionId={collection.id}
                  collectionType={collection.collection_type}
                  image={image}
                  onImageChange={update}
                  onRequestClose={() => request(null)}
                  onStatus={onStatus}
                />
              ) : null}
              {redacted ? (
                <figure className="flex flex-col gap-1">
                  <a href={redacted} target="_blank" rel="noopener" className="block overflow-hidden rounded-lg border bg-muted">
                    {/* eslint-disable-next-line @next/next/no-img-element -- 관리자 전용 이미지(같은 출처 프록시, no-store) */}
                    <img key={image.redaction?.id} src={redacted} alt={`${image.position}번 사진의 가린 본`} className="max-h-[480px] w-full object-contain" />
                  </a>
                  <figcaption className="text-xs text-muted-foreground">가린 본(검게 칠한 결과) · {image.redaction?.redacted_by_name ?? "운영자"}</figcaption>
                </figure>
              ) : display && !editing ? (
                <a href={display} target="_blank" rel="noopener" className="block overflow-hidden rounded-lg border bg-muted">
                  {/* eslint-disable-next-line @next/next/no-img-element -- 관리자 전용 이미지(같은 출처 프록시, no-store) */}
                  <img src={display} alt={`${image.position}번 사진`} loading="lazy" className="max-h-[480px] w-full object-contain" />
                </a>
              ) : null}
              {!editing ? (
                <div className="flex flex-wrap items-center gap-2">
                  <Button type="button" variant={redactionState === "needed" ? "default" : "outline"} size="sm" disabled={status.busy} onClick={() => request(image.id)}>
                    <EyeOff aria-hidden />
                    {image.redaction ? "가림 고치기" : receipt ? "가리기" : "가리기(선택)"}
                  </Button>
                  {original ? (
                    <a href={original} download className="inline-flex items-center gap-1 text-sm font-medium underline underline-offset-4">
                      <Download aria-hidden className="size-4" />
                      원본 내려받기
                    </a>
                  ) : null}
                  <span className="text-xs text-muted-foreground">
                    {[image.format, image.width && image.height ? `${image.width}×${image.height}` : null, image.byte_size ? formatBytes(image.byte_size) : null].filter(Boolean).join(" · ")}
                  </span>
                </div>
              ) : null}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
