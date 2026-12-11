"use client";

import { useEffect, useId, useRef, useState, useTransition } from "react";
import { LoaderCircle, Lock } from "lucide-react";

import { updateProductAction } from "@/app/admin/product-actions";
import { StatusBadge } from "@/components/admin/catalog/status-badge";
import { ConfirmBox } from "@/components/admin/products/confirm-box";
import { AliasSection, BarcodeSection } from "@/components/admin/products/product-identifiers";
import { StoreProductSection, type StoreOption } from "@/components/admin/products/store-products";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { type FieldErrors, type Page, type ProductGroup } from "@/lib/admin/catalog";
import {
  PRODUCT_MESSAGES,
  PRODUCT_NAME_MAX,
  PRODUCT_TYPE_LABELS,
  TEXT_MAX,
  buildProductPatch,
  deactivateBarcodeNote,
  formatAttributes,
  formatEffectiveBase,
  formatSpec,
  type ProductDetail,
  type StoreProduct,
} from "@/lib/admin/products";
import { cn } from "@/lib/utils";

type Props = {
  initialProduct: ProductDetail;
  /** 같은 카테고리의 상품군(비활성 포함). 이동은 활성 상품군으로만 */
  groups: ProductGroup[];
  storeProducts: Page<StoreProduct>;
  stores: StoreOption[];
  /** 지역 코드 → 이름(비활성 지역 포함) */
  regionNames: Record<string, string>;
  storesTruncated: boolean;
  created: boolean;
};

/**
 * 상품 상세: 수정 가능한 정보(이름·브랜드·제조사·상품군·활성)와 바꿀 수 없는 정보(유형·규격·원산지·속성·실효 기준)를
 * 나눠 보여 주고, 바코드·별칭·마트별 상품을 관리한다. 변경 결과는 한 상태 영역(role=status)에 알린다.
 */
export function ProductDetailView({ initialProduct, groups, storeProducts, stores, regionNames, storesTruncated, created }: Props) {
  const [product, setProduct] = useState(initialProduct);
  const [status, setStatus] = useState(created ? `‘${initialProduct.name}’ 상품을 등록했어요. 바코드와 파는 마트를 이어서 추가할 수 있어요.` : "");
  const headingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (created) headingRef.current?.focus();
  }, [created]);

  return (
    <div className="flex flex-col gap-6">
      <p role="status" aria-live="polite" className="min-h-5 text-sm font-medium text-primary [overflow-wrap:anywhere]">
        {status}
      </p>

      <ActiveHeader product={product} headingRef={headingRef} onChanged={(next, message) => {
        setProduct((current) => ({ ...current, ...next }));
        setStatus(message);
      }} />

      <EditableInfo
        product={product}
        groups={groups}
        onSaved={(next) => {
          setProduct((current) => ({ ...current, ...next }));
          setStatus(`‘${next.name}’ 상품 정보를 저장했어요.`);
        }}
      />

      <FixedInfo product={product} categoryName={groups.find((group) => group.categoryId === product.categoryId)?.categoryName} />

      <BarcodeSection
        productId={product.id}
        barcodes={product.barcodes}
        onChange={(barcodes, message) => {
          setProduct((current) => ({ ...current, barcodes }));
          setStatus(message);
        }}
      />

      <AliasSection
        productId={product.id}
        productName={product.name}
        aliases={product.aliases}
        onChange={(aliases, message) => {
          setProduct((current) => ({ ...current, aliases }));
          setStatus(message);
        }}
      />

      <StoreProductSection
        productId={product.id}
        productActive={product.active}
        initialPage={storeProducts}
        stores={stores}
        regionNames={regionNames}
        storesTruncated={storesTruncated}
        announce={setStatus}
      />
    </div>
  );
}

function ActiveHeader({
  product,
  headingRef,
  onChanged,
}: {
  product: ProductDetail;
  headingRef: React.RefObject<HTMLHeadingElement | null>;
  onChanged: (product: ProductDetail | Omit<ProductDetail, "barcodes" | "aliases">, message: string) => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();
  const toggleRef = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef(false);

  useEffect(() => {
    if (!confirming && returnFocus.current) {
      returnFocus.current = false;
      toggleRef.current?.focus();
    }
  }, [confirming]);

  function close() {
    returnFocus.current = true;
    setError(null);
    setConfirming(false);
  }

  function toggle() {
    const next = !product.active;
    startTransition(async () => {
      const result = await updateProductAction(product.id, { active: next });
      if (!result.ok) {
        setError(result.failure.formError ?? Object.values(result.failure.fieldErrors)[0] ?? "처리하지 못했어요.");
        return;
      }
      onChanged(result.value, `‘${result.value.name}’ 상품을 ${next ? "다시 활성화" : "비활성화"}했어요.`);
      close();
    });
  }

  return (
    <div>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <h1 ref={headingRef} tabIndex={-1} className={cn("min-w-0 text-2xl font-bold [overflow-wrap:anywhere]", !product.active && "text-muted-foreground")}>
            {product.name}
          </h1>
          <StatusBadge active={product.active} />
        </div>
        {!confirming ? (
          <Button ref={toggleRef} type="button" variant="outline" className="self-start" onClick={() => setConfirming(true)}>
            {product.active ? "비활성화" : "재활성화"}
          </Button>
        ) : null}
      </div>
      {confirming ? (
        <ConfirmBox
          title={product.active ? "이 상품을 비활성화할까요?" : "이 상품을 다시 활성화할까요?"}
          description={
            product.active
              ? "소비자 화면과 가격 비교에서 빠지고 새 가격을 입력할 수 없어요. 바코드·가격 데이터는 남고, 다시 활성화하면 보여요."
              : "상품군·카테고리가 활성이면 소비자 화면에 다시 보여요."
          }
          note={product.active ? deactivateBarcodeNote(product.barcodes.length) : undefined}
          confirmLabel={product.active ? "비활성화" : "재활성화"}
          pending={pending}
          error={error}
          onConfirm={toggle}
          onCancel={close}
        />
      ) : null}
    </div>
  );
}

function EditableInfo({
  product,
  groups,
  onSaved,
}: {
  product: ProductDetail;
  groups: ProductGroup[];
  onSaved: (product: Omit<ProductDetail, "barcodes" | "aliases">) => void;
}) {
  const formId = useId();
  const [editing, setEditing] = useState(false);
  const [values, setValues] = useState({ name: "", brand: "", manufacturer: "", group_id: "" });
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();
  const formRef = useRef<HTMLFormElement>(null);
  const editRef = useRef<HTMLButtonElement>(null);
  const focus = useRef<"first" | "invalid" | "edit" | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const want = focus.current;
    if (!want || pending) return;
    focus.current = null;
    if (want === "edit") return editRef.current?.focus();
    const target =
      want === "first"
        ? formRef.current?.querySelector<HTMLElement>("input")
        : (formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]') ?? formRef.current?.querySelector<HTMLElement>("[data-form-error]"));
    target?.focus();
  }, [tick, editing, pending]);

  function open() {
    setValues({ name: product.name, brand: product.brand ?? "", manufacturer: product.manufacturer ?? "", group_id: product.groupId });
    setFieldErrors({});
    setFormError(null);
    setEditing(true);
    focus.current = "first";
    setTick((n) => n + 1);
  }

  function close() {
    setEditing(false);
    focus.current = "edit";
    setTick((n) => n + 1);
  }

  function fail(errors: FieldErrors, message: string | null) {
    setFieldErrors(errors);
    setFormError(message);
    focus.current = "invalid";
    setTick((n) => n + 1);
  }

  function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const validated = buildProductPatch(product, values);
    if (!validated.ok) return fail(validated.fieldErrors, null);
    if (Object.keys(validated.value).length === 0) return fail({}, PRODUCT_MESSAGES.noChanges);
    startTransition(async () => {
      const result = await updateProductAction(product.id, validated.value);
      if (!result.ok) return fail(result.failure.fieldErrors, result.failure.formError);
      onSaved(result.value);
      close();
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
  const errorText = (name: string) =>
    fieldErrors[name] ? (
      <p id={`${formId}-${name}-error`} className="text-sm font-medium text-red-700">
        {fieldErrors[name]}
      </p>
    ) : null;

  // 이동 대상: 같은 카테고리의 활성 상품군 + 지금 상품군(비활성이어도 그대로 둘 수 있게)
  const groupOptions = groups.filter((group) => group.active || group.id === product.groupId);
  const currentGroup = groups.find((group) => group.id === product.groupId);

  return (
    <section aria-labelledby={`${formId}-title`} className="rounded-xl border bg-surface p-4 sm:p-6">
      <div className="flex items-center justify-between gap-3">
        <h2 id={`${formId}-title`} className="text-lg font-bold">
          기본 정보
        </h2>
        {!editing ? (
          <Button ref={editRef} type="button" variant="outline" size="sm" onClick={open}>
            수정
          </Button>
        ) : null}
      </div>
      <p className="mt-1 text-xs text-muted-foreground">이름·브랜드·제조사 오타와 같은 카테고리 안의 상품군 이동은 고칠 수 있어요.</p>

      {editing ? (
        <form ref={formRef} onSubmit={onSubmit} noValidate aria-busy={pending} className="mt-4 flex flex-col gap-4">
          {formError ? (
            <p data-form-error tabIndex={-1} role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm font-medium text-red-800">
              {formError}
            </p>
          ) : null}
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${formId}-name`}>이름</Label>
            <Input {...field("name")} autoComplete="off" maxLength={PRODUCT_NAME_MAX + 50} />
            {errorText("name")}
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={`${formId}-brand`}>
                브랜드 <span className="font-normal text-muted-foreground">(선택)</span>
              </Label>
              <Input {...field("brand")} autoComplete="off" maxLength={TEXT_MAX + 50} />
              {errorText("brand")}
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={`${formId}-manufacturer`}>
                제조사 <span className="font-normal text-muted-foreground">(선택)</span>
              </Label>
              <Input {...field("manufacturer")} autoComplete="off" maxLength={TEXT_MAX + 50} />
              {errorText("manufacturer")}
            </div>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${formId}-group_id`}>상품군</Label>
            <NativeSelect {...field("group_id")}>
              {groupOptions.map((group) => (
                <option key={group.id} value={group.id}>
                  {group.name}
                  {group.active ? "" : " (비활성)"}
                </option>
              ))}
            </NativeSelect>
            <p className="text-xs text-muted-foreground">같은 카테고리({product.categoryCode})의 활성 상품군으로만 옮길 수 있어요.</p>
            {errorText("group_id")}
          </div>
          <p className="text-xs text-muted-foreground">비워 두고 저장하면 브랜드·제조사를 지워요.</p>
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button type="button" variant="outline" onClick={close} disabled={pending}>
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
      ) : (
        <InfoList
          rows={[
            ["상품군", currentGroup && !currentGroup.active ? `${product.groupName} (비활성 상품군)` : product.groupName],
            ["브랜드", product.brand ?? "없음"],
            ["제조사", product.manufacturer ?? "없음"],
          ]}
        />
      )}
    </section>
  );
}

function FixedInfo({ product, categoryName }: { product: ProductDetail; categoryName?: string }) {
  const base = formatEffectiveBase(product) ?? "확인 불가";
  return (
    <section aria-labelledby="fixed-info-title" className="rounded-xl border border-dashed bg-muted/50 p-4 sm:p-6">
      <h2 id="fixed-info-title" className="flex items-center gap-2 text-lg font-bold">
        <Lock aria-hidden className="size-4" />
        바꿀 수 없는 정보
      </h2>
      <p className="mt-1 text-xs text-muted-foreground">잘못 등록했다면 새 상품을 등록하고 이 상품을 비활성화해 주세요.</p>
      <InfoList
        rows={[
          ["유형", PRODUCT_TYPE_LABELS[product.productType]],
          ["규격", formatSpec(product) ?? "확인 불가"],
          ["단위가격 기준", `${base}${product.baseQuantity ? " (상품 기준)" : " (카테고리 기준)"}`],
          ["원산지", product.origin ?? "없음"],
          ["속성", formatAttributes(product.attributes).join(", ") || "없음"],
          ["카테고리", categoryName ?? product.categoryCode],
        ]}
      />
    </section>
  );
}

function InfoList({ rows }: { rows: [string, string][] }) {
  return (
    <dl className="mt-3 grid gap-x-4 gap-y-2 text-sm sm:grid-cols-[8rem_1fr]">
      {rows.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-muted-foreground">{label}</dt>
          <dd className="min-w-0 font-medium [overflow-wrap:anywhere]">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
