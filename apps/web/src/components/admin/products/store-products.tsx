"use client";

import { useEffect, useId, useRef, useState, useTransition } from "react";
import Link from "next/link";
import { LoaderCircle, Plus, Store as StoreIcon } from "lucide-react";

import { createStoreProductAction, loadMoreStoreProductsAction, updateStoreProductAction } from "@/app/admin/product-actions";
import { StatusBadge } from "@/components/admin/catalog/status-badge";
import { ConfirmBox } from "@/components/admin/products/confirm-box";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import type { FieldErrors, Page } from "@/lib/admin/catalog";
import { mergeById } from "@/lib/admin/list-state";
import { LABEL_MAX, PRODUCT_MESSAGES, validateStoreProductCreate, validateStoreProductPatch, type StoreProduct } from "@/lib/admin/products";
import { cn } from "@/lib/utils";

/** 마트 추가 선택지: 실효 활성 마트(마트·지역 모두 활성)만. */
export type StoreOption = { id: string; name: string; regionName: string };

/**
 * 이 상품을 파는 마트(마트별 상품). 추가·매장 표기명 수정·비활성화/재활성화. 삭제는 없다(가격이 참조).
 * 마트가 실효 비활성(마트나 지역 비활성)이면 배지로 구분한다 — 그 마트에는 가격을 입력할 수 없다(T08).
 */
export function StoreProductSection({
  productId,
  productActive,
  initialPage,
  stores,
  regionNames,
  storesTruncated,
  announce,
}: {
  productId: string;
  productActive: boolean;
  initialPage: Page<StoreProduct>;
  stores: StoreOption[];
  regionNames: Record<string, string>;
  storesTruncated: boolean;
  announce: (message: string) => void;
}) {
  const formId = useId();
  const [items, setItems] = useState(initialPage.items);
  const [cursor, setCursor] = useState(initialPage.nextCursor);
  const [moreError, setMoreError] = useState<string | null>(null);
  const [loadingMore, startLoadMore] = useTransition();
  const [adding, setAdding] = useState(false);
  const addButtonRef = useRef<HTMLButtonElement>(null);
  const returnToAdd = useRef(false);

  useEffect(() => {
    if (!adding && returnToAdd.current) {
      returnToAdd.current = false;
      addButtonRef.current?.focus();
    }
  }, [adding]);

  function closeAdd() {
    returnToAdd.current = true;
    setAdding(false);
  }

  function loadMore() {
    if (!cursor) return;
    setMoreError(null);
    startLoadMore(async () => {
      const result = await loadMoreStoreProductsAction(productId, cursor);
      if (!result.ok) return setMoreError(result.message);
      setItems((current) => mergeById(current, result.page.items));
      setCursor(result.page.nextCursor);
    });
  }

  const linked = new Set(items.map((item) => item.storeId));
  const available = stores.filter((store) => !linked.has(store.id));

  return (
    <section aria-labelledby={`${formId}-title`} className="rounded-xl border bg-surface p-4 sm:p-6">
      <div className="flex items-center justify-between gap-3">
        <h2 id={`${formId}-title`} className="text-lg font-bold">
          파는 마트
        </h2>
        {!adding ? (
          <Button ref={addButtonRef} type="button" size="sm" onClick={() => setAdding(true)} disabled={!productActive}>
            <Plus aria-hidden />
            마트 추가
          </Button>
        ) : null}
      </div>
      <p className="mt-1 text-xs text-muted-foreground">
        {productActive
          ? "마트마다 매장 표기명(전단·가격표에 적힌 이름)을 따로 적을 수 있어요. 가격은 마트별 상품에 기록돼요."
          : "비활성 상품에는 마트를 새로 연결할 수 없어요. 상품을 다시 활성화하면 추가할 수 있어요."}
      </p>

      {adding ? (
        <AddStoreForm
          productId={productId}
          stores={available}
          storesTruncated={storesTruncated}
          onCancel={closeAdd}
          onAdded={(item) => {
            setItems((current) => [item, ...current.filter((entry) => entry.id !== item.id)]);
            announce(`파는 마트를 추가했어요: ${item.storeName}`);
            closeAdd();
          }}
        />
      ) : null}

      {items.length === 0 ? (
        <p className="mt-4 text-sm text-muted-foreground">연결된 마트가 없어요.</p>
      ) : (
        <ul className="mt-4 flex flex-col gap-3" aria-label="파는 마트 목록">
          {items.map((item) => (
            <StoreProductRow
              key={item.id}
              item={item}
              regionName={regionNames[item.regionCode] ?? item.regionCode}
              productId={productId}
              onUpdated={(next, message) => {
                setItems((current) => current.map((entry) => (entry.id === next.id ? next : entry)));
                announce(message);
              }}
            />
          ))}
        </ul>
      )}

      {cursor ? (
        <div className="mt-4 flex justify-center">
          <Button type="button" variant="outline" onClick={loadMore} disabled={loadingMore} aria-busy={loadingMore}>
            {loadingMore ? (
              <>
                <LoaderCircle aria-hidden className="animate-spin" />
                불러오는 중…
              </>
            ) : (
              "더 보기"
            )}
          </Button>
        </div>
      ) : null}
      {moreError ? (
        <p role="alert" className="mt-2 text-center text-sm font-medium text-red-700">
          {moreError}
        </p>
      ) : null}
    </section>
  );
}

function AddStoreForm({
  productId,
  stores,
  storesTruncated,
  onAdded,
  onCancel,
}: {
  productId: string;
  stores: StoreOption[];
  storesTruncated: boolean;
  onAdded: (item: StoreProduct) => void;
  onCancel: () => void;
}) {
  const formId = useId();
  const [values, setValues] = useState({ store_id: "", store_label: "" });
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();
  const formRef = useRef<HTMLFormElement>(null);
  const needFocus = useRef<"first" | "invalid" | null>("first");
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const want = needFocus.current;
    if (!want || pending) return;
    needFocus.current = null;
    const target =
      want === "first"
        ? formRef.current?.querySelector<HTMLElement>("select")
        : (formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]') ?? formRef.current?.querySelector<HTMLElement>("[data-form-error]"));
    target?.focus();
  }, [tick, pending]);

  function fail(errors: FieldErrors, message: string | null) {
    const { _form: form, ...rest } = errors;
    setFieldErrors(rest);
    setFormError(message ?? form ?? null);
    needFocus.current = "invalid";
    setTick((n) => n + 1);
  }

  function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const input = { ...values, product_id: productId };
    const validated = validateStoreProductCreate(input);
    if (!validated.ok) return fail(validated.fieldErrors, null);
    startTransition(async () => {
      const result = await createStoreProductAction(input);
      if (result.ok) onAdded(result.value);
      // 409(이미 연결됨)는 상품 쪽 필드 문구라 마트 선택 옆에 보여 준다
      else fail({ ...result.failure.fieldErrors, store_id: result.failure.fieldErrors.store_id ?? result.failure.fieldErrors.product_id }, result.failure.formError);
    });
  }

  const field = (name: keyof typeof values) => ({
    id: `${formId}-${name}`,
    name,
    value: values[name],
    onChange: (event: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
      const value = event.target.value;
      setValues((current) => ({ ...current, [name]: value }));
      if (fieldErrors[name]) setFieldErrors((current) => ({ ...current, [name]: undefined }));
    },
    "aria-invalid": fieldErrors[name] ? (true as const) : undefined,
    "aria-describedby": fieldErrors[name] ? `${formId}-${name}-error` : undefined,
    disabled: pending,
  });

  return (
    <form ref={formRef} onSubmit={onSubmit} noValidate aria-busy={pending} aria-label="파는 마트 추가" className="mt-4 flex flex-col gap-4 rounded-lg border p-4">
      {formError ? (
        <p data-form-error tabIndex={-1} role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm font-medium text-red-800">
          {formError}
        </p>
      ) : null}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${formId}-store_id`}>마트</Label>
        <NativeSelect {...field("store_id")}>
          <option value="" disabled>
            마트를 고르세요
          </option>
          {stores.map((store) => (
            <option key={store.id} value={store.id}>
              {store.name} ({store.regionName})
            </option>
          ))}
        </NativeSelect>
        {stores.length === 0 ? <p className="text-sm text-muted-foreground">더 연결할 활성 마트가 없어요.</p> : null}
        {storesTruncated ? <p className="text-sm text-muted-foreground">마트가 많아 처음 1,000개만 보여요.</p> : null}
        {fieldErrors.store_id ? (
          <p id={`${formId}-store_id-error`} className="text-sm font-medium text-red-700">
            {fieldErrors.store_id}
          </p>
        ) : null}
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${formId}-store_label`}>
          매장 표기명 <span className="font-normal text-muted-foreground">(선택)</span>
        </Label>
        <Input {...field("store_label")} autoComplete="off" maxLength={LABEL_MAX + 50} placeholder="예: 농심 신라면 멀티 5입" />
        {fieldErrors.store_label ? (
          <p id={`${formId}-store_label-error`} className="text-sm font-medium text-red-700">
            {fieldErrors.store_label}
          </p>
        ) : null}
      </div>
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button type="button" variant="outline" onClick={onCancel} disabled={pending}>
          취소
        </Button>
        <Button type="submit" disabled={pending}>
          {pending ? (
            <>
              <LoaderCircle aria-hidden className="animate-spin" />
              추가 중…
            </>
          ) : (
            "추가"
          )}
        </Button>
      </div>
    </form>
  );
}

function StoreProductRow({
  item,
  regionName,
  productId,
  onUpdated,
}: {
  item: StoreProduct;
  regionName: string;
  productId: string;
  onUpdated: (item: StoreProduct, message: string) => void;
}) {
  const [mode, setMode] = useState<"view" | "edit" | "confirm">("view");
  const [label, setLabel] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();
  const editRef = useRef<HTMLButtonElement>(null);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const returnFocus = useRef<"edit" | "toggle" | null>(null);
  const titleId = `${item.id}-store`;

  useEffect(() => {
    if (mode === "edit") inputRef.current?.focus();
    if (mode === "view" && returnFocus.current) {
      (returnFocus.current === "edit" ? editRef : toggleRef).current?.focus();
      returnFocus.current = null;
    }
  }, [mode]);

  function close(focus: "edit" | "toggle") {
    returnFocus.current = focus;
    setError(null);
    setMode("view");
  }

  function save(patch: Record<string, unknown>, message: (next: StoreProduct) => string, focus: "edit" | "toggle") {
    const validated = validateStoreProductPatch(patch);
    if (!validated.ok) {
      setError(validated.fieldErrors._form ?? validated.fieldErrors.store_label ?? PRODUCT_MESSAGES.patchInvalid);
      if (focus === "edit") inputRef.current?.focus();
      return;
    }
    startTransition(async () => {
      const result = await updateStoreProductAction(item.id, productId, validated.value);
      if (!result.ok) {
        setError(result.failure.fieldErrors.store_label ?? result.failure.formError ?? "처리하지 못했어요.");
        if (focus === "edit") inputRef.current?.focus();
        return;
      }
      onUpdated(result.value, message(result.value));
      close(focus);
    });
  }

  function onSubmitLabel(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    // 공백뿐이면 null(지우기). 서버와 같은 공백 정리 뒤 값이 같으면 요청하지 않는다.
    const validated = validateStoreProductPatch({ store_label: label });
    if (validated.ok && validated.value.store_label === item.storeLabel) {
      setError(PRODUCT_MESSAGES.noChanges);
      inputRef.current?.focus();
      return;
    }
    save({ store_label: label }, (saved) => (saved.storeLabel ? `매장 표기명을 저장했어요: ${saved.storeName}` : `매장 표기명을 지웠어요: ${saved.storeName}`), "edit");
  }

  return (
    <li data-row-id={item.id} aria-labelledby={titleId} className="rounded-lg border p-3">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 id={titleId} className={cn("min-w-0 font-semibold [overflow-wrap:anywhere]", !item.effectiveActive && "text-muted-foreground")}>
              {item.storeName}
            </h3>
            <StatusBadge active={item.active} />
            {!item.storeEffectiveActive ? (
              <span className="inline-flex items-center gap-1 rounded-full border border-dashed border-amber-500 bg-amber-50 px-2 py-0.5 text-xs font-semibold text-amber-900">
                <StoreIcon aria-hidden className="size-3.5" />
                마트 비활성
              </span>
            ) : null}
          </div>
          <dl className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted-foreground">
            <div className="flex min-w-0 gap-1">
              <dt className="shrink-0">지역</dt>
              <dd className="min-w-0 font-medium text-foreground [overflow-wrap:anywhere]">{regionName}</dd>
            </div>
            <div className="flex min-w-0 gap-1">
              <dt className="shrink-0">매장 표기명</dt>
              <dd className="min-w-0 font-medium text-foreground [overflow-wrap:anywhere]">{item.storeLabel ?? "없음"}</dd>
            </div>
          </dl>
          {item.active && !item.storeEffectiveActive ? (
            <p className="mt-1 text-xs text-muted-foreground">마트나 지역이 비활성이라 이 마트에는 가격을 입력할 수 없어요.</p>
          ) : null}
        </div>
        {mode === "view" ? (
          <div className="flex shrink-0 flex-wrap gap-2">
            {item.effectiveActive ? (
              <Button asChild size="sm" aria-describedby={titleId}>
                <Link href={`/admin/prices/new?store_id=${item.storeId}&store_product_id=${item.id}`}>가격 입력</Link>
              </Button>
            ) : null}
            <Button asChild variant="outline" size="sm" aria-describedby={titleId}>
              <Link href={`/admin/prices?store_id=${item.storeId}&store_product_id=${item.id}`}>가격 보기</Link>
            </Button>
            <Button
              ref={editRef}
              type="button"
              variant="outline"
              size="sm"
              aria-describedby={titleId}
              onClick={() => {
                setLabel(item.storeLabel ?? "");
                setMode("edit");
              }}
            >
              표기명 수정
            </Button>
            <Button ref={toggleRef} type="button" variant="outline" size="sm" aria-describedby={titleId} onClick={() => setMode("confirm")}>
              {item.active ? "비활성화" : "재활성화"}
            </Button>
          </div>
        ) : null}
      </div>

      {mode === "edit" ? (
        <form onSubmit={onSubmitLabel} noValidate aria-label={`${item.storeName} 매장 표기명 수정`} className="mt-3 flex flex-col gap-1.5 border-t pt-3">
          <Label htmlFor={`${item.id}-label`}>매장 표기명</Label>
          <Input
            ref={inputRef}
            id={`${item.id}-label`}
            value={label}
            onChange={(event) => {
              setLabel(event.target.value);
              if (error) setError(null);
            }}
            autoComplete="off"
            maxLength={LABEL_MAX + 50}
            disabled={pending}
            aria-invalid={error ? true : undefined}
            aria-describedby={cn(`${item.id}-label-hint`, error && `${item.id}-label-error`)}
          />
          <p id={`${item.id}-label-hint`} className="text-xs text-muted-foreground">
            비워 두고 저장하면 표기명을 지워요.
          </p>
          {error ? (
            <p id={`${item.id}-label-error`} className="text-sm font-medium text-red-700">
              {error}
            </p>
          ) : null}
          <div className="mt-1 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button type="button" variant="outline" onClick={() => close("edit")} disabled={pending}>
              취소
            </Button>
            <Button type="submit" disabled={pending}>
              {pending ? (
                <>
                  <LoaderCircle aria-hidden className="animate-spin" />
                  저장 중…
                </>
              ) : (
                "저장"
              )}
            </Button>
          </div>
        </form>
      ) : null}

      {mode === "confirm" ? (
        <ConfirmBox
          title={item.active ? "이 마트에서 파는 상품을 비활성화할까요?" : "이 마트에서 파는 상품을 다시 활성화할까요?"}
          description={
            item.active
              ? `${item.storeName}의 이 상품에 새 가격을 입력할 수 없고 비교에서 빠져요. 가격 기록은 남고, 다시 활성화하면 보여요.`
              : `${item.storeName}에서 다시 가격을 입력하고 비교할 수 있어요(마트가 활성일 때).`
          }
          confirmLabel={item.active ? "비활성화" : "재활성화"}
          pending={pending}
          error={error}
          onConfirm={() =>
            save({ active: !item.active }, (saved) => `파는 마트를 ${saved.active ? "다시 활성화" : "비활성화"}했어요: ${saved.storeName}`, "toggle")
          }
          onCancel={() => close("toggle")}
        />
      ) : null}
    </li>
  );
}
