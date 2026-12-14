"use client";

import { useEffect, useId, useRef, useState } from "react";
import Link from "next/link";
import { CircleAlert, CircleCheck, CloudCheck, ImageOff, LoaderCircle, RotateCcw, Upload } from "lucide-react";

import { Button } from "@/components/ui/button";
import { FILE_ACCEPT, FILE_PROBLEM_MESSAGES, REJECTION_MESSAGES, contentHref, formatBytes } from "@/lib/admin/collections";
import type { Slot, SlotFailure } from "@/lib/admin/upload-machine";
import { cn } from "@/lib/utils";

/** 브라우저 로컬 미리보기(object URL). 파일이 바뀌거나 화면을 떠나면 해제한다. HEIC 등 그릴 수 없는 형식은 자리표시. */
export function LocalPreview({ file, alt }: { file: Blob; alt: string }) {
  const [url, setUrl] = useState<string | null>(null);
  const [broken, setBroken] = useState(false);
  useEffect(() => {
    const objectUrl = URL.createObjectURL(file);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- object URL은 만든 뒤 해제까지 이 효과가 소유한다
    setUrl(objectUrl);
    setBroken(false);
    return () => URL.revokeObjectURL(objectUrl);
  }, [file]);
  if (!url || broken) return <PreviewPlaceholder label={broken ? "미리보기 없음" : ""} />;
  // eslint-disable-next-line @next/next/no-img-element -- blob: 주소는 next/image 최적화 대상이 아니다
  return <img src={url} alt={alt} className="size-full object-cover" onError={() => setBroken(true)} />;
}

export function PreviewPlaceholder({ label }: { label: string }) {
  return (
    <span className="flex size-full flex-col items-center justify-center gap-1 bg-muted text-xs text-muted-foreground">
      <ImageOff aria-hidden className="size-6" />
      {label}
    </span>
  );
}

export function failureMessage(failure: SlotFailure): string {
  switch (failure.kind) {
    case "local":
      return FILE_PROBLEM_MESSAGES[failure.problem];
    case "rejected":
      return REJECTION_MESSAGES[failure.type];
    case "upload_failed":
      return "올리지 못했어요. 연결을 확인하고 다시 시도해 주세요.";
    case "verify_failed":
      return "올렸지만 확인하지 못했어요. 다시 확인해 주세요.";
    case "check_failed":
      return "이 사진이 서버에 올라가 있는지 알아보지 못했어요. 다시 알아봐 주세요.";
    case "untrusted_url":
      return "업로드 주소를 확인할 수 없어 올리지 않았어요. 운영 담당에게 알려 주세요.";
    case "conflict":
      return "다른 화면에서 이 사진이 바뀌었어요. 확인하지 않고 멈췄으니 올릴 사진을 다시 골라 주세요.";
  }
}

/** 실패 중 '같은 파일로 다시'가 되는 것(나머지는 다른 파일을 골라야 한다). */
export function retryable(failure: SlotFailure): boolean {
  return failure.kind === "upload_failed" || failure.kind === "verify_failed" || failure.kind === "check_failed" || failure.kind === "untrusted_url";
}

type SlotActions = {
  onRetry?: (position: number) => void;
  onReplace?: (position: number, file: File) => void;
  /** 이어 올리기: 서버에 있던 원본으로 확인 */
  onConfirmServerCopy?: (position: number) => void;
};

/**
 * 장별 상태 목록. 오류는 그 장 자리에 보여 주고(role=alert 없이 목록 안 텍스트, 전체 알림은 위쪽 live 영역),
 * 그 장만 다시 하거나 다른 파일을 고른다.
 */
export function UploadSlots({
  slots,
  collectionId,
  actions,
  disabled,
}: {
  slots: Slot[];
  collectionId: string | null;
  actions: SlotActions;
  disabled: boolean;
}) {
  return (
    <ol className="grid gap-3 sm:grid-cols-2" aria-label="사진별 상태">
      {slots.map((slot) => (
        <SlotRow key={slot.position} slot={slot} collectionId={collectionId} actions={actions} disabled={disabled} />
      ))}
    </ol>
  );
}

function SlotRow({ slot, collectionId, actions, disabled }: { slot: Slot; collectionId: string | null; actions: SlotActions; disabled: boolean }) {
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const { state } = slot;
  const failed = state.kind === "failed" ? state.failure : null;
  const needsFile = state.kind === "needs_file" || state.kind === "on_server" || (failed !== null && !retryable(failed));
  // 확인된 장은 서버가 확인한 사진(보기용)을 보여 준다: 서버에 있던 원본으로 확인했으면 로컬 파일과 다를 수 있다
  const serverImage = state.kind === "verified" && collectionId && slot.imageId ? contentHref(collectionId, slot.imageId, "display") : null;
  const statusId = `${inputId}-status`;

  return (
    <li className={cn("flex gap-3 rounded-xl border bg-surface p-3", failed && "border-red-300")} aria-describedby={statusId}>
      <span className="size-20 shrink-0 overflow-hidden rounded-lg border">
        {serverImage ? (
          // eslint-disable-next-line @next/next/no-img-element -- 관리자 전용 이미지(같은 출처 프록시, no-store)는 next/image를 거치지 않는다
          <img src={serverImage} alt={`${slot.position}번 사진(서버에서 확인한 사진)`} className="size-full object-cover" />
        ) : slot.file ? (
          <LocalPreview file={slot.file} alt={`${slot.position}번 사진 미리보기`} />
        ) : (
          <PreviewPlaceholder label="" />
        )}
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-1.5">
        <p className="text-sm font-bold">
          {slot.position}번 사진{slot.file && !slot.serverCopy ? <span className="ml-1 font-normal text-muted-foreground">({formatBytes(slot.file.size)})</span> : null}
        </p>
        <SlotStatus slot={slot} id={statusId} />
        {failed?.kind === "rejected" && failed.existingCollectionId ? (
          <Link href={`/admin/collections/${failed.existingCollectionId}`} className="text-sm font-medium underline underline-offset-4">
            이미 올린 수집 보기
          </Link>
        ) : null}
        <div className="flex flex-wrap gap-2">
          {failed && retryable(failed) && actions.onRetry ? (
            <Button type="button" size="sm" variant="outline" disabled={disabled} onClick={() => actions.onRetry?.(slot.position)}>
              <RotateCcw aria-hidden />
              {failed.kind === "verify_failed" || failed.kind === "check_failed" ? "다시 확인" : "다시 올리기"}
            </Button>
          ) : null}
          {state.kind === "on_server" && actions.onConfirmServerCopy ? (
            <Button type="button" size="sm" disabled={disabled} onClick={() => actions.onConfirmServerCopy?.(slot.position)}>
              <CloudCheck aria-hidden />
              올라간 사진으로 확인
            </Button>
          ) : null}
          {needsFile && actions.onReplace ? (
            <>
              {/* 버튼이 파일 선택 창을 연다. 입력 자체는 접근성 트리에서 뺀다(hidden) */}
              <input
                ref={inputRef}
                type="file"
                accept={FILE_ACCEPT}
                hidden
                onChange={(event) => {
                  const file = event.currentTarget.files?.[0];
                  event.currentTarget.value = "";
                  if (file) actions.onReplace?.(slot.position, file);
                }}
              />
              <Button type="button" size="sm" variant="outline" disabled={disabled} onClick={() => inputRef.current?.click()}>
                <Upload aria-hidden />
                {slot.file || failed || state.kind === "on_server" ? "다른 사진 고르기" : "사진 고르기"}
              </Button>
            </>
          ) : null}
        </div>
      </div>
    </li>
  );
}

function SlotStatus({ slot, id }: { slot: Slot; id: string }) {
  const { state } = slot;
  switch (state.kind) {
    case "needs_file":
      return (
        <p id={id} className="text-sm text-muted-foreground">
          아직 올리지 않았어요. 사진을 골라 주세요.
        </p>
      );
    case "checking":
      return (
        <p id={id} className="flex items-center gap-1 text-sm text-muted-foreground">
          <LoaderCircle aria-hidden className="size-4 animate-spin" />
          서버에 올라가 있는지 알아보는 중…
        </p>
      );
    case "on_server":
      return (
        <p id={id} className="text-sm">
          서버에 올라간 사진이 있어요(아직 확인 전, 이 화면에서 올린 것인지 알 수 없어요). 그 사진으로 확인하거나 다른 사진으로 바꿀 수 있어요.
        </p>
      );
    case "ready":
      return (
        <p id={id} className="text-sm text-muted-foreground">
          올릴 준비가 됐어요.
        </p>
      );
    case "uploading": {
      const percent = state.total > 0 ? Math.min(100, Math.round((state.loaded / state.total) * 100)) : 0;
      return (
        <div id={id} className="flex flex-col gap-1">
          <p className="flex items-center gap-1 text-sm">
            <LoaderCircle aria-hidden className="size-4 animate-spin" />
            올리는 중 {percent}%
          </p>
          <div role="progressbar" aria-label={`${slot.position}번 사진 올리기`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} className="h-1.5 overflow-hidden rounded-full bg-muted">
            <div className="h-full bg-primary transition-[width]" style={{ width: `${percent}%` }} />
          </div>
        </div>
      );
    }
    case "verifying":
      return (
        <p id={id} className="flex items-center gap-1 text-sm">
          <LoaderCircle aria-hidden className="size-4 animate-spin" />
          사진을 확인하는 중…
        </p>
      );
    case "verified":
      return (
        <p id={id} className="flex items-center gap-1 text-sm font-medium text-primary">
          <CircleCheck aria-hidden className="size-4" />
          {slot.own ? "확인 완료" : slot.serverCopy ? "올라간 사진으로 확인했어요" : "앞서(또는 다른 화면에서) 확인된 사진이에요. 사진을 보고 완료해 주세요."}
        </p>
      );
    case "failed":
      return (
        <p id={id} className="flex items-start gap-1 text-sm font-medium text-red-700">
          <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
          {failureMessage(state.failure)}
        </p>
      );
  }
}
