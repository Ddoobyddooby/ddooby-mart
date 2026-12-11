"use client";

import { useEffect, useId, useRef } from "react";
import { LoaderCircle, TriangleAlert } from "lucide-react";

import { Button } from "@/components/ui/button";

/**
 * 화면 안 확인 UI(confirm() 대신, T06 행 확인과 같은 모양). 열리면 확인 영역으로 포커스, Esc로 취소.
 * 닫힌 뒤 포커스를 어디로 돌릴지는 부르는 쪽이 정한다.
 */
export function ConfirmBox({
  title,
  description,
  note,
  confirmLabel,
  pendingLabel = "처리 중…",
  pending,
  error,
  onConfirm,
  onCancel,
}: {
  title: string;
  description?: string;
  /** 눈에 띄게 보여 줄 추가 안내(설명과 함께 읽힘) */
  note?: string;
  confirmLabel: string;
  pendingLabel?: string;
  pending: boolean;
  error?: string | null;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const id = useId();
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current?.focus();
  }, []);

  return (
    <div
      ref={ref}
      tabIndex={-1}
      role="group"
      aria-labelledby={`${id}-title`}
      aria-describedby={[description ? `${id}-desc` : "", note ? `${id}-note` : ""].filter(Boolean).join(" ") || undefined}
      onKeyDown={(event) => {
        if (event.key === "Escape" && !pending) onCancel();
      }}
      className="mt-3 rounded-lg border border-amber-300 bg-amber-50 p-4"
    >
      <p id={`${id}-title`} className="font-bold [overflow-wrap:anywhere]">
        {title}
      </p>
      {description ? (
        <p id={`${id}-desc`} className="mt-1 text-sm text-muted-foreground">
          {description}
        </p>
      ) : null}
      {note ? (
        <p id={`${id}-note`} className="mt-2 flex items-start gap-1.5 text-sm font-semibold text-amber-900">
          <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
          <span>{note}</span>
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="mt-2 text-sm font-medium text-red-700">
          {error}
        </p>
      ) : null}
      <div className="mt-3 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button type="button" variant="outline" onClick={onCancel} disabled={pending}>
          취소
        </Button>
        <Button type="button" onClick={onConfirm} disabled={pending} aria-busy={pending}>
          {pending ? (
            <>
              <LoaderCircle aria-hidden className="animate-spin" />
              {pendingLabel}
            </>
          ) : (
            confirmLabel
          )}
        </Button>
      </div>
    </div>
  );
}
