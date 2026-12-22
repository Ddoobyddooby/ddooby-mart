"use client";

import { useState } from "react";
import { ChevronLeft, ChevronRight, EyeOff, ImageOff, ZoomIn, ZoomOut } from "lucide-react";

import { Badge } from "@/components/admin/review/review-badge";
import { Button } from "@/components/ui/button";
import { contentHref } from "@/lib/admin/collections";
import type { AdminCollection } from "@/lib/admin/collections-types";

const ZOOM_MIN = 100;
const ZOOM_MAX = 400;
const ZOOM_STEP = 50;

/**
 * 근거 이미지. 가린 본이 있으면 가린 본만 그린다. 영수증은 가린 본이 없으면 아무것도 그리지 않는다(BR-017).
 * 추출 결과에는 근거 장 번호만 있고 좌표가 없어 품목 위치는 표시하지 않는다.
 */
export function EvidenceViewer({ collection, position, evidence, onPosition }: { collection: AdminCollection; position: number; evidence: number[]; onPosition: (position: number) => void }) {
  const [zoom, setZoom] = useState(ZOOM_MIN);
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const images = collection.images ?? [];
  const index = Math.max(0, images.findIndex((image) => image.position === position));
  const image = images[index];
  const redacted = Boolean(image?.redaction);
  const src = image && (redacted || collection.collection_type !== "RECEIPT") ? contentHref(collection.id, image.id, redacted ? "redacted" : "display") : null;
  const step = (delta: number) => {
    const next = images[index + delta];
    if (next) onPosition(next.position);
  };

  return (
    <section aria-label="근거 이미지" className="flex flex-col overflow-hidden rounded-xl border bg-surface lg:sticky lg:top-4 lg:h-[calc(100dvh-8rem)]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b p-3">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-bold text-primary">근거 이미지</h2>
          {redacted ? (
            <Badge tone="muted" icon={EyeOff}>
              가린 본
            </Badge>
          ) : null}
        </div>
        <div className="flex items-center gap-1">
          <Button type="button" variant="ghost" size="sm" aria-label="이전 장" disabled={index === 0} onClick={() => step(-1)}>
            <ChevronLeft aria-hidden />
          </Button>
          <span aria-live="polite" className="text-sm tabular-nums">
            {images.length > 0 ? index + 1 : 0} / {images.length}
          </span>
          <Button type="button" variant="ghost" size="sm" aria-label="다음 장" disabled={index >= images.length - 1} onClick={() => step(1)}>
            <ChevronRight aria-hidden />
          </Button>
          <Button type="button" variant="ghost" size="sm" aria-label="축소" disabled={zoom <= ZOOM_MIN} onClick={() => setZoom(zoom - ZOOM_STEP)}>
            <ZoomOut aria-hidden />
          </Button>
          <span className="w-11 text-center text-sm tabular-nums">{zoom}%</span>
          <Button type="button" variant="ghost" size="sm" aria-label="확대" disabled={zoom >= ZOOM_MAX} onClick={() => setZoom(zoom + ZOOM_STEP)}>
            <ZoomIn aria-hidden />
          </Button>
        </div>
      </div>
      {evidence.length > 1 ? (
        <div className="flex flex-wrap items-center gap-1 border-b px-3 py-2 text-sm">
          <span className="mr-1 text-muted-foreground">이 품목의 근거</span>
          {evidence.map((number) => (
            <Button key={number} type="button" size="sm" variant={number === image?.position ? "default" : "outline"} aria-pressed={number === image?.position} onClick={() => onPosition(number)}>
              {number}번
            </Button>
          ))}
        </div>
      ) : null}
      {/* 확대하면 이 영역 안에서 스크롤한다(키보드로도 스크롤할 수 있게 초점을 받는다) */}
      <div tabIndex={0} role="group" aria-label="이미지 보기 영역" className="min-h-64 flex-1 overflow-auto bg-muted p-3">
        {src && failedSrc !== src ? (
          // eslint-disable-next-line @next/next/no-img-element -- 관리자 전용 이미지(같은 출처 프록시, no-store)
          <img
            key={src}
            // 서버가 그린 첫 이미지는 onError가 붙기 전에 이미 실패했을 수 있다
            ref={(node) => {
              if (node?.complete && node.naturalWidth === 0) setFailedSrc(src);
            }}
            src={src}
            alt={`${image?.position}번 사진${redacted ? "의 가린 본" : ""}`}
            onError={() => setFailedSrc(src)}
            style={{ width: `${zoom}%` }}
            className="mx-auto max-w-none"
          />
        ) : (
          <p className="flex h-full min-h-56 flex-col items-center justify-center gap-2 text-center text-sm text-muted-foreground">
            <ImageOff aria-hidden className="size-6" />
            {src ? "이미지를 불러오지 못했어요. 보관 기한이 지나 지웠을 수도 있어요." : "가린 본이 없어 보여 줄 수 없어요."}
          </p>
        )}
      </div>
    </section>
  );
}
