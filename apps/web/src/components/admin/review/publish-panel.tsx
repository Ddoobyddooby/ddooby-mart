"use client";

import { useEffect, useId, useRef, useState } from "react";
import { Globe, LoaderCircle } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { needsPeriod, needsPromotion, publishWarnings, specUnread, specWarning, type FieldMessages, type PublishForm, type ReviewItem } from "@/lib/admin/review";

type FormField = keyof PublishForm;

/** 공개 확인: 품목 값은 승인한 그대로이고, 문서에서 온 관측 일시·행사 기간만 관리자가 확인한다(contract 5.13.2). */
export function PublishPanel({
  originalDate,
  items,
  form,
  fieldErrors,
  busy,
  onForm,
  onPublish,
  onCancel,
}: {
  originalDate: string | null | undefined;
  items: ReviewItem[];
  form: PublishForm;
  fieldErrors: FieldMessages;
  busy: boolean;
  onForm: (form: PublishForm) => void;
  onPublish: () => void;
  onCancel: () => void;
}) {
  const id = useId();
  const ref = useRef<HTMLFormElement>(null);
  useEffect(() => {
    ref.current?.focus();
  }, []);

  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 30000);
    return () => window.clearInterval(timer);
  }, []);
  const warnings = publishWarnings(items, form, now);
  const promotion = needsPromotion(items);
  const unread = items.filter(specUnread);
  const field = (name: FormField, label: string, type: string, help?: string) => {
    const problem = fieldErrors[name];
    return (
      <div className="flex min-w-0 flex-col gap-1">
        <label htmlFor={`${id}-${name}`} className="text-sm font-medium">
          {label}
        </label>
        <Input
          id={`${id}-${name}`}
          type={type}
          autoComplete="off"
          value={form[name]}
          disabled={busy}
          aria-invalid={problem ? true : undefined}
          aria-describedby={[help ? `${id}-${name}-help` : "", problem ? `${id}-${name}-error` : ""].filter(Boolean).join(" ") || undefined}
          onChange={(event) => onForm({ ...form, [name]: event.target.value })}
        />
        {help ? (
          <span id={`${id}-${name}-help`} className="text-xs text-muted-foreground">
            {help}
          </span>
        ) : null}
        {problem ? (
          <span id={`${id}-${name}-error`} className="text-xs font-medium text-red-700">
            {problem}
          </span>
        ) : null}
      </div>
    );
  };

  return (
    <form
      ref={ref}
      tabIndex={-1}
      noValidate
      aria-labelledby={`${id}-title`}
      aria-describedby={`${id}-desc`}
      className="flex flex-col gap-3 rounded-lg border border-primary/30 bg-surface p-4"
      onKeyDown={(event) => {
        if (event.key === "Escape" && !busy) onCancel();
      }}
      onSubmit={(event) => {
        event.preventDefault();
        if (!busy) onPublish();
      }}
    >
      <div>
        <h2 id={`${id}-title`} className="font-bold">
          {items.length === 1 ? `${items[0]!.item_no}번 품목을 공개할까요?` : `승인한 품목 ${items.length}개를 공개할까요?`}
        </h2>
        <p id={`${id}-desc`} className="mt-1 text-sm text-muted-foreground">
          공개하면 검수 대기로 되돌릴 수 없고, 고치려면 가격 기록에서 정정하거나 철회해야 해요.
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {field("observed_at", "관측 일시(한국 시각)", "datetime-local", "AI가 읽은 날짜를 근거 이미지와 비교해 주세요. 관측 일시는 선택한 모든 품목에 적용돼요.")}
        {needsPeriod(items) ? (
          <>
            {field("starts_on", promotion ? "행사 첫날" : "기간 첫날(선택)", "date")}
            {field("ends_on", promotion ? "행사 마지막 날" : "기간 마지막 날(선택)", "date", "이날까지 유효해요")}
          </>
        ) : null}
        {promotion ? field("promotion_title", "행사 이름", "text") : null}
      </div>
      <div role="status" className="space-y-1 text-sm text-amber-900">
        {originalDate?.length === 10 && form.observed_at === `${originalDate}T00:00` && (
          <p>날짜만 읽혀 시각을 00:00으로 채웠어요. 실제 관측 시각을 확인해 주세요.</p>
        )}
        {warnings.map((message) => <p key={message}>{message}</p>)}
        {unread.length > 0 && (
          <>
            <p>규격을 비교하지 못했어요. 아래 품목은 확정한 상품의 규격으로 공개돼요.</p>
            <ul className="max-h-40 overflow-auto">{unread.map((item) => <li key={item.id}>{specWarning(item)}</li>)}</ul>
          </>
        )}
      </div>
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button type="button" variant="outline" disabled={busy} onClick={onCancel}>
          취소
        </Button>
        <Button type="submit" disabled={busy} aria-busy={busy}>
          {busy ? <LoaderCircle aria-hidden className="animate-spin" /> : <Globe aria-hidden />}
          {items.length}개 공개
        </Button>
      </div>
    </form>
  );
}
