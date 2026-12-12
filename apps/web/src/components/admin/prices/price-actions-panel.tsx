"use client";

import { useId, useRef, useState, useTransition } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Ban, PencilLine } from "lucide-react";

import { revokePriceAction, type StoreContext } from "@/app/admin/price-actions";
import { PriceForm } from "@/components/admin/prices/price-form";
import { ConfirmBox } from "@/components/admin/products/confirm-box";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { REASON_MAX, validateRevoke, type PriceRecord } from "@/lib/admin/prices";
import type { Product } from "@/lib/admin/products";

/** 현재 가격의 정정·철회. 철회는 사유 입력 → 화면 안 확인 → 저장. 정정은 원본 값을 채운 폼. */
export function PriceActionsPanel({ record, product, context }: { record: PriceRecord; product: Product | null; context: StoreContext | null }) {
  const id = useId();
  const router = useRouter();
  const [mode, setMode] = useState<"idle" | "correct" | "revoke" | "revoke-confirm">("idle");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [latest, setLatest] = useState<string | undefined>();
  const [pending, startTransition] = useTransition();
  const revokeButton = useRef<HTMLButtonElement>(null);
  const reasonRef = useRef<HTMLTextAreaElement>(null);

  function askRevoke(event: React.FormEvent) {
    event.preventDefault();
    const validated = validateRevoke({ reason });
    if (!validated.ok) {
      setError(validated.fieldErrors.reason ?? null);
      reasonRef.current?.focus();
      return;
    }
    setError(null);
    setMode("revoke-confirm");
  }

  function revoke() {
    startTransition(async () => {
      const result = await revokePriceAction(record.id, { reason });
      if (result.ok) {
        setMode("idle");
        router.replace(`/admin/prices/${record.id}?revoked=1`);
        router.refresh();
        return;
      }
      setError(result.failure.fieldErrors.reason ?? result.failure.formError);
      setLatest(result.failure.latestPriceId);
    });
  }

  if (mode === "correct") {
    return context ? (
      <section aria-labelledby={`${id}-correct`} className="flex flex-col gap-3">
        <h2 id={`${id}-correct`} className="text-lg font-bold">
          가격 정정
        </h2>
        <p className="text-sm text-muted-foreground">원본 값이 채워져 있어요. 고칠 값만 바꿔 주세요.</p>
        <PriceForm mode="correct" original={record} product={product} context={context} />
        <Button type="button" variant="ghost" className="self-start" onClick={() => setMode("idle")}>
          정정 그만두기
        </Button>
      </section>
    ) : (
      <p role="alert" className="text-sm font-medium text-red-700">
        정정에 필요한 출처·행사 목록을 불러오지 못했어요. 화면을 새로 고친 뒤 다시 시도해 주세요.
      </p>
    );
  }

  return (
    <section aria-label="가격 바꾸기" className="flex flex-col gap-3 rounded-xl border bg-surface p-4">
      {mode === "idle" ? (
        <div className="flex flex-col gap-2 sm:flex-row">
          <Button type="button" onClick={() => setMode("correct")}>
            <PencilLine aria-hidden />
            정정하기
          </Button>
          <Button ref={revokeButton} type="button" variant="outline" onClick={() => setMode("revoke")}>
            <Ban aria-hidden />
            철회하기
          </Button>
        </div>
      ) : (
        <form onSubmit={askRevoke} noValidate className="flex flex-col gap-2">
          <Label htmlFor={`${id}-reason`}>철회 사유</Label>
          <textarea
            ref={reasonRef}
            id={`${id}-reason`}
            value={reason}
            maxLength={REASON_MAX}
            rows={3}
            autoFocus
            disabled={pending || mode === "revoke-confirm"}
            aria-invalid={error ? true : undefined}
            aria-describedby={`${id}-reason-hint${error ? ` ${id}-reason-error` : ""}`}
            onChange={(event) => setReason(event.target.value)}
            className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-base outline-none focus-visible:ring-[3px] focus-visible:ring-ring aria-invalid:border-red-700"
          />
          <p id={`${id}-reason-hint`} className="text-xs text-muted-foreground">
            예: 다른 상품 가격을 잘못 입력. 철회하면 사용자 화면에서 빠지고 기록은 남아요.
          </p>
          {error && mode === "revoke" ? (
            <p id={`${id}-reason-error`} className="text-sm font-medium text-red-700">
              {error}
            </p>
          ) : null}
          {mode === "revoke" ? (
            <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  setMode("idle");
                  setError(null);
                }}
              >
                취소
              </Button>
              <Button type="submit">철회 확인</Button>
            </div>
          ) : (
            <ConfirmBox
              title="이 가격을 철회할까요?"
              description="철회한 가격은 다시 살리거나 정정할 수 없어요. 다시 올리려면 새 가격으로 입력해요."
              confirmLabel="철회"
              pendingLabel="철회 중…"
              pending={pending}
              error={error}
              onConfirm={revoke}
              onCancel={() => {
                setMode("revoke");
                setError(null);
                setTimeout(() => reasonRef.current?.focus(), 0);
              }}
            />
          )}
          {latest ? (
            <Link href={`/admin/prices/${latest}`} className="text-sm font-medium underline underline-offset-4">
              최신 정정본 보기
            </Link>
          ) : null}
        </form>
      )}
    </section>
  );
}
