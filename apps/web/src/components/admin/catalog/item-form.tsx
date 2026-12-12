"use client";

import { useEffect, useId, useRef, useState, useTransition } from "react";
import { LoaderCircle } from "lucide-react";

import { createItemAction, updateItemAction } from "@/app/admin/catalog-actions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import {
  BASE_UNITS,
  MESSAGES,
  UNIT_LABELS,
  validateCategoryCreate,
  validateProductGroupCreate,
  validateRegionCreate,
  validateStoreCreate,
  validateUpdate,
  type Category,
  type FieldErrors,
  type ItemOf,
  type ProductGroup,
  type Region,
  type Resource,
  type Store,
  categoryLabel,
} from "@/lib/admin/catalog";
import { cn } from "@/lib/utils";

type Props<R extends Resource> = {
  resource: R;
  /** 없으면 등록, 있으면 수정 */
  item?: ItemOf<R>;
  /** 마트: 지역 선택(활성만)과 읽기 전용 지역 이름 표시용 */
  regions?: Region[];
  /** 상품군: 카테고리 선택(활성만)과 읽기 전용 카테고리 이름 표시용 */
  categories?: Category[];
  onSaved: (item: ItemOf<R>) => void;
  onCancel: () => void;
};

/**
 * 등록·수정 폼. 브라우저에서 먼저 검증하고(서버 액션이 다시 검증), 409·422·404는 필드 옆·폼 위에 표시한다.
 * 생성 후 바꿀 수 없는 값(코드·지역·기준 단위)은 수정 폼에서 읽기 전용으로만 보여 준다.
 */
export function ItemForm<R extends Resource>({ resource, item, regions = [], categories = [], onSaved, onCancel }: Props<R>) {
  const formId = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [focusInvalid, setFocusInvalid] = useState(0);
  const needFocus = useRef(false);
  const [pending, startTransition] = useTransition();
  const editing = item !== undefined;

  // 처음 열 때 첫 입력칸으로 포커스
  useEffect(() => {
    formRef.current?.querySelector<HTMLElement>("input:not([type=hidden]), select")?.focus();
  }, []);

  // 오류가 생기면 첫 오류 필드(없으면 폼 오류)로 포커스. 저장 중에는 입력칸이 disabled라 끝난 뒤에 옮긴다.
  useEffect(() => {
    if (!needFocus.current || pending) return;
    needFocus.current = false;
    const target =
      formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]') ??
      formRef.current?.querySelector<HTMLElement>("[data-form-error]");
    target?.focus();
  }, [focusInvalid, pending]);

  function fail(errors: FieldErrors, message: string | null) {
    setFieldErrors(errors);
    setFormError(message);
    needFocus.current = true;
    setFocusInvalid((n) => n + 1);
  }

  function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const input = readFormValues(event.currentTarget);

    if (editing) {
      const validated = validateUpdate(resource, item, input);
      if (!validated.ok) return fail(validated.fieldErrors, null);
      if (Object.keys(validated.value).length === 0) return fail({}, MESSAGES.noChanges);
      startTransition(async () => {
        const result = await updateItemAction(resource, item.id, validated.value);
        if (result.ok) onSaved(result.item);
        else fail(result.failure.fieldErrors, result.failure.formError);
      });
      return;
    }

    const validated =
      resource === "regions"
        ? validateRegionCreate(input)
        : resource === "stores"
          ? validateStoreCreate(input)
          : resource === "product-groups"
            ? validateProductGroupCreate(input)
            : validateCategoryCreate(input);
    if (!validated.ok) return fail(validated.fieldErrors, null);
    startTransition(async () => {
      const result = await createItemAction(resource, input);
      if (result.ok) onSaved(result.item);
      else fail(result.failure.fieldErrors, result.failure.formError);
    });
  }

  const field = (name: string) => {
    const id = `${formId}-${name}`;
    const error = fieldErrors[name];
    return {
      id,
      name,
      "aria-invalid": error ? (true as const) : undefined,
      "aria-describedby": error ? `${id}-error` : undefined,
      disabled: pending,
    };
  };
  const errorText = (name: string) =>
    fieldErrors[name] ? (
      <p id={`${formId}-${name}-error`} className="text-sm font-medium text-red-700">
        {fieldErrors[name]}
      </p>
    ) : null;

  const activeRegions = regions.filter((region) => region.active);
  const activeCategories = categories.filter((category) => category.active);

  return (
    <form
      ref={formRef}
      onSubmit={onSubmit}
      onChange={(event) => {
        // 고친 필드의 오류는 바로 지운다(다시 제출하면 다시 검사)
        const target = event.target;
        const name = target instanceof HTMLInputElement || target instanceof HTMLSelectElement ? target.name : "";
        if (name && fieldErrors[name]) {
          setFieldErrors((current) => {
            const next = { ...current };
            delete next[name];
            return next;
          });
        }
      }}
      noValidate
      aria-busy={pending}
      className="flex flex-col gap-4"
    >
      {formError ? (
        <p data-form-error tabIndex={-1} role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm font-medium text-red-800">
          {formError}
        </p>
      ) : null}

      {/* 코드: 등록 때만 입력, 수정 땐 읽기 전용 */}
      {resource === "regions" || resource === "categories" ? (
        editing ? (
          <ReadOnly label="코드" value={(item as Region | Category).code} note="등록 후 바꿀 수 없어요" />
        ) : (
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${formId}-code`}>코드</Label>
            <Input
              {...field("code")}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              maxLength={64}
              aria-describedby={cn(`${formId}-code-hint`, fieldErrors.code && `${formId}-code-error`)}
            />
            <p id={`${formId}-code-hint`} className="text-xs text-muted-foreground">
              영문 소문자·숫자·하이픈(-). 주소와 필터에 쓰여 등록 후 바꿀 수 없어요. 예: {resource === "regions" ? "seoul-mapo" : "rice"}
            </p>
            {errorText("code")}
          </div>
        )
      ) : null}

      {/* 마트 지역: 등록 때만 선택(활성 지역만), 수정 땐 읽기 전용 */}
      {resource === "stores" ? (
        editing ? (
          <ReadOnly
            label="지역"
            value={regions.find((region) => region.id === (item as Store).regionId)?.name ?? (item as Store).regionCode}
            note="등록 후 바꿀 수 없어요"
          />
        ) : (
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${formId}-region_id`}>지역</Label>
            <NativeSelect {...field("region_id")} defaultValue="">
              <option value="" disabled>
                지역을 고르세요
              </option>
              {activeRegions.map((region) => (
                <option key={region.id} value={region.id}>
                  {region.name} ({region.code})
                </option>
              ))}
            </NativeSelect>
            {activeRegions.length === 0 ? (
              <p className="text-sm text-muted-foreground">활성 지역이 없어요. 지역을 먼저 등록하거나 다시 활성화해 주세요.</p>
            ) : null}
            {errorText("region_id")}
          </div>
        )
      ) : null}

      {/* 상품군 카테고리: 등록 때만 선택(활성 카테고리만), 수정 땐 읽기 전용 */}
      {resource === "product-groups" ? (
        editing ? (
          <ReadOnly
            label="카테고리"
            value={categories.find((category) => category.id === (item as ProductGroup).categoryId)?.name ?? categoryLabel({ code: (item as ProductGroup).categoryCode, name: (item as ProductGroup).categoryName })}
            note="등록 후 바꿀 수 없어요"
          />
        ) : (
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${formId}-category_id`}>카테고리</Label>
            <NativeSelect {...field("category_id")} defaultValue="">
              <option value="" disabled>
                카테고리를 고르세요
              </option>
              {activeCategories.map((category) => (
                <option key={category.id} value={category.id}>
                  {category.name}
                </option>
              ))}
            </NativeSelect>
            <p className="text-xs text-muted-foreground">등록 후 바꿀 수 없어요. 상품의 기본 단위가격 기준이 카테고리를 따라요.</p>
            {activeCategories.length === 0 ? (
              <p className="text-sm text-muted-foreground">활성 카테고리가 없어요. 카테고리를 먼저 등록하거나 다시 활성화해 주세요.</p>
            ) : null}
            {errorText("category_id")}
          </div>
        )
      ) : null}

      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${formId}-name`}>이름</Label>
        <Input {...field("name")} defaultValue={item?.name ?? ""} autoComplete="off" maxLength={200} />
        {resource === "stores" ? (
          <p className="text-xs text-muted-foreground">같은 지역 안에서 이름이 겹치면 안 돼요. 체인점은 지점명까지 적어 주세요.</p>
        ) : resource === "product-groups" ? (
          <p className="text-xs text-muted-foreground">같은 카테고리 안에서 이름이 겹치면 안 돼요. 예: 라면, 계란, 국산 돼지고기</p>
        ) : null}
        {errorText("name")}
      </div>

      {resource === "stores" ? (
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${formId}-address`}>
            주소 <span className="font-normal text-muted-foreground">(선택)</span>
          </Label>
          <Input {...field("address")} defaultValue={(item as Store | undefined)?.address ?? ""} autoComplete="off" maxLength={400} />
          {editing ? <p className="text-xs text-muted-foreground">비워 두고 저장하면 주소를 지워요.</p> : null}
          {errorText("address")}
        </div>
      ) : null}

      {resource === "categories" ? (
        <>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={`${formId}-base_quantity`}>기준량</Label>
              <Input
                {...field("base_quantity")}
                inputMode="decimal"
                autoComplete="off"
                defaultValue={(item as Category | undefined)?.baseQuantity ?? ""}
                aria-describedby={cn(`${formId}-base_quantity-hint`, fieldErrors.base_quantity && `${formId}-base_quantity-error`)}
              />
              <p id={`${formId}-base_quantity-hint`} className="text-xs text-muted-foreground">
                단위가격 비교 기준. 예: 정육 100, 쌀 1000, 계란 1
              </p>
              {errorText("base_quantity")}
            </div>
            {editing ? (
              <ReadOnly label="기준 단위" value={UNIT_LABELS[(item as Category).baseUnit]} note="등록 후 바꿀 수 없어요" />
            ) : (
              <div className="flex flex-col gap-1.5">
                <Label htmlFor={`${formId}-base_unit`}>기준 단위</Label>
                <NativeSelect {...field("base_unit")} defaultValue="">
                  <option value="" disabled>
                    단위를 고르세요
                  </option>
                  {BASE_UNITS.map((unit) => (
                    <option key={unit} value={unit}>
                      {UNIT_LABELS[unit]}
                      {unit === "ea" ? " (ea)" : ""}
                    </option>
                  ))}
                </NativeSelect>
                <p className="text-xs text-muted-foreground">등록 후 바꿀 수 없어요.</p>
                {errorText("base_unit")}
              </div>
            )}
          </div>
          <div className="flex flex-col gap-1.5 sm:max-w-[50%]">
            <Label htmlFor={`${formId}-sort_order`}>정렬 순서</Label>
            <Input
              {...field("sort_order")}
              inputMode="numeric"
              autoComplete="off"
              defaultValue={String((item as Category | undefined)?.sortOrder ?? 0)}
              aria-describedby={cn(`${formId}-sort_order-hint`, fieldErrors.sort_order && `${formId}-sort_order-error`)}
            />
            <p id={`${formId}-sort_order-hint`} className="text-xs text-muted-foreground">
              0~9999. 작은 수가 먼저 나와요.
            </p>
            {errorText("sort_order")}
          </div>
        </>
      ) : null}

      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button type="button" variant="outline" onClick={onCancel} disabled={pending}>
          취소
        </Button>
        <Button type="submit" disabled={pending}>
          {pending ? (
            <>
              <LoaderCircle aria-hidden className="animate-spin" />
              저장 중…
            </>
          ) : editing ? (
            "저장"
          ) : (
            "등록"
          )}
        </Button>
      </div>
    </form>
  );
}

/**
 * 폼 값 읽기. FormData는 짝 없는 서로게이트를 U+FFFD로 바꿔 버려 검증을 피해 저장되므로(T06 재통합에서 확인),
 * 입력 요소의 value를 그대로 읽어 "보이지 않는 문자" 검사가 원래 값을 보게 한다.
 */
function readFormValues(form: HTMLFormElement): Record<string, string> {
  const values: Record<string, string> = {};
  for (const element of Array.from(form.elements)) {
    if ((element instanceof HTMLInputElement || element instanceof HTMLSelectElement) && element.name && !element.disabled) {
      values[element.name] = element.value;
    }
  }
  return values;
}

function ReadOnly({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-sm font-semibold text-foreground">{label}</span>
      <p className="flex h-11 items-center rounded-lg border border-dashed bg-muted px-3 text-base">{value}</p>
      <p className="text-xs text-muted-foreground">{note}</p>
    </div>
  );
}
