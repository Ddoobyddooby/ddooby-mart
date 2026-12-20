"use client";

import { useState } from "react";
import { Download, EyeOff, ShieldAlert, ShieldCheck, ShieldOff } from "lucide-react";

import { RedactionEditor } from "@/components/admin/collections/redaction-editor";
import { Button } from "@/components/ui/button";
import { contentHref, formatBytes } from "@/lib/admin/collections";
import type { AdminCollection, AdminCollectionImage } from "@/lib/admin/collections-types";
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
  const { ready, total } = aiReadyCount({ ...collection, images });
  const receipt = collection.collection_type === "RECEIPT";

  const update = (next: AdminCollectionImage) => setImages((current) => current.map((image) => (image.id === next.id ? next : image)));

  return (
    <div className="flex flex-col gap-4">
      <p role="status" className={cn("flex items-center gap-2 rounded-lg border p-3 text-sm font-medium", ready === total && total > 0 ? "bg-accent" : "bg-amber-50 text-amber-900")}>
        {ready === total && total > 0 ? <ShieldCheck aria-hidden className="size-4 text-primary" /> : <ShieldAlert aria-hidden className="size-4" />}
        AI 전송 준비 {ready}/{total}장
        {receipt && ready < total ? <span className="font-normal">· 영수증은 모든 사진의 가림을 마쳐야 해요</span> : null}
      </p>
      <ol className="grid gap-4 sm:grid-cols-2" aria-label="사진">
        {images.map((image) => {
          const editing = editingId === image.id;
          const status = redactionStatus(collection.collection_type, image);
          const display = contentHref(collection.id, image.id, "display");
          const redacted = image.redaction ? contentHref(collection.id, image.id, "redacted") : null;
          const original = contentHref(collection.id, image.id, "original");
          return (
            <li key={image.id} className={cn("flex flex-col gap-2 rounded-xl border bg-surface p-3", editing && "sm:col-span-2")}>
              <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                <span className="font-bold">{image.position}번</span>
                <RedactionBadge status={status} />
              </div>
              {editing ? (
                <RedactionEditor
                  collectionId={collection.id}
                  collectionType={collection.collection_type}
                  image={image}
                  onImageChange={update}
                  onClose={() => setEditingId(null)}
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
                  <Button type="button" variant={status === "needed" ? "default" : "outline"} size="sm" onClick={() => setEditingId(image.id)}>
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
