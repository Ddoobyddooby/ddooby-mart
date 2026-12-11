"use client";

import { useEffect, useId, useRef, useState, useTransition } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { CircleAlert, LoaderCircle, TriangleAlert } from "lucide-react";

import { createProductAction } from "@/app/admin/product-actions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { BASE_UNITS, UNIT_LABELS, formatBaseQuantity, type BaseUnit, type Category, type FieldErrors, type ProductGroup } from "@/lib/admin/catalog";
import {
  ATTRIBUTE_MAX,
  PACK_COUNT_MAX,
  PRODUCT_NAME_MAX,
  PRODUCT_TYPES,
  PRODUCT_TYPE_HINTS,
  PRODUCT_TYPE_LABELS,
  QUANTITY_UNIT_LABELS,
  STORAGE_LABELS,
  STORAGE_TYPES,
  TEXT_MAX,
  formatAttributes,
  formatSpec,
  groupOptionLabel,
  unitCompatible,
  unitsFor,
  validateProductCreate,
  type ProductCreateBody,
  type ProductType,
  type QuantityUnit,
} from "@/lib/admin/products";
import { cn } from "@/lib/utils";

const EMPTY = {
  group_id: "",
  product_type: "",
  name: "",
  brand: "",
  manufacturer: "",
  origin: "",
  quantity: "",
  quantity_unit: "",
  pack_count: "1",
  base_quantity: "",
  base_unit: "",
  grade: "",
  variety: "",
  storage: "",
};
type Values = typeof EMPTY;
type Field = keyof Values;

/**
 * 상품 등록: 입력 → 요약 확인(화면 안, confirm() 없음) → 등록 → 상세로 이동.
 * 유형·규격·원산지·속성은 등록 후 바꿀 수 없어(사용자 결정 2026-12-12) 확인 단계에서 한 번 더 보여 준다.
 * 화면에서 미리 막는 것: 개 단위면 입수 1 고정, 규격 상품이면 단·망·팩 숨김, 기준 단위와 안 맞는 단위 경고(최종 판정은 API 422).
 * 입력값은 상태로 들고 있어(FormData를 쓰지 않음) 짝 없는 서로게이트도 그대로 검사된다(T06 교훈).
 */
export function ProductCreateForm({ groups, categories, groupsTruncated }: { groups: ProductGroup[]; categories: Category[]; groupsTruncated: boolean }) {
  const formId = useId();
  const router = useRouter();
  const [values, setValues] = useState<Values>(EMPTY);
  const [step, setStep] = useState<"edit" | "confirm">("edit");
  const [checked, setChecked] = useState<ProductCreateBody | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [baseOpen, setBaseOpen] = useState(false);
  const [pending, startTransition] = useTransition();
  const formRef = useRef<HTMLFormElement>(null);
  const confirmRef = useRef<HTMLHeadingElement>(null);
  const focusAfter = useRef<"invalid" | "confirm" | "first" | null>("first");
  const [focusTick, setFocusTick] = useState(0);

  useEffect(() => {
    const want = focusAfter.current;
    if (!want || pending) return;
    focusAfter.current = null;
    if (want === "confirm") return confirmRef.current?.focus();
    if (want === "first") return formRef.current?.querySelector<HTMLElement>("select, input")?.focus();
    const target =
      formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"], [data-invalid="true"]') ??
      formRef.current?.querySelector<HTMLElement>("[data-form-error]");
    target?.focus();
  }, [focusTick, step, pending]);

  const group = groups.find((entry) => entry.id === values.group_id);
  const category = group ? categories.find((entry) => entry.id === group.categoryId) : undefined;
  const type = values.product_type as ProductType | "";
  const units = unitsFor(type);
  const unit = (values.quantity_unit || null) as QuantityUnit | null;
  const effectiveBase = (values.base_unit || category?.baseUnit || null) as BaseUnit | null;
  const unitWarning = unit && effectiveBase && !unitCompatible(unit, effectiveBase);

  function set(field: Field, value: string) {
    setValues((current) => {
      const next = { ...current, [field]: value };
      // 개(ea)는 입수 1로만(계약 C). 규격 상품으로 바꾸면 단·망·팩 단위는 비운다.
      if (field === "quantity_unit" && value === "ea") next.pack_count = "1";
      if (field === "product_type" && value === "STANDARD" && current.quantity_unit && !unitsFor("STANDARD").includes(current.quantity_unit as QuantityUnit)) {
        next.quantity_unit = "";
      }
      return next;
    });
    if (fieldErrors[field]) {
      setFieldErrors((current) => {
        const next = { ...current };
        delete next[field];
        return next;
      });
    }
  }

  function fail(errors: FieldErrors, message: string | null) {
    setFieldErrors(errors);
    setFormError(message);
    setStep("edit");
    // 기준 재정의 오류는 접힌 영역을 펼쳐서 보여 준다
    if (errors.base_quantity || errors.base_unit) setBaseOpen(true);
    focusAfter.current = "invalid";
    setFocusTick((n) => n + 1);
  }

  function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const validated = validateProductCreate(values);
    if (!validated.ok) return fail(validated.fieldErrors, null);
    setFormError(null);
    setChecked(validated.value);
    setStep("confirm");
    focusAfter.current = "confirm";
    setFocusTick((n) => n + 1);
  }

  function backToEdit() {
    setStep("edit");
    focusAfter.current = "first";
    setFocusTick((n) => n + 1);
  }

  function register() {
    if (pending) return;
    startTransition(async () => {
      const result = await createProductAction(values);
      if (result.ok) {
        router.push(`/admin/products/${result.value.id}?created=1`);
        return;
      }
      fail(result.failure.fieldErrors, result.failure.formError);
    });
  }

  const field = (name: Field, hint = false) => {
    const id = `${formId}-${name}`;
    const error = fieldErrors[name];
    return {
      id,
      name,
      value: values[name],
      onChange: (event: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => set(name, event.target.value),
      "aria-invalid": error ? (true as const) : undefined,
      "aria-describedby": cn(hint && `${id}-hint`, error && `${id}-error`) || undefined,
      disabled: pending,
    };
  };
  const errorText = (name: Field) =>
    fieldErrors[name] ? (
      <p id={`${formId}-${name}-error`} className="text-sm font-medium text-red-700">
        {fieldErrors[name]}
      </p>
    ) : null;

  // 카테고리 id로 묶는다(이름이 같은 카테고리가 있어도 섞이지 않게, codex S2-1). 표시명은 페이지에서 "이름 (code)"로 구분됨
  const byCategory = new Map<string, ProductGroup[]>();
  for (const entry of groups) byCategory.set(entry.categoryId, [...(byCategory.get(entry.categoryId) ?? []), entry]);

  if (step === "confirm" && checked) {
    return (
      <section aria-labelledby={`${formId}-confirm`} className="flex flex-col gap-4 rounded-xl border bg-surface p-4 sm:p-6">
        <h2 id={`${formId}-confirm`} ref={confirmRef} tabIndex={-1} className="text-lg font-bold">
          이대로 등록할까요?
        </h2>
        <p className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm">
          <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
          <span>
            <strong>유형·규격·원산지·속성은 등록 후 바꿀 수 없어요.</strong> 잘못 넣었다면 새 상품을 등록하고 기존 상품을 비활성화해야 해요.
          </span>
        </p>
        <ConfirmList body={checked} group={group} category={category} />
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button type="button" variant="outline" onClick={backToEdit} disabled={pending}>
            다시 고치기
          </Button>
          <Button type="button" onClick={register} disabled={pending} aria-busy={pending}>
            {pending ? (
              <>
                <LoaderCircle aria-hidden className="animate-spin" />
                등록 중…
              </>
            ) : (
              "등록"
            )}
          </Button>
        </div>
      </section>
    );
  }

  return (
    <form ref={formRef} onSubmit={onSubmit} noValidate aria-busy={pending} className="flex flex-col gap-6 rounded-xl border bg-surface p-4 sm:p-6">
      <p id={`${formId}-immutable`} className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm">
        <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
        <span>유형·규격·원산지·속성은 등록 후 바꿀 수 없어요. 등록 전에 한 번 더 보여 드려요.</span>
      </p>

      {formError ? (
        <p data-form-error tabIndex={-1} role="alert" className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm font-medium text-red-800">
          <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
          {formError}
        </p>
      ) : null}

      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${formId}-group_id`}>상품군</Label>
        <NativeSelect {...field("group_id", true)}>
          <option value="" disabled>
            상품군을 고르세요
          </option>
          {[...byCategory.entries()].map(([categoryId, entries]) => (
            <optgroup key={categoryId} label={entries[0]?.categoryName}>
              {entries.map((entry) => (
                <option key={entry.id} value={entry.id}>
                  {groupOptionLabel(entry, groups)}
                </option>
              ))}
            </optgroup>
          ))}
        </NativeSelect>
        <p id={`${formId}-group_id-hint`} className="text-xs text-muted-foreground">
          {category
            ? `카테고리: ${category.name} · 기본 단위가격 기준 ${formatBaseQuantity(category.baseQuantity, category.baseUnit) ?? "확인 불가"}당`
            : "활성 상품군만 보여요."}
        </p>
        {groups.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            활성 상품군이 없어요. <Link href="/admin/product-groups" className="underline underline-offset-4">상품군 관리</Link>에서 먼저 등록해 주세요.
          </p>
        ) : null}
        {groupsTruncated ? <p className="text-sm text-muted-foreground">상품군이 많아 처음 1,000개만 보여요.</p> : null}
        {errorText("group_id")}
      </div>

      <fieldset className="flex flex-col gap-2" aria-describedby={fieldErrors.product_type ? `${formId}-product_type-error` : undefined}>
        <legend className="mb-1.5 text-sm font-semibold">상품 유형</legend>
        <div className="grid gap-2 sm:grid-cols-2">
          {PRODUCT_TYPES.map((option) => (
            <label
              key={option}
              className={cn(
                "flex cursor-pointer items-start gap-3 rounded-lg border p-3 has-[:checked]:border-primary has-[:checked]:bg-accent has-[:focus-visible]:ring-[3px] has-[:focus-visible]:ring-ring",
                fieldErrors.product_type && "border-red-700",
              )}
            >
              <input
                type="radio"
                name="product_type"
                value={option}
                checked={values.product_type === option}
                onChange={() => set("product_type", option)}
                disabled={pending}
                data-invalid={fieldErrors.product_type ? "true" : undefined}
                className="mt-1 size-4 accent-[var(--color-primary)]"
              />
              <span>
                <span className="block font-semibold">{PRODUCT_TYPE_LABELS[option]}</span>
                <span className="block text-xs text-muted-foreground">{PRODUCT_TYPE_HINTS[option]}</span>
              </span>
            </label>
          ))}
        </div>
        {errorText("product_type")}
      </fieldset>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5 sm:col-span-2">
          <Label htmlFor={`${formId}-name`}>이름</Label>
          <Input {...field("name", true)} autoComplete="off" maxLength={PRODUCT_NAME_MAX + 50} />
          <p id={`${formId}-name-hint`} className="text-xs text-muted-foreground">
            예: 신라면, 서울우유 1급A. 오타는 등록 후에도 고칠 수 있어요.
          </p>
          {errorText("name")}
        </div>
        <OptionalText formId={formId} label="브랜드" props={field("brand")} error={errorText("brand")} />
        <OptionalText formId={formId} label="제조사" props={field("manufacturer")} error={errorText("manufacturer")} />
        <OptionalText formId={formId} label="원산지" props={field("origin")} error={errorText("origin")} note="등록 후 바꿀 수 없어요" />
      </div>

      <fieldset className="flex flex-col gap-3">
        <legend className="mb-1.5 text-sm font-semibold">규격</legend>
        <div className="grid gap-4 sm:grid-cols-3">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${formId}-quantity`}>
              용량{type === "FRESH" ? <span className="font-normal text-muted-foreground"> (선택)</span> : null}
            </Label>
            <Input {...field("quantity", true)} inputMode="decimal" autoComplete="off" />
            <p id={`${formId}-quantity-hint`} className="text-xs text-muted-foreground">
              낱개 하나의 용량. 라면 120g×5 → 120
            </p>
            {errorText("quantity")}
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${formId}-quantity_unit`}>단위</Label>
            <NativeSelect {...field("quantity_unit", true)}>
              <option value="">단위 없음</option>
              {units.map((option) => (
                <option key={option} value={option}>
                  {QUANTITY_UNIT_LABELS[option]}
                  {QUANTITY_UNIT_LABELS[option] === option ? "" : ` (${option})`}
                </option>
              ))}
            </NativeSelect>
            <p id={`${formId}-quantity_unit-hint`} className="text-xs text-muted-foreground">
              {type === "FRESH" ? "단·망·팩은 단위가격을 계산하지 않아요." : "단·망·팩은 신선 상품에서 골라요."}
            </p>
            {errorText("quantity_unit")}
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${formId}-pack_count`}>입수</Label>
            <Input {...field("pack_count", true)} inputMode="numeric" autoComplete="off" readOnly={values.quantity_unit === "ea"} aria-readonly={values.quantity_unit === "ea" || undefined} />
            <p id={`${formId}-pack_count-hint`} className="text-xs text-muted-foreground">
              {values.quantity_unit === "ea" ? "개 단위는 입수 1로 고정돼요. 계란 30구 → 용량 30, 단위 개" : `묶음 개수 1~${PACK_COUNT_MAX}. 라면 5개입 → 5`}
            </p>
            {errorText("pack_count")}
          </div>
        </div>
        {unitWarning ? (
          <p role="status" className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm">
            <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
            <span>
              {QUANTITY_UNIT_LABELS[unit]} 단위는 기준 단위({UNIT_LABELS[effectiveBase]})와 맞지 않아 등록되지 않아요. g·kg은 g, mL·L은 mL, 개는 개 기준과 맞아요.
            </span>
          </p>
        ) : null}
        <p className="text-sm">
          <span className="text-muted-foreground">미리 보기: </span>
          <strong>{previewSpec(values) ?? "—"}</strong>
        </p>
      </fieldset>

      <details open={baseOpen} onToggle={(event) => setBaseOpen(event.currentTarget.open)} className="rounded-lg border p-3">
        <summary className="cursor-pointer text-sm font-semibold">단위가격 기준 바꾸기 (선택)</summary>
        <p className="mt-2 text-xs text-muted-foreground">
          비워 두면 카테고리 기준({category ? (formatBaseQuantity(category.baseQuantity, category.baseUnit) ?? "확인 불가") : "상품군을 고르면 보여요"})을 따라요. 등록 후 바꿀 수 없어요.
        </p>
        <div className="mt-3 grid gap-4 sm:grid-cols-2">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${formId}-base_quantity`}>기준량</Label>
            <Input {...field("base_quantity")} inputMode="decimal" autoComplete="off" />
            {errorText("base_quantity")}
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${formId}-base_unit`}>기준 단위</Label>
            <NativeSelect {...field("base_unit")}>
              <option value="">카테고리 기준</option>
              {BASE_UNITS.map((option) => (
                <option key={option} value={option}>
                  {UNIT_LABELS[option]}
                  {option === "ea" ? " (ea)" : ""}
                </option>
              ))}
            </NativeSelect>
            {errorText("base_unit")}
          </div>
        </div>
      </details>

      <fieldset className="flex flex-col gap-3">
        <legend className="mb-1.5 text-sm font-semibold">
          속성 <span className="font-normal text-muted-foreground">(선택, 등록 후 바꿀 수 없어요)</span>
        </legend>
        <div className="grid gap-4 sm:grid-cols-3">
          <OptionalText formId={formId} label="등급" props={field("grade")} error={errorText("grade")} max={ATTRIBUTE_MAX} placeholder="예: 1+" />
          <OptionalText formId={formId} label="품종" props={field("variety")} error={errorText("variety")} max={ATTRIBUTE_MAX} placeholder="예: 신동진" />
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${formId}-storage`}>보관 방식</Label>
            <NativeSelect {...field("storage")}>
              <option value="">선택 안 함</option>
              {STORAGE_TYPES.map((option) => (
                <option key={option} value={option}>
                  {STORAGE_LABELS[option]}
                </option>
              ))}
            </NativeSelect>
            {errorText("storage")}
          </div>
        </div>
        <p className="text-xs text-muted-foreground">원산지·등급·품종·보관 방식이 다르면 다른 상품으로 등록해요.</p>
      </fieldset>

      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button asChild variant="outline">
          <Link href="/admin/products">취소</Link>
        </Button>
        <Button type="submit" disabled={pending} aria-describedby={`${formId}-immutable`}>
          확인하기
        </Button>
      </div>
    </form>
  );
}

function previewSpec(values: Values): string | null {
  const pack = /^[0-9]{1,3}$/.test(values.pack_count.trim()) ? Number(values.pack_count.trim()) : 1;
  return formatSpec({
    quantity: values.quantity.trim() || null,
    quantityUnit: (values.quantity_unit || null) as QuantityUnit | null,
    packCount: pack,
  });
}

function OptionalText({
  formId,
  label,
  props,
  error,
  note,
  max = TEXT_MAX,
  placeholder,
}: {
  formId: string;
  label: string;
  props: React.ComponentProps<"input">;
  error: React.ReactNode;
  note?: string;
  max?: number;
  placeholder?: string;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={props.id}>
        {label} <span className="font-normal text-muted-foreground">(선택)</span>
      </Label>
      <Input
        {...props}
        autoComplete="off"
        maxLength={max + 50}
        placeholder={placeholder}
        aria-describedby={cn(note && `${formId}-${props.name}-note`, props["aria-describedby"]) || undefined}
      />
      {note ? (
        <p id={`${formId}-${props.name}-note`} className="text-xs text-muted-foreground">
          {note}
        </p>
      ) : null}
      {error}
    </div>
  );
}

function ConfirmList({ body, group, category }: { body: ProductCreateBody; group?: ProductGroup; category?: Category }) {
  const base: string =
    body.base_quantity && body.base_unit
      ? `${formatBaseQuantity(body.base_quantity, body.base_unit) ?? "확인 불가"}당 (상품 기준)`
      : category
        ? `${formatBaseQuantity(category.baseQuantity, category.baseUnit) ?? "확인 불가"}당 (카테고리 기준)`
        : "카테고리 기준";
  const rows: [string, string, boolean][] = [
    ["상품군", group ? `${group.categoryName} · ${group.name}` : "확인 불가", false],
    ["이름", body.name, false],
    ["브랜드", body.brand ?? "없음", false],
    ["제조사", body.manufacturer ?? "없음", false],
    ["유형", PRODUCT_TYPE_LABELS[body.product_type], true],
    ["규격", formatSpec({ quantity: body.quantity, quantityUnit: body.quantity_unit, packCount: body.pack_count }) ?? "확인 불가", true],
    ["단위가격 기준", base, true],
    ["원산지", body.origin ?? "없음", true],
    ["속성", formatAttributes(body.attributes).join(", ") || "없음", true],
  ];
  return (
    <dl className="grid gap-x-4 gap-y-2 text-sm sm:grid-cols-[auto_1fr]">
      {rows.map(([label, value, locked]) => (
        <div key={label} className="contents">
          <dt className="font-semibold">
            {label}
            {locked ? <span className="ml-1 text-xs font-normal text-muted-foreground">(변경 불가)</span> : null}
          </dt>
          <dd className={cn("min-w-0 [overflow-wrap:anywhere]", locked && "font-bold")}>{value}</dd>
        </div>
      ))}
    </dl>
  );
}
