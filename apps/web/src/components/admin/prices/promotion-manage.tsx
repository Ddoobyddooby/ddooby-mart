"use client";

import { useId, useRef, useState, useTransition } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { CalendarCheck, PencilLine } from "lucide-react";

import { confirmPeriodAction, updatePromotionAction } from "@/app/admin/price-actions";
import { ConfirmBox } from "@/components/admin/products/confirm-box";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { FieldErrors } from "@/lib/admin/catalog";
import { formatPeriod, kstEndAfterLastDay, kstStartOf } from "@/lib/admin/kst";
import {
  PROMOTION_DESCRIPTION_MAX,
  PROMOTION_TITLE_MAX,
  newIdempotencyKey,
  validateConfirmPeriod,
  validatePromotionPatch,
  type Promotion,
} from "@/lib/admin/prices";

const textareaClass =
  "w-full rounded-lg border border-border bg-surface px-3 py-2 text-base outline-none focus-visible:ring-[3px] focus-visible:ring-ring aria-invalid:border-red-700";

/** 행사 이름·설명 수정, 비활성화·다시 활성화. 마트·출처·기간은 바꿀 수 없다(계약 C). */
export function PromotionEdit({ promotion }: { promotion: Promotion }) {
  const id = useId();
  const router = useRouter();
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(promotion.title);
  const [description, setDescription] = useState(promotion.description ?? "");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [toggling, setToggling] = useState(false);
  const [pending, startTransition] = useTransition();
  const editButton = useRef<HTMLButtonElement>(null);
  const toggleButton = useRef<HTMLButtonElement>(null);

  function patchFrom(): Record<string, unknown> {
    const patch: Record<string, unknown> = {};
    if (title !== promotion.title) patch.title = title;
    const nextDescription = description.trim() ? description : null;
    if (nextDescription !== promotion.description) patch.description = nextDescription;
    return patch;
  }

  function send(patch: Record<string, unknown>, done: () => void) {
    const validated = validatePromotionPatch(patch);
    if (!validated.ok) {
      const { _form: message, ...rest } = validated.fieldErrors;
      setErrors(rest);
      setFormError(message ?? null);
      return;
    }
    startTransition(async () => {
      const result = await updatePromotionAction(promotion.id, patch);
      if (!result.ok) {
        setErrors(result.failure.fieldErrors);
        setFormError(result.failure.formError);
        return;
      }
      setErrors({});
      setFormError(null);
      done();
      router.refresh();
    });
  }

  return (
    <section aria-label="행사 수정" className="flex flex-col gap-3 rounded-xl border bg-surface p-4">
      {editing ? (
        <form
          noValidate
          className="flex flex-col gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            send(patchFrom(), () => {
              setEditing(false);
              setTimeout(() => editButton.current?.focus(), 0);
            });
          }}
        >
          {formError ? (
            <p role="alert" className="text-sm font-medium text-red-700">
              {formError}
            </p>
          ) : null}
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-title`}>행사 이름</Label>
            <Input
              id={`${id}-title`}
              value={title}
              maxLength={PROMOTION_TITLE_MAX}
              autoFocus
              disabled={pending}
              aria-invalid={errors.title ? true : undefined}
              aria-describedby={errors.title ? `${id}-title-error` : undefined}
              onChange={(event) => setTitle(event.target.value)}
            />
            {errors.title ? (
              <p id={`${id}-title-error`} className="text-sm font-medium text-red-700">
                {errors.title}
              </p>
            ) : null}
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-description`}>설명 (비우면 지워요)</Label>
            <textarea
              id={`${id}-description`}
              value={description}
              maxLength={PROMOTION_DESCRIPTION_MAX}
              rows={2}
              disabled={pending}
              aria-invalid={errors.description ? true : undefined}
              onChange={(event) => setDescription(event.target.value)}
              className={textareaClass}
            />
            {errors.description ? <p className="text-sm font-medium text-red-700">{errors.description}</p> : null}
          </div>
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button
              type="button"
              variant="outline"
              disabled={pending}
              onClick={() => {
                setEditing(false);
                setTitle(promotion.title);
                setDescription(promotion.description ?? "");
                setErrors({});
                setFormError(null);
              }}
            >
              취소
            </Button>
            <Button type="submit" disabled={pending} aria-busy={pending}>
              {pending ? "저장 중…" : "저장"}
            </Button>
          </div>
        </form>
      ) : (
        <div className="flex flex-col gap-2 sm:flex-row">
          <Button ref={editButton} type="button" variant="outline" onClick={() => setEditing(true)}>
            <PencilLine aria-hidden />
            이름·설명 수정
          </Button>
          <Button
            ref={toggleButton}
            type="button"
            variant="outline"
            onClick={() => (promotion.active ? setToggling(true) : send({ active: true }, () => undefined))}
            disabled={pending || toggling}
          >
            {promotion.active ? "비활성화" : "다시 활성화"}
          </Button>
        </div>
      )}
      {!editing && formError ? (
        <p role="alert" className="text-sm font-medium text-red-700">
          {formError}
        </p>
      ) : null}
      {toggling ? (
        <ConfirmBox
          title={`'${promotion.title}' 행사를 비활성화할까요?`}
          description="비활성 행사는 가격 입력에서 고를 수 없어요. 이미 입력된 가격은 그대로예요."
          confirmLabel="비활성화"
          pendingLabel="처리 중…"
          pending={pending}
          onConfirm={() =>
            send({ active: false }, () => {
              setToggling(false);
              setTimeout(() => toggleButton.current?.focus(), 0);
            })
          }
          onCancel={() => {
            setToggling(false);
            setTimeout(() => toggleButton.current?.focus(), 0);
          }}
        />
      ) : null}
    </section>
  );
}

/**
 * 기간 확정(기간 모름 행사만). 새 행사를 만들고, 연결된 현재 가격을 새 기간으로 정정하고, 이 행사는 비활성화(계약 C).
 * 멱등 키는 폼을 열 때 만들고 실패 재전송에는 같은 키, 키 불일치(409) 뒤에는 새 키.
 */
export function ConfirmPeriod({ promotion }: { promotion: Promotion }) {
  const id = useId();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [values, setValues] = useState({ valid_from: "", valid_until: "" });
  const [key, setKey] = useState(() => newIdempotencyKey());
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [newPromotionId, setNewPromotionId] = useState<string | undefined>();
  const [inactivePriceIds, setInactivePriceIds] = useState<string[]>([]);
  const [confirming, setConfirming] = useState(false);
  const [pending, startTransition] = useTransition();

  const preview = formatPeriod(values.valid_from ? kstStartOf(values.valid_from) : null, values.valid_until ? kstEndAfterLastDay(values.valid_until) : null);

  function check(event: React.FormEvent) {
    event.preventDefault();
    const validated = validateConfirmPeriod({ ...values, idempotency_key: key });
    if (!validated.ok) {
      const { _form: message, ...rest } = validated.fieldErrors;
      setErrors(rest);
      setFormError(message ?? null);
      return;
    }
    setErrors({});
    setFormError(null);
    setConfirming(true);
  }

  function save() {
    startTransition(async () => {
      const result = await confirmPeriodAction(promotion.id, { ...values, idempotency_key: key });
      if (result.ok) {
        setKey(newIdempotencyKey());
        router.push(`/admin/promotions/${result.value.promotion.id}?confirmed=${result.value.correctedCount}`);
        return;
      }
      const failure = result.failure;
      if (failure.renewKey) setKey(newIdempotencyKey());
      setErrors(failure.fieldErrors);
      setFormError(failure.formError);
      setNewPromotionId(failure.newPromotionId);
      setInactivePriceIds(failure.inactivePriceIds ?? []);
      setConfirming(false);
    });
  }

  if (!open) {
    return (
      <Button type="button" className="self-start" onClick={() => setOpen(true)}>
        <CalendarCheck aria-hidden />
        기간 확정
      </Button>
    );
  }

  return (
    <form onSubmit={check} noValidate aria-labelledby={`${id}-title`} className="flex flex-col gap-3 rounded-xl border bg-surface p-4">
      <h2 id={`${id}-title`} className="text-lg font-bold">
        기간 확정
      </h2>
      <p className="text-sm text-muted-foreground">
        정한 기간으로 새 행사를 만들고, 이 행사에 연결된 현재 가격을 새 행사·기간으로 정정해요. 이 행사는 비활성으로 남아요.
      </p>
      {formError ? (
        <div role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm font-medium text-red-800">
          <p>{formError}</p>
          {newPromotionId ? (
            <Link href={`/admin/promotions/${newPromotionId}`} className="mt-1 inline-block underline underline-offset-4">
              확정된 새 행사 보기
            </Link>
          ) : null}
          {inactivePriceIds.length ? (
            <ul className="mt-2 list-disc pl-5">
              {inactivePriceIds.map((priceId, index) => (
                <li key={priceId}>
                  <Link href={`/admin/prices/${priceId}`} className="underline underline-offset-4">
                    문제 가격 {index + 1}
                  </Link>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
      <fieldset disabled={confirming || pending} className="grid gap-3 sm:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor={`${id}-from`}>시작일</Label>
          <Input
            id={`${id}-from`}
            type="date"
            value={values.valid_from}
            aria-invalid={errors.valid_from ? true : undefined}
            onChange={(event) => setValues((current) => ({ ...current, valid_from: event.target.value }))}
          />
          {errors.valid_from ? <p className="text-sm font-medium text-red-700">{errors.valid_from}</p> : null}
        </div>
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor={`${id}-until`}>마지막 날 (그날 포함)</Label>
          <Input
            id={`${id}-until`}
            type="date"
            value={values.valid_until}
            aria-invalid={errors.valid_until ? true : undefined}
            onChange={(event) => setValues((current) => ({ ...current, valid_until: event.target.value }))}
          />
          {errors.valid_until ? <p className="text-sm font-medium text-red-700">{errors.valid_until}</p> : null}
        </div>
      </fieldset>
      <p className="text-sm" aria-live="polite">
        <span className="text-muted-foreground">새 기간: </span>
        <span className="font-medium">{values.valid_from && values.valid_until ? preview : "시작일과 마지막 날을 넣어 주세요"}</span>
      </p>
      {confirming ? (
        <ConfirmBox
          title="이 기간으로 확정할까요?"
          description={`${preview}. 확정하면 되돌릴 수 없어요.`}
          note={`연결된 현재 가격 ${promotion.currentPriceCount}개가 새 기간으로 정정돼요.`}
          confirmLabel="기간 확정"
          pendingLabel="확정 중…"
          pending={pending}
          onConfirm={save}
          onCancel={() => setConfirming(false)}
        />
      ) : (
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button type="button" variant="outline" onClick={() => setOpen(false)}>
            닫기
          </Button>
          <Button type="submit">확정 내용 확인</Button>
        </div>
      )}
    </form>
  );
}
