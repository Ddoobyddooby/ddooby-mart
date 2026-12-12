"use client";

import { useId, useRef, useState, useTransition } from "react";
import { LoaderCircle, Plus } from "lucide-react";

import { createSourceAction } from "@/app/admin/price-actions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import type { FieldErrors } from "@/lib/admin/catalog";
import {
  CREATABLE_SOURCE_TYPES,
  LABEL_MAX,
  SOURCE_TYPE_LABELS,
  STORE_REQUIRED_SOURCE_TYPES,
  validateSourceCreate,
  type PriceSource,
  type SourceType,
} from "@/lib/admin/prices";
import { cn } from "@/lib/utils";

/**
 * 출처 고르기 + 그 자리에서 새 출처 만들기. 가격 폼 안에 있어 중첩 form을 쓰지 않는다(Enter는 여기서 처리).
 * 이 마트 출처를 먼저, 공유 출처(마트 없음)를 뒤에 묶어 보여 준다.
 */
export function SourcePicker({
  id,
  storeId,
  storeName,
  sources,
  value,
  error,
  disabled,
  onChange,
  onCreated,
  onCreateStart,
  onCreateEnd,
}: {
  id: string;
  storeId: string;
  storeName: string;
  sources: PriceSource[];
  value: string;
  error?: string;
  disabled: boolean;
  onChange: (id: string) => void;
  onCreated: (source: PriceSource) => void;
  /** 새 출처 요청을 보내기 직전(T08 리뷰 S1-R1: 진행 중에는 가격 폼이 확인을 열지 않는다) */
  onCreateStart?: () => void;
  /** 새 출처 요청이 끝남. 실패면 null */
  onCreateEnd?: (created: PriceSource | null) => void;
}) {
  const formId = useId();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState({ source_type: "FLYER", label: "", shared: "false" });
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();
  const openRef = useRef<HTMLButtonElement>(null);
  const own = sources.filter((source) => source.storeId === storeId);
  const shared = sources.filter((source) => source.storeId === null);
  const storeRequired = STORE_REQUIRED_SOURCE_TYPES.includes(draft.source_type as SourceType);

  function create() {
    if (pending) return;
    const input = { ...draft, store_id: storeId, shared: storeRequired ? "false" : draft.shared };
    const validated = validateSourceCreate(input);
    if (!validated.ok) {
      const { _form: message, ...rest } = validated.fieldErrors;
      setErrors(rest);
      setFormError(message ?? null);
      return;
    }
    onCreateStart?.();
    startTransition(async () => {
      let created: PriceSource | null = null;
      try {
        const result = await createSourceAction(input);
        if (!result.ok) {
          setErrors(result.failure.fieldErrors);
          setFormError(result.failure.formError);
          return;
        }
        created = result.value;
      } finally {
        onCreateEnd?.(created);
      }
      onCreated(created);
      setOpen(false);
      setDraft({ source_type: "FLYER", label: "", shared: "false" });
      setErrors({});
      setFormError(null);
      document.getElementById(id)?.focus();
    });
  }

  const describe = (source: PriceSource) => `${SOURCE_TYPE_LABELS[source.sourceType]} · ${source.label}`;

  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>출처 (가격 근거)</Label>
      <NativeSelect
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        disabled={disabled}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-error` : `${id}-hint`}
      >
        <option value="">출처를 고르세요</option>
        {own.length ? (
          <optgroup label={`${storeName} 출처`}>
            {own.map((source) => (
              <option key={source.id} value={source.id}>
                {describe(source)}
              </option>
            ))}
          </optgroup>
        ) : null}
        {shared.length ? (
          <optgroup label="공유 출처(모든 마트)">
            {shared.map((source) => (
              <option key={source.id} value={source.id}>
                {describe(source)}
              </option>
            ))}
          </optgroup>
        ) : null}
      </NativeSelect>
      {error ? (
        <p id={`${id}-error`} className="text-sm font-medium text-red-700">
          {error}
        </p>
      ) : (
        <p id={`${id}-hint`} className="text-xs text-muted-foreground">
          어디서 본 가격인지 남겨요. 같은 전단지·영수증이면 같은 출처를 골라 주세요.
        </p>
      )}

      {!open ? (
        <Button ref={openRef} type="button" variant="outline" size="sm" className="self-start" disabled={disabled} onClick={() => setOpen(true)}>
          <Plus aria-hidden />새 출처 만들기
        </Button>
      ) : (
        <div role="group" aria-labelledby={`${formId}-title`} className="mt-1 flex flex-col gap-3 rounded-lg border border-dashed p-3">
          <p id={`${formId}-title`} className="text-sm font-bold">
            새 출처
          </p>
          {formError ? (
            <p role="alert" className="text-sm font-medium text-red-700">
              {formError}
            </p>
          ) : null}
          <div className="grid gap-3 sm:grid-cols-[auto_1fr]">
            <div className="flex min-w-0 flex-col gap-1.5">
              <Label htmlFor={`${formId}-type`}>유형</Label>
              <NativeSelect
                id={`${formId}-type`}
                value={draft.source_type}
                onChange={(event) => setDraft((current) => ({ ...current, source_type: event.target.value }))}
                disabled={pending}
                aria-invalid={errors.source_type ? true : undefined}
              >
                {CREATABLE_SOURCE_TYPES.map((type) => (
                  <option key={type} value={type}>
                    {SOURCE_TYPE_LABELS[type]}
                  </option>
                ))}
              </NativeSelect>
              {errors.source_type ? <p className="text-sm font-medium text-red-700">{errors.source_type}</p> : null}
            </div>
            <div className="flex min-w-0 flex-col gap-1.5">
              <Label htmlFor={`${formId}-label`}>이름</Label>
              <Input
                id={`${formId}-label`}
                value={draft.label}
                maxLength={LABEL_MAX}
                autoComplete="off"
                placeholder="예: 12월 2주 전단지"
                autoFocus
                disabled={pending}
                aria-invalid={errors.label ? true : undefined}
                aria-describedby={errors.label ? `${formId}-label-error` : undefined}
                onChange={(event) => setDraft((current) => ({ ...current, label: event.target.value }))}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    event.preventDefault();
                    create();
                  }
                  if (event.key === "Escape") setOpen(false);
                }}
              />
              {errors.label ? (
                <p id={`${formId}-label-error`} className="text-sm font-medium text-red-700">
                  {errors.label}
                </p>
              ) : null}
            </div>
          </div>
          {storeRequired ? (
            <p className="text-xs text-muted-foreground">{storeName}의 출처로 만들어요.</p>
          ) : (
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                className="size-4"
                checked={draft.shared === "true"}
                disabled={pending}
                onChange={(event) => setDraft((current) => ({ ...current, shared: event.target.checked ? "true" : "false" }))}
              />
              모든 마트에서 쓰는 공유 출처로 만들기
            </label>
          )}
          {errors.store_id ? <p className="text-sm font-medium text-red-700">{errors.store_id}</p> : null}
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={pending}
              onClick={() => {
                setOpen(false);
                setErrors({});
                setFormError(null);
              }}
            >
              취소
            </Button>
            <Button type="button" size="sm" onClick={create} disabled={pending} aria-busy={pending} className={cn(pending && "cursor-wait")}>
              {pending ? <LoaderCircle aria-hidden className="animate-spin" /> : null}
              출처 만들기
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
