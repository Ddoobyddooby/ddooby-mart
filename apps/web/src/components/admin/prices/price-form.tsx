"use client";

import { Fragment, useEffect, useId, useReducer, useRef, useState, useTransition } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { LoaderCircle } from "lucide-react";

import {
  correctPriceAction,
  createPriceAction,
  loadProductSpecAction,
  loadStoreContextAction,
  type StoreContext,
} from "@/app/admin/price-actions";
import { SourcePicker } from "@/components/admin/prices/source-picker";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import type { FieldErrors, Store } from "@/lib/admin/catalog";
import { formatPeriod, kstEndAfterLastDay, kstLocalOf, kstStartOf, lastDayOf, startDayOf } from "@/lib/admin/kst";
import {
  COUNT_MAX,
  PACK_MAX,
  PRICE_TYPES,
  PRICE_TYPE_HINTS,
  PRICE_TYPE_LABELS,
  fieldsFor,
  newIdempotencyKey,
  priceLabels,
  priceSummary,
  validatePriceInput,
  type PriceRecord,
  type PriceType,
} from "@/lib/admin/prices";
import { INITIAL_CONFIRM, confirmReducer, inputToSave } from "@/lib/admin/price-confirm";
import { QUANTITY_UNIT_LABELS, formatSpec, unitsFor, type Product } from "@/lib/admin/products";
import { cn } from "@/lib/utils";

const EMPTY = {
  store_id: "",
  store_product_id: "",
  price_type: "REGULAR",
  sale_price: "",
  regular_price: "",
  promotion_id: "",
  source_id: "",
  buy_count: "",
  free_count: "",
  description: "",
  card_issuer: "",
  bundle_quantity: "",
  purchase_limit: "",
  observed_at: "",
  valid_from: "",
  valid_until: "",
  quantity: "",
  quantity_unit: "",
  pack_count: "1",
};
type Values = typeof EMPTY;
type Field = keyof Values;

/** 정정 폼 초기값: 원본 값 그대로. 관측 시각은 원본 ISO를 들고 있다가 손대지 않으면 그대로 보낸다. */
function valuesFrom(record: PriceRecord): Values {
  const c = record.conditions;
  return {
    store_id: record.storeId,
    store_product_id: record.storeProductId,
    price_type: record.priceType,
    sale_price: record.salePrice,
    regular_price: record.regularPrice ?? "",
    promotion_id: record.promotionId ?? "",
    source_id: record.sourceId,
    buy_count: record.buyCount ? String(record.buyCount) : "",
    free_count: record.freeCount ? String(record.freeCount) : "",
    description: c.description ?? "",
    card_issuer: c.card_issuer ?? "",
    bundle_quantity: c.bundle_quantity ? String(c.bundle_quantity) : "",
    purchase_limit: c.purchase_limit ? String(c.purchase_limit) : "",
    observed_at: kstLocalOf(record.observedAt) ?? "",
    // 원본 기간은 "원본 기간 유지" 상태에서 ISO 그대로 보낸다. 칸은 '기간 바꾸기'를 눌렀을 때만 쓴다
    valid_from: record.validFrom ? (startDayOf(record.validFrom) ?? "") : "",
    valid_until: record.validUntil ? (lastDayOf(record.validUntil) ?? "") : "",
    quantity: record.quantity,
    quantity_unit: record.quantityUnit,
    pack_count: String(record.packCount),
  };
}

type Props =
  | {
      mode: "create";
      stores: Store[];
      initialStoreId?: string;
      /** ?store_id로 열면 서버가 미리 불러온 선택지(마트별 상품·출처·행사) */
      initialContext?: StoreContext;
      initialStoreProductId?: string;
      /** 미리 고른 상품의 규격 */
      initialProduct?: Product;
      initialObservedAt: string;
    }
  | {
      mode: "correct";
      original: PriceRecord;
      product: Product | null;
      context: StoreContext;
    };

/**
 * 가격 입력·정정 폼. 입력 → 화면 안 요약 확인 → 저장.
 * - 값은 상태로만 들고 있고(FormData 미사용) 서버 액션에 그대로 넘긴다. 형식만 미리 확인하고 판정은 API
 * - 멱등 키: 폼을 열 때 만들고, 실패 후 재전송에는 같은 키, 성공·키 불일치(409 idempotency_mismatch) 뒤에는 새 키
 * - 유형마다 필요한 칸만 보인다(fieldsFor). 숨은 칸의 값은 보내지 않는다
 */
export function PriceForm(props: Props) {
  const formId = useId();
  const router = useRouter();
  const correcting = props.mode === "correct";
  const original = correcting ? props.original : null;
  const [values, setValues] = useState<Values>(() =>
    correcting
      ? valuesFrom(props.original)
      : {
          ...EMPTY,
          store_id: props.initialStoreId ?? "",
          store_product_id: props.initialProduct ? (props.initialStoreProductId ?? "") : "",
          observed_at: props.initialObservedAt,
        },
  );
  const [idempotencyKey, setIdempotencyKey] = useState(() => newIdempotencyKey());
  const [context, setContext] = useState<StoreContext | null>(correcting ? props.context : (props.initialContext ?? null));
  const [contextError, setContextError] = useState<string | null>(null);
  const [product, setProduct] = useState<Product | null>(correcting ? props.product : (props.initialProduct ?? null));
  const [productError, setProductError] = useState<string | null>(null);
  /** 확인 단계: 확인 때 고정한 스냅숏으로만 요약·저장한다(T08 리뷰 S1-R1) */
  const [confirm, dispatch] = useReducer(confirmReducer, INITIAL_CONFIRM);
  const step = confirm.step;
  /** 정정: 원본에 기간이 있으면 처음엔 원본 시각을 그대로 유지한다. 바꾸기·지우기는 명시적 조작으로만(T08 리뷰 S1-2). */
  const [keepPeriod, setKeepPeriod] = useState(() => correcting && Boolean(props.original.validFrom || props.original.validUntil));
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [links, setLinks] = useState<{ existing?: string; latest?: string }>({});
  const [loadingContext, startContext] = useTransition();
  const [loadingProduct, startProduct] = useTransition();
  const [pending, startSubmit] = useTransition();
  const formRef = useRef<HTMLFormElement>(null);
  const confirmRef = useRef<HTMLHeadingElement>(null);
  const focusAfter = useRef<"invalid" | "confirm" | "first" | null>(null);
  const [focusTick, setFocusTick] = useState(0);

  useEffect(() => {
    const want = focusAfter.current;
    if (!want || pending) return;
    focusAfter.current = null;
    if (want === "confirm") return confirmRef.current?.focus();
    if (want === "first") return formRef.current?.querySelector<HTMLElement>("select, input")?.focus();
    const target =
      formRef.current?.querySelector<HTMLElement>("[data-form-error]") ??
      formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]');
    target?.focus();
  }, [focusTick, step, pending]);

  // 마트를 고르면 마트별 상품·출처·행사를 불러온다
  function loadStore(storeId: string) {
    setContext(null);
    setContextError(null);
    setProduct(null);
    if (!storeId) return;
    startContext(async () => {
      const result = await loadStoreContextAction(storeId);
      if (!result.ok) return setContextError(result.message);
      setContext(result.value);
    });
  }

  function selectStoreProduct(id: string) {
    setValues((current) => ({ ...current, store_product_id: id, quantity: "", quantity_unit: "", pack_count: "1" }));
    setProduct(null);
    setProductError(null);
    const item = context?.storeProducts.find((entry) => entry.id === id);
    if (!item) return;
    startProduct(async () => {
      const result = await loadProductSpecAction(item.productId);
      if (!result.ok) return setProductError(result.message);
      setProduct(result.value);
    });
  }

  const type = (PRICE_TYPES as readonly string[]).includes(values.price_type) ? (values.price_type as PriceType) : "REGULAR";
  const fields = fieldsFor(type);
  const labels = priceLabels(type, values.buy_count, values.bundle_quantity);
  /** 규격 없는 신선 상품만 가격에 용량을 적는다(규격 있는 상품은 서버가 복사, 계약 D) */
  const needsQuantity = product !== null && product.productType === "FRESH" && product.quantity === null;
  const storeProduct = context?.storeProducts.find((item) => item.id === values.store_product_id);
  const promotion = context?.promotions.find((item) => item.id === values.promotion_id);
  const storeId = correcting ? original!.storeId : values.store_id;
  const storeName = correcting ? original!.storeName : props.mode === "create" ? props.stores.find((store) => store.id === values.store_id)?.name : undefined;
  const ready = correcting || (Boolean(context) && Boolean(values.store_product_id) && product !== null);

  function set(field: Field, value: string) {
    setValues((current) => ({ ...current, [field]: value }));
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
    dispatch({ type: "edit" });
    focusAfter.current = "invalid";
    setFocusTick((n) => n + 1);
  }

  /**
   * 정정에서 관측 시각을 바꾸지 않았으면 원본 ISO를 그대로 보낸다(분 단위로 잘리지 않게).
   * 원본 기간을 유지 중이면 기간도 원본 ISO 문자열 그대로 보낸다(자정이 아닌 시각·한쪽만 있는 기간·초/소수초 보존).
   */
  function payload(): Record<string, string> {
    const observed = original && values.observed_at === kstLocalOf(original.observedAt) ? original.observedAt : values.observed_at;
    const period = original && keepPeriod ? { valid_from: original.validFrom ?? "", valid_until: original.validUntil ?? "" } : {};
    return { ...values, ...period, observed_at: observed, idempotency_key: idempotencyKey };
  }

  function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (confirm.sourceCreating > 0) return;
    setLinks({});
    const input = payload();
    const validated = validatePriceInput(input, { mode: props.mode, needsQuantity });
    if (!validated.ok) {
      const { _form: message, ...rest } = validated.fieldErrors;
      return fail(rest, message ?? null);
    }
    setFormError(null);
    setFieldErrors({});
    // 요약(검증된 본문)과 저장(같은 입력)을 이 시점의 값으로 고정한다
    dispatch({ type: "open", snapshot: { input, body: validated.value } });
    focusAfter.current = "confirm";
    setFocusTick((n) => n + 1);
  }

  function save() {
    const input = inputToSave(confirm);
    if (pending || !input) return;
    startSubmit(async () => {
      const result = correcting
        ? await correctPriceAction(original!.id, input, needsQuantity)
        : await createPriceAction(input, needsQuantity);
      if (result.ok) {
        setIdempotencyKey(newIdempotencyKey());
        router.push(`/admin/prices/${result.value.id}?${correcting ? "corrected" : "created"}=1`);
        router.refresh();
        return;
      }
      const failure = result.failure;
      if (failure.renewKey) setIdempotencyKey(newIdempotencyKey());
      setLinks({ existing: failure.existingPriceId, latest: failure.latestPriceId });
      fail(failure.fieldErrors, failure.formError);
    });
  }

  const field = (name: Field, hint?: string) => {
    const id = `${formId}-${name}`;
    const error = fieldErrors[name];
    return {
      input: {
        id,
        name,
        value: values[name],
        onChange: (event: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => set(name, event.target.value),
        "aria-invalid": error ? (true as const) : undefined,
        "aria-describedby": cn(hint && `${id}-hint`, error && `${id}-error`) || undefined,
        disabled: pending,
      },
      hint: hint ? (
        <p id={`${id}-hint`} className="text-xs text-muted-foreground">
          {hint}
        </p>
      ) : null,
      error: error ? (
        <p id={`${id}-error`} className="text-sm font-medium text-red-700">
          {error}
        </p>
      ) : null,
    };
  };

  const periodPreview = formatPeriod(
    values.valid_from ? kstStartOf(values.valid_from) : null,
    values.valid_until ? kstEndAfterLastDay(values.valid_until) : null,
  );
  const typeHintId = `${formId}-type-hint`;
  // 요약의 출처·행사는 스냅숏 본문의 id로 찾는다(현재 선택값이 아니라)
  const snapshot = confirm.snapshot;
  const snapshotSource = snapshot ? context?.sources.find((item) => item.id === snapshot.body.source_id) : undefined;
  const snapshotPromotion = snapshot?.body.promotion_id ? context?.promotions.find((item) => item.id === snapshot.body.promotion_id) : undefined;

  return (
    <form ref={formRef} onSubmit={onSubmit} noValidate aria-labelledby={`${formId}-title`} className="flex flex-col gap-5">
      <h2 id={`${formId}-title`} className="sr-only">
        {correcting ? "가격 정정" : "가격 입력"}
      </h2>
      {formError ? (
        <div data-form-error tabIndex={-1} role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm font-medium text-red-800">
          <p>{formError}</p>
          {links.latest ? (
            <Link href={`/admin/prices/${links.latest}`} className="mt-1 inline-block underline underline-offset-4">
              최신 정정본 보기
            </Link>
          ) : null}
        </div>
      ) : null}

      {/* 1. 어디의 무엇 */}
      <fieldset className="flex flex-col gap-4 rounded-xl border bg-surface p-4" disabled={step === "confirm"}>
        <legend className="px-1 font-bold">마트와 상품</legend>
        {props.mode === "create" ? (
          <>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={`${formId}-store_id`}>마트</Label>
              <NativeSelect
                {...field("store_id").input}
                onChange={(event) => {
                  set("store_id", event.target.value);
                  setValues((current) => ({ ...current, store_id: event.target.value, store_product_id: "", promotion_id: "", source_id: "" }));
                  loadStore(event.target.value);
                }}
              >
                <option value="">마트를 고르세요</option>
                {props.stores.map((store) => (
                  <option key={store.id} value={store.id}>
                    {store.name} ({store.regionCode})
                  </option>
                ))}
              </NativeSelect>
              <p className="text-xs text-muted-foreground">운영 중인(마트·지역 모두 활성) 마트만 보여요.</p>
            </div>
            {loadingContext ? <Loading text="마트의 상품·출처·행사를 불러오는 중…" /> : null}
            {contextError ? <p role="alert" className="text-sm font-medium text-red-700">{contextError}</p> : null}
            {context ? (
              <div className="flex flex-col gap-1.5">
                <Label htmlFor={`${formId}-store_product_id`}>상품</Label>
                <NativeSelect {...field("store_product_id").input} onChange={(event) => selectStoreProduct(event.target.value)}>
                  <option value="">상품을 고르세요</option>
                  {context.storeProducts.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.productName}
                      {item.storeLabel ? ` — 매장 표기 "${item.storeLabel}"` : ""}
                    </option>
                  ))}
                </NativeSelect>
                {field("store_product_id").error}
                {context.storeProducts.length === 0 ? (
                  <p className="text-sm text-muted-foreground">
                    이 마트에 가격을 넣을 수 있는 상품이 없어요. 상품 상세의 &lsquo;파는 마트&rsquo;에서 먼저 연결해 주세요.
                  </p>
                ) : null}
                {context.truncated ? <p className="text-xs text-amber-800">목록이 많아 일부만 보여요.</p> : null}
              </div>
            ) : null}
          </>
        ) : (
          <p className="text-sm">
            <span className="font-bold">{original!.storeName}</span> · {original!.productName}
            <span className="block text-xs text-muted-foreground">정정은 같은 마트·상품에서만 해요. 다른 상품이면 새로 입력해 주세요.</span>
          </p>
        )}
        {loadingProduct ? <Loading text="상품 규격을 불러오는 중…" /> : null}
        {productError ? <p role="alert" className="text-sm font-medium text-red-700">{productError}</p> : null}
        {product ? <SpecBlock product={product} needsQuantity={needsQuantity} field={field} pending={pending} /> : null}
        {correcting && !product ? <p className="text-sm text-muted-foreground">규격: {formatSpec(original!) ?? "확인 불가"} (원본 기록 기준)</p> : null}
      </fieldset>

      {ready ? (
        <>
          {/* 2. 가격 */}
          <fieldset className="flex flex-col gap-4 rounded-xl border bg-surface p-4" disabled={step === "confirm"}>
            <legend className="px-1 font-bold">가격</legend>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={`${formId}-price_type`}>가격 유형</Label>
              <NativeSelect {...field("price_type").input} aria-describedby={typeHintId}>
                {PRICE_TYPES.map((entry) => (
                  <option key={entry} value={entry}>
                    {PRICE_TYPE_LABELS[entry]}
                  </option>
                ))}
              </NativeSelect>
              <p id={typeHintId} className="text-xs text-muted-foreground">
                {PRICE_TYPE_HINTS[type]}
              </p>
            </div>

            {fields.buyFree ? (
              <div className="grid grid-cols-2 gap-3">
                <NumberField label="사는 개수" f={field("buy_count")} max={COUNT_MAX} />
                <NumberField label="더 주는 개수" f={field("free_count")} max={COUNT_MAX} />
              </div>
            ) : null}
            {fields.bundle ? <NumberField label="묶음 수량(개)" f={field("bundle_quantity", "2개 이상. 예: 3개 묶음이면 3")} max={COUNT_MAX} /> : null}

            <div className="grid gap-3 sm:grid-cols-2">
              <WonField label={labels.sale} f={field("sale_price", "쉼표는 넣어도 돼요.")} existing={links.existing} />
              <WonField label={`${labels.regular} (선택)`} f={field("regular_price", "모르면 비워 두세요.")} />
            </div>

            {fields.promotion ? (
              <div className="flex flex-col gap-1.5">
                <Label htmlFor={`${formId}-promotion_id`}>행사</Label>
                {(() => {
                  const f = field("promotion_id", "기간은 행사 기간을 그대로 따라요.");
                  return (
                    <>
                      <NativeSelect {...f.input}>
                        <option value="">행사를 고르세요</option>
                        {(context?.promotions ?? []).map((item) => (
                          <option key={item.id} value={item.id}>
                            {item.title} · {formatPeriod(item.validFrom, item.validUntil)}
                          </option>
                        ))}
                      </NativeSelect>
                      {f.hint}
                      {f.error}
                      {context && context.promotions.length === 0 ? (
                        <p className="text-sm text-muted-foreground">
                          이 마트에 활성 행사가 없어요.{" "}
                          <Link href={`/admin/promotions?store_id=${storeId}`} className="underline underline-offset-4">
                            행사 관리에서 등록
                          </Link>
                          한 뒤 다시 와 주세요.
                        </p>
                      ) : null}
                    </>
                  );
                })()}
              </div>
            ) : null}

            {fields.description !== "none" ? (
              <TextField
                label={fields.description === "required" ? "조건" : "조건 (선택)"}
                f={field("description", type === "MEMBER" ? "예: OO멤버십 회원" : type === "CARD" ? "예: OO카드 결제 시" : "예: 1인 1회")}
                maxLength={200}
              />
            ) : null}
            {fields.cardIssuer ? <TextField label="카드사 (선택)" f={field("card_issuer")} maxLength={50} /> : null}
            <NumberField label="1회 구매 한도 (선택)" f={field("purchase_limit", "예: 1인 2개까지면 2")} max={COUNT_MAX} />
          </fieldset>

          {/* 3. 기간·근거 */}
          <fieldset className="flex flex-col gap-4 rounded-xl border bg-surface p-4" disabled={step === "confirm"}>
            <legend className="px-1 font-bold">기간과 근거</legend>
            {fields.period && original && keepPeriod ? (
              <div className="flex flex-col gap-2" role="group" aria-labelledby={`${formId}-kept-period`}>
                <p id={`${formId}-kept-period`} className="text-sm">
                  <span className="text-muted-foreground">기간(원본 그대로): </span>
                  <span className="font-medium">{formatPeriod(original.validFrom, original.validUntil)}</span>
                </p>
                <div className="flex flex-wrap gap-2">
                  <Button type="button" variant="outline" size="sm" onClick={() => setKeepPeriod(false)}>
                    기간 바꾸기
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      setKeepPeriod(false);
                      set("valid_from", "");
                      set("valid_until", "");
                    }}
                  >
                    기간 지우기
                  </Button>
                </div>
              </div>
            ) : fields.period ? (
              <div className="flex flex-col gap-2">
                <div className="grid gap-3 sm:grid-cols-2">
                  <DateField label="시작일 (선택)" f={field("valid_from")} />
                  <DateField label="마지막 날 (선택, 그날 포함)" f={field("valid_until")} />
                </div>
                <p className="text-sm" aria-live="polite">
                  <span className="text-muted-foreground">기간: </span>
                  <span className="font-medium">{values.valid_from || values.valid_until ? periodPreview : "정하지 않음(기간 없는 가격)"}</span>
                </p>
              </div>
            ) : promotion ? (
              <p className="text-sm">
                <span className="text-muted-foreground">기간(행사): </span>
                <span className="font-medium">{formatPeriod(promotion.validFrom, promotion.validUntil)}</span>
              </p>
            ) : null}
            {original && fields.period && !keepPeriod && (original.validFrom || original.validUntil) ? (
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
                <span className="text-muted-foreground">
                  원본 기간: {formatPeriod(original.validFrom, original.validUntil)}
                  {(original.validFrom && !startDayOf(original.validFrom)) || (original.validUntil && !lastDayOf(original.validUntil))
                    ? " (시각까지 있는 기간이라 날짜 칸에는 비워 뒀어요)"
                    : ""}
                </span>
                <Button type="button" variant="ghost" size="sm" className="h-auto px-1 py-0 underline" onClick={() => setKeepPeriod(true)}>
                  원본 기간으로 되돌리기
                </Button>
              </div>
            ) : null}

            <div className="flex flex-col gap-1.5">
              <Label htmlFor={`${formId}-observed_at`}>확인한 날짜와 시각 (한국 시간)</Label>
              <Input type="datetime-local" step={60} className="w-full sm:w-64" {...field("observed_at").input} />
              {field("observed_at").error}
            </div>

            {context ? (
              <SourcePicker
                id={`${formId}-source_id`}
                storeId={storeId}
                storeName={storeName ?? ""}
                sources={context.sources}
                value={values.source_id}
                error={fieldErrors.source_id}
                disabled={pending || step === "confirm"}
                onChange={(id) => set("source_id", id)}
                onCreateStart={() => dispatch({ type: "sourceStart" })}
                onCreateEnd={(created) => {
                  // 새 출처는 선택 출처를 바꾼다. 확인 단계였다면 닫고 다시 확인하게 한다
                  dispatch({ type: "sourceDone", changed: created !== null });
                }}
                onCreated={(created) => {
                  setContext((current) => (current ? { ...current, sources: [created, ...current.sources] } : current));
                  set("source_id", created.id);
                }}
              />
            ) : null}
          </fieldset>

          {step === "edit" && confirm.notice ? (
            <p role="status" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm font-medium text-amber-900">
              {confirm.notice}
            </p>
          ) : null}
          {step === "edit" ? (
            <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              {correcting ? (
                <Button asChild variant="outline">
                  <Link href={`/admin/prices/${original!.id}`}>취소</Link>
                </Button>
              ) : null}
              <Button type="submit" disabled={pending || confirm.sourceCreating > 0} aria-busy={confirm.sourceCreating > 0}>
                {confirm.sourceCreating > 0 ? (
                  <>
                    <LoaderCircle aria-hidden className="animate-spin" />
                    출처 만드는 중…
                  </>
                ) : correcting ? (
                  "정정 내용 확인"
                ) : (
                  "입력 내용 확인"
                )}
              </Button>
            </div>
          ) : (
            <section aria-labelledby={`${formId}-confirm`} className="rounded-xl border border-amber-300 bg-amber-50 p-4">
              <h3 id={`${formId}-confirm`} ref={confirmRef} tabIndex={-1} className="font-bold">
                {correcting ? "이대로 정정할까요?" : "이대로 저장할까요?"}
              </h3>
              <p className="mt-1 text-sm text-muted-foreground">
                {correcting ? "원본은 '정정됨'으로 남고, 이 내용이 새 현재 가격이 돼요." : "저장하면 바로 현재 가격으로 보여요. 잘못 넣었으면 정정하거나 철회할 수 있어요."}
              </p>
              <dl className="mt-3 grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
                <dt className="text-muted-foreground">상품</dt>
                <dd className="font-medium [overflow-wrap:anywhere]">
                  {storeName} · {correcting ? original!.productName : storeProduct?.productName}
                </dd>
                {(snapshot ? priceSummary(snapshot.body, { promotion: snapshotPromotion, source: snapshotSource }) : []).map((row) => (
                  <Fragment key={row.label}>
                    <dt className="text-muted-foreground">{row.label}</dt>
                    <dd className="font-medium [overflow-wrap:anywhere]">{row.value}</dd>
                  </Fragment>
                ))}
              </dl>
              <div className="mt-4 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
                <Button
                  type="button"
                  variant="outline"
                  disabled={pending}
                  onClick={() => {
                    dispatch({ type: "edit" });
                    focusAfter.current = "first";
                    setFocusTick((n) => n + 1);
                  }}
                >
                  고치기
                </Button>
                <Button type="button" onClick={save} disabled={pending || !snapshot} aria-busy={pending}>
                  {pending ? (
                    <>
                      <LoaderCircle aria-hidden className="animate-spin" />
                      저장 중…
                    </>
                  ) : correcting ? (
                    "정정 저장"
                  ) : (
                    "가격 저장"
                  )}
                </Button>
              </div>
            </section>
          )}
        </>
      ) : null}
    </form>
  );
}

// ───────────────────────────── 칸 ─────────────────────────────

type FieldParts = {
  input: React.ComponentProps<"input"> & { id: string; value: string };
  hint: React.ReactNode;
  error: React.ReactNode;
};

function Loading({ text }: { text: string }) {
  return (
    <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
      <LoaderCircle aria-hidden className="size-4 animate-spin" />
      {text}
    </p>
  );
}

function WonField({ label, f, existing }: { label: string; f: FieldParts; existing?: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Label htmlFor={f.input.id}>{label}</Label>
      <div className="relative">
        <Input {...f.input} inputMode="numeric" autoComplete="off" className="pr-9 text-right tabular-nums" maxLength={14} />
        <span aria-hidden className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-sm text-muted-foreground">
          원
        </span>
      </div>
      {f.hint}
      {f.error}
      {existing ? (
        <Link href={`/admin/prices/${existing}`} className="text-sm font-medium underline underline-offset-4">
          이미 있는 기록 보기
        </Link>
      ) : null}
    </div>
  );
}

function NumberField({ label, f, max }: { label: string; f: FieldParts; max: number }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Label htmlFor={f.input.id}>{label}</Label>
      <Input {...f.input} inputMode="numeric" autoComplete="off" maxLength={String(max).length} className="w-full sm:w-32" />
      {f.hint}
      {f.error}
    </div>
  );
}

function TextField({ label, f, maxLength }: { label: string; f: FieldParts; maxLength: number }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Label htmlFor={f.input.id}>{label}</Label>
      <Input {...f.input} autoComplete="off" maxLength={maxLength} />
      {f.hint}
      {f.error}
    </div>
  );
}

function DateField({ label, f }: { label: string; f: FieldParts }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Label htmlFor={f.input.id}>{label}</Label>
      <Input type="date" {...f.input} />
      {f.error}
    </div>
  );
}

/** 상품 규격: 규격 있는 상품은 읽기 전용(서버가 복사), 규격 없는 신선 상품은 용량·단위·입수 입력. */
function SpecBlock({
  product,
  needsQuantity,
  field,
  pending,
}: {
  product: Product;
  needsQuantity: boolean;
  field: (name: Field, hint?: string) => FieldParts & { input: { id: string } };
  pending: boolean;
}) {
  if (!needsQuantity) {
    return (
      <p className="text-sm">
        <span className="text-muted-foreground">규격: </span>
        <span className="font-medium">{formatSpec(product) ?? "확인 불가"}</span>
        <span className="block text-xs text-muted-foreground">상품 규격을 그대로 써요. 다른 규격이면 다른 상품으로 등록해 주세요.</span>
      </p>
    );
  }
  const quantity = field("quantity", "이번에 본 용량. 예: 453.5");
  const unit = field("quantity_unit");
  const pack = field("pack_count");
  return (
    <div className="flex flex-col gap-2">
      <p className="text-sm text-muted-foreground">규격이 정해지지 않은 신선 상품이에요. 이번 가격의 용량을 적어 주세요.</p>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        <div className="col-span-2 flex min-w-0 flex-col gap-1.5 sm:col-span-1">
          <Label htmlFor={quantity.input.id}>용량</Label>
          <Input {...quantity.input} inputMode="decimal" autoComplete="off" maxLength={13} />
          {quantity.hint}
          {quantity.error}
        </div>
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor={unit.input.id}>단위</Label>
          <NativeSelect {...(unit.input as React.ComponentProps<"select">)} disabled={pending}>
            <option value="">선택</option>
            {unitsFor("FRESH").map((entry) => (
              <option key={entry} value={entry}>
                {QUANTITY_UNIT_LABELS[entry]}
              </option>
            ))}
          </NativeSelect>
          {unit.error}
        </div>
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor={pack.input.id}>입수</Label>
          <Input {...pack.input} inputMode="numeric" autoComplete="off" maxLength={String(PACK_MAX).length} />
          {pack.error}
        </div>
      </div>
    </div>
  );
}
