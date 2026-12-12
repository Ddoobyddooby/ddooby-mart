"use client";

import { useId, useRef, useState, useTransition } from "react";
import { useRouter } from "next/navigation";
import { LoaderCircle, Plus } from "lucide-react";

import { createPromotionAction, loadSourcesAction } from "@/app/admin/price-actions";
import { SourcePicker } from "@/components/admin/prices/source-picker";
import { ConfirmBox } from "@/components/admin/products/confirm-box";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import type { FieldErrors, Store } from "@/lib/admin/catalog";
import { formatPeriod, kstEndAfterLastDay, kstStartOf } from "@/lib/admin/kst";
import { PROMOTION_DESCRIPTION_MAX, PROMOTION_TITLE_MAX, SOURCE_TYPE_LABELS, validatePromotionCreate, type PriceSource } from "@/lib/admin/prices";
import { cn } from "@/lib/utils";

const EMPTY = { store_id: "", source_id: "", title: "", description: "", valid_from: "", valid_until: "", period_unknown: "false" };
type Values = typeof EMPTY;

/**
 * 행사 등록. 마트·출처·기간은 등록 뒤 바꿀 수 없어(계약 C) 확인 단계에서 다시 보여 준다.
 * '기간 모름'이면 기간 없이 등록하고, 나중에 기간 확정으로 정한다.
 */
export function PromotionCreateForm({ stores, initialStoreId }: { stores: Store[]; initialStoreId?: string }) {
  const formId = useId();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [values, setValues] = useState<Values>({ ...EMPTY, store_id: initialStoreId ?? "" });
  const [sources, setSources] = useState<PriceSource[] | null>(null);
  const [sourcesError, setSourcesError] = useState<string | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [loading, startLoading] = useTransition();
  const [pending, startSubmit] = useTransition();
  const formRef = useRef<HTMLFormElement>(null);

  function loadSources(storeId: string) {
    setSources(null);
    setSourcesError(null);
    if (!storeId) return;
    startLoading(async () => {
      const result = await loadSourcesAction(storeId);
      if (!result.ok) return setSourcesError(result.message);
      setSources(result.value);
    });
  }

  function set(field: keyof Values, value: string) {
    setValues((current) => ({ ...current, [field]: value }));
    setErrors((current) => {
      if (!current[field]) return current;
      const next = { ...current };
      delete next[field];
      return next;
    });
  }

  function fail(fieldErrors: FieldErrors, message: string | null) {
    setErrors(fieldErrors);
    setFormError(message);
    setConfirming(false);
    setTimeout(() => formRef.current?.querySelector<HTMLElement>('[data-form-error], [aria-invalid="true"]')?.focus(), 0);
  }

  function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    const validated = validatePromotionCreate(values);
    if (!validated.ok) {
      const { _form: message, ...rest } = validated.fieldErrors;
      return fail(rest, message ?? null);
    }
    setFormError(null);
    setConfirming(true);
  }

  function save() {
    startSubmit(async () => {
      const result = await createPromotionAction(values);
      if (result.ok) {
        router.push(`/admin/promotions/${result.value.id}?created=1`);
        return;
      }
      fail(result.failure.fieldErrors, result.failure.formError);
    });
  }

  if (!open) {
    return (
      <Button
        type="button"
        className="self-start"
        onClick={() => {
          setOpen(true);
          if (values.store_id && !sources) loadSources(values.store_id);
        }}
      >
        <Plus aria-hidden />
        행사 등록
      </Button>
    );
  }

  const unknown = values.period_unknown === "true";
  const store = stores.find((entry) => entry.id === values.store_id);
  const source = sources?.find((entry) => entry.id === values.source_id);
  const period = unknown
    ? "기간 모름"
    : values.valid_from || values.valid_until
      ? formatPeriod(values.valid_from ? kstStartOf(values.valid_from) : null, values.valid_until ? kstEndAfterLastDay(values.valid_until) : null)
      : "기간 모름";
  const err = (name: string) =>
    errors[name] ? (
      <p id={`${formId}-${name}-error`} className="text-sm font-medium text-red-700">
        {errors[name]}
      </p>
    ) : null;
  const aria = (name: string) => ({
    "aria-invalid": errors[name] ? (true as const) : undefined,
    "aria-describedby": errors[name] ? `${formId}-${name}-error` : undefined,
  });

  return (
    <form ref={formRef} onSubmit={onSubmit} noValidate aria-labelledby={`${formId}-title`} className="flex flex-col gap-4 rounded-xl border bg-surface p-4">
      <h2 id={`${formId}-title`} className="text-lg font-bold">
        행사 등록
      </h2>
      {formError ? (
        <p data-form-error tabIndex={-1} role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm font-medium text-red-800">
          {formError}
        </p>
      ) : null}
      <fieldset disabled={confirming || pending} className="flex flex-col gap-4">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${formId}-store`}>마트</Label>
          <NativeSelect
            id={`${formId}-store`}
            value={values.store_id}
            {...aria("store_id")}
            onChange={(event) => {
              setValues((current) => ({ ...current, store_id: event.target.value, source_id: "" }));
              loadSources(event.target.value);
            }}
          >
            <option value="">마트를 고르세요</option>
            {stores.map((entry) => (
              <option key={entry.id} value={entry.id}>
                {entry.name} ({entry.regionCode})
              </option>
            ))}
          </NativeSelect>
          {err("store_id")}
        </div>
        {loading ? (
          <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
            <LoaderCircle aria-hidden className="size-4 animate-spin" />
            출처를 불러오는 중…
          </p>
        ) : null}
        {sourcesError ? <p role="alert" className="text-sm font-medium text-red-700">{sourcesError}</p> : null}
        {sources && store ? (
          <SourcePicker
            id={`${formId}-source`}
            storeId={store.id}
            storeName={store.name}
            sources={sources}
            value={values.source_id}
            error={errors.source_id}
            disabled={confirming || pending}
            onChange={(id) => set("source_id", id)}
            onCreated={(created) => {
              setSources((current) => [created, ...(current ?? [])]);
              set("source_id", created.id);
            }}
          />
        ) : null}
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${formId}-title-input`}>행사 이름</Label>
          <Input id={`${formId}-title-input`} value={values.title} maxLength={PROMOTION_TITLE_MAX} autoComplete="off" placeholder="예: 연말 감사 세일" {...aria("title")} onChange={(event) => set("title", event.target.value)} />
          {err("title")}
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${formId}-description`}>설명 (선택)</Label>
          <textarea
            id={`${formId}-description`}
            value={values.description}
            maxLength={PROMOTION_DESCRIPTION_MAX}
            rows={2}
            {...aria("description")}
            onChange={(event) => set("description", event.target.value)}
            className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-base outline-none focus-visible:ring-[3px] focus-visible:ring-ring aria-invalid:border-red-700"
          />
          {err("description")}
        </div>
        <fieldset className="flex flex-col gap-2">
          <legend className="text-sm font-medium">기간</legend>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" className="size-4" checked={unknown} onChange={(event) => set("period_unknown", event.target.checked ? "true" : "false")} />
            기간 모름 (나중에 기간 확정)
          </label>
          {!unknown ? (
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="flex min-w-0 flex-col gap-1.5">
                <Label htmlFor={`${formId}-from`}>시작일</Label>
                <Input id={`${formId}-from`} type="date" value={values.valid_from} {...aria("valid_from")} onChange={(event) => set("valid_from", event.target.value)} />
                {err("valid_from")}
              </div>
              <div className="flex min-w-0 flex-col gap-1.5">
                <Label htmlFor={`${formId}-until`}>마지막 날 (그날 포함)</Label>
                <Input id={`${formId}-until`} type="date" value={values.valid_until} {...aria("valid_until")} onChange={(event) => set("valid_until", event.target.value)} />
                {err("valid_until")}
              </div>
            </div>
          ) : null}
          <p className="text-sm" aria-live="polite">
            <span className="text-muted-foreground">기간: </span>
            <span className={cn("font-medium", period === "기간 모름" && "text-amber-800")}>{period}</span>
          </p>
        </fieldset>
      </fieldset>

      {confirming ? (
        <ConfirmBox
          title={`'${values.title.trim()}' 행사를 등록할까요?`}
          description={`${store?.name ?? ""} · ${source ? `${SOURCE_TYPE_LABELS[source.sourceType]} · ${source.label}` : ""} · ${period}`}
          note="마트·출처·기간은 등록 뒤 바꿀 수 없어요. 기간 모름 행사만 나중에 기간을 확정할 수 있어요."
          confirmLabel="등록"
          pendingLabel="등록 중…"
          pending={pending}
          onConfirm={save}
          onCancel={() => setConfirming(false)}
        />
      ) : (
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button type="button" variant="outline" onClick={() => setOpen(false)}>
            닫기
          </Button>
          <Button type="submit">등록 내용 확인</Button>
        </div>
      )}
    </form>
  );
}
