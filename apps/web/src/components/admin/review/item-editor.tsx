"use client";

import { useId, useState } from "react";
import { CircleHelp, Globe, LoaderCircle, Plus, RotateCcw, Search, TriangleAlert } from "lucide-react";

import { ProductSearch } from "@/components/admin/review/product-search";
import { Badge, DecisionBadge, SpecBadge } from "@/components/admin/review/review-badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { PRICE_TYPES, PRICE_TYPE_LABELS } from "@/lib/admin/prices";
import { QUANTITY_UNITS, QUANTITY_UNIT_LABELS } from "@/lib/admin/products";
import {
  BARCODE_EXCLUDED_LABELS,
  FIELD_LABELS,
  HOLD_REASON_LABELS,
  SIGNAL_LABELS,
  approvalBlockers,
  canPublish,
  draftText,
  errorText,
  fieldApplies,
  fieldChanged,
  fieldText,
  isDirty,
  isOpen,
  preselectedId,
  productSpec,
  refOfCandidate,
  type Draft,
  type FieldMessages,
  type ItemField,
  type ItemMatch,
  type MatchCandidate,
  type ProductRef,
  type ReviewItem,
} from "@/lib/admin/review";
import type { ItemAction } from "@/lib/admin/review-client";
import { cn } from "@/lib/utils";

const LAYOUT: { field: ItemField; span: string }[] = [
  { field: "product_name", span: "col-span-6 sm:col-span-4" },
  { field: "brand", span: "col-span-6 sm:col-span-2" },
  { field: "quantity", span: "col-span-2" },
  { field: "quantity_unit", span: "col-span-2" },
  { field: "pack_count", span: "col-span-2" },
  { field: "barcode", span: "col-span-6 sm:col-span-2" },
  { field: "price_type", span: "col-span-6 sm:col-span-2" },
  { field: "sale_price", span: "col-span-3 sm:col-span-2" },
  { field: "regular_price", span: "col-span-3 sm:col-span-2" },
  { field: "buy_count", span: "col-span-2" },
  { field: "free_count", span: "col-span-2" },
  { field: "bundle_quantity", span: "col-span-2" },
  { field: "condition_description", span: "col-span-6 sm:col-span-4" },
];
const DECIMAL_FIELDS: readonly ItemField[] = ["quantity"];
const NUMBER_FIELDS: readonly ItemField[] = ["pack_count", "sale_price", "regular_price", "buy_count", "free_count", "bundle_quantity", "barcode"];

function savedText(item: ReviewItem, field: ItemField): string {
  if (field === "price_type" && item.price_type) return PRICE_TYPE_LABELS[item.price_type];
  return fieldText(item, field).trim() || "없음";
}

/** 펼친 행: 추출값 수정 + 매칭 추천 + 품목 동작. 승인·반려한 품목은 읽기만 하고 되돌린 뒤 고친다. 공개한 품목은 가격 기록에서 고친다. */
export function ItemEditor({
  item,
  match,
  draft,
  fieldErrors,
  readOnly,
  busy,
  onDraft,
  onApply,
  onDiscard,
  onAction,
  onPublish,
}: {
  item: ReviewItem;
  match: ItemMatch | undefined;
  draft: Draft;
  fieldErrors: FieldMessages;
  /** 수집이 검수 대기가 아님(반려·완료) */
  readOnly: boolean;
  busy: boolean;
  onDraft: (draft: Draft) => void;
  onApply: () => void;
  onDiscard: () => void;
  onAction: (action: ItemAction) => void;
  /** 이 품목만 공개(확인 화면을 연다) */
  onPublish: () => void;
}) {
  const id = useId();
  const [searching, setSearching] = useState(false);
  const locked = readOnly || !isOpen(item);
  const priceType = draftText(item, draft, "price_type");
  const dirty = isDirty(item, draft);
  const problems = approvalBlockers(item, match);
  // 바코드 오류는 승인을 막지 않지만 함께 알린다
  const warnings = [...problems, ...item.review_errors.filter((error) => !problems.some((other) => other.field === error.field && other.type === error.type))];

  const setValue = (field: ItemField, value: string) => {
    const values = { ...draft.values, [field]: value };
    // 유형을 바꾸면 그 유형에 쓰지 않는 칸을 비운다(남으면 not_allowed 오류가 된다)
    if (field === "price_type") for (const { field: other } of LAYOUT) if (!fieldApplies(other, value) && draftText(item, draft, other)) values[other] = "";
    onDraft({ ...draft, values });
  };
  const toggleConfirmed = (field: ItemField) =>
    onDraft({ ...draft, confirmed: draft.confirmed.includes(field) ? draft.confirmed.filter((name) => name !== field) : [...draft.confirmed, field] });

  const field = ({ field: name, span }: (typeof LAYOUT)[number]) => {
    const inputId = `${id}-${name}`;
    const value = draftText(item, draft, name);
    const uncertain = item.uncertain_fields.includes(name);
    const problem = fieldErrors[name];
    const changed = fieldChanged(item, draft, name);
    const wrong = Boolean(problem) || warnings.some((error) => error.field === name);
    const shared = {
      id: inputId,
      value,
      disabled: locked || busy || (!fieldApplies(name, priceType) && value === ""),
      "aria-invalid": wrong || undefined,
      "aria-describedby": [problem ? `${inputId}-error` : "", changed ? `${inputId}-saved` : "", uncertain ? `${inputId}-uncertain` : ""].filter(Boolean).join(" ") || undefined,
      className: cn("h-9 px-2 text-sm", uncertain && "border-dashed border-amber-700", wrong && "bg-red-50"),
      onChange: (event: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setValue(name, event.target.value),
    };
    return (
      <div key={name} className={cn("flex min-w-0 flex-col gap-1", span)}>
        <label htmlFor={inputId} className="text-xs font-medium text-muted-foreground">
          {FIELD_LABELS[name]}
          {uncertain ? <span aria-hidden> ?</span> : null}
        </label>
        {name === "price_type" || name === "quantity_unit" ? (
          <NativeSelect {...shared}>
            <option value="">없음</option>
            {(name === "price_type" ? PRICE_TYPES.map((type) => [type, PRICE_TYPE_LABELS[type]]) : QUANTITY_UNITS.map((unit) => [unit, QUANTITY_UNIT_LABELS[unit]])).map(([option, label]) => (
              <option key={option} value={option}>
                {label}
              </option>
            ))}
            {/* 모델이 적은 알 수 없는 단위도 그대로 보여 준다 */}
            {name === "quantity_unit" && value && !(QUANTITY_UNITS as readonly string[]).includes(value) ? <option value={value}>{value}(알 수 없음)</option> : null}
          </NativeSelect>
        ) : (
          <Input {...shared} type="text" autoComplete="off" inputMode={DECIMAL_FIELDS.includes(name) ? "decimal" : NUMBER_FIELDS.includes(name) ? "numeric" : undefined} />
        )}
        {/* 다른 관리자가 먼저 고쳤을 때(409) 비교할 수 있게 지금 저장된 값을 함께 보인다 */}
        {changed ? (
          <span id={`${inputId}-saved`} className="text-xs text-muted-foreground [overflow-wrap:anywhere]">
            저장된 값: {savedText(item, name)}
          </span>
        ) : null}
        {uncertain ? (
          <span id={`${inputId}-uncertain`} className="text-xs text-amber-900">
            {locked ? (
              "AI가 확신하지 못한 값"
            ) : (
              <label className="inline-flex items-center gap-1">
                <input type="checkbox" className="accent-primary" disabled={busy} checked={draft.confirmed.includes(name) || changed} onChange={() => toggleConfirmed(name)} />
                AI 불확실 · 확인함
              </label>
            )}
          </span>
        ) : null}
        {problem ? (
          <span id={`${inputId}-error`} className="text-xs font-medium text-red-700">
            {problem}
          </span>
        ) : null}
      </div>
    );
  };

  return (
    <form
      aria-label={`${item.item_no}번 품목 수정`}
      className="flex flex-col gap-4 p-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (!locked && !busy && dirty) onApply();
      }}
    >
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-bold">추출값 {locked ? "" : "수정"}</h3>
          <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
            <CircleHelp aria-hidden className="size-4" />
            점선과 ?는 AI가 확신하지 못한 값
          </span>
        </div>
        <div className="grid grid-cols-6 gap-2 sm:grid-cols-12">{LAYOUT.map(field)}</div>
        {warnings.length > 0 && isOpen(item) ? (
          <ul className="flex flex-col gap-1 text-sm font-medium text-red-700">
            {warnings.map((error) => (
              <li key={`${error.field}-${error.type}`} className="flex items-start gap-2">
                <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
                {errorText(error)}
              </li>
            ))}
          </ul>
        ) : null}
      </div>

      <ProductChoice item={item} match={match} draft={draft} locked={locked} busy={busy} onPick={(product) => onDraft({ ...draft, product: product ?? (item.matched_product ? null : undefined) })} />
      {fieldErrors.matched_product_id ? (
        <p role="alert" className="text-sm font-medium text-red-700">
          {fieldErrors.matched_product_id}
        </p>
      ) : null}
      {searching && !locked ? (
        <ProductSearch
          initialQuery={draftText(item, draft, "product_name")}
          onPick={(product) => {
            onDraft({ ...draft, product });
            setSearching(false);
          }}
        />
      ) : null}

      {item.price_id ? (
        <p className="text-sm">
          공개한 품목이에요. 고치려면{" "}
          <a href={`/admin/prices/${item.price_id}`} target="_blank" rel="noopener" className="font-semibold text-primary underline underline-offset-4">
            가격 기록<span className="sr-only">(새 탭)</span>
          </a>
          에서 정정하거나 철회해 주세요.
        </p>
      ) : readOnly ? null : locked ? (
        <div className="flex flex-wrap justify-end gap-2">
          <Button type="button" variant="outline" size="sm" className="h-9" disabled={busy} onClick={() => onAction("reopen")}>
            <RotateCcw aria-hidden />
            검수 대기로 되돌리기
          </Button>
          {canPublish(item) ? (
            <Button type="button" size="sm" className="h-9" disabled={busy} onClick={onPublish}>
              <Globe aria-hidden />이 품목 공개
            </Button>
          ) : null}
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" size="sm" className="h-9" aria-expanded={searching} disabled={busy} onClick={() => setSearching(!searching)}>
              <Search aria-hidden />
              상품 검색
            </Button>
            {/* 새 탭: 고치던 값과 선택을 잃지 않는다. 등록한 뒤 여기서 검색해 고른다 */}
            <Button asChild variant="outline" size="sm" className="h-9">
              <a href="/admin/products/new" target="_blank" rel="noopener">
                <Plus aria-hidden />새 상품 등록<span className="sr-only">(새 탭)</span>
              </a>
            </Button>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" size="sm" className="h-9" disabled={busy} onClick={() => onAction(item.status === "HELD" ? "reopen" : "hold")}>
              {item.status === "HELD" ? "보류 풀기" : "보류"}
            </Button>
            <Button type="button" variant="outline" size="sm" className="h-9 text-red-700" disabled={busy} onClick={() => onAction("reject")}>
              반려
            </Button>
            {dirty ? (
              <Button type="button" variant="ghost" size="sm" className="h-9" disabled={busy} onClick={onDiscard}>
                수정 버리기
              </Button>
            ) : null}
            <Button type="submit" size="sm" className="h-9" disabled={busy || !dirty}>
              {busy ? <LoaderCircle aria-hidden className="animate-spin" /> : null}
              수정 적용
            </Button>
          </div>
        </div>
      )}
    </form>
  );
}

type Choice = { product: ProductRef; candidate: MatchCandidate | null };

function ProductChoice({ item, match, draft, locked, busy, onPick }: { item: ReviewItem; match: ItemMatch | undefined; draft: Draft; locked: boolean; busy: boolean; onPick: (product: ProductRef | null) => void }) {
  const name = useId();
  const confirmed = item.matched_product;
  const picked = draft.product === undefined ? confirmed : draft.product;
  const preselected = draft.product === undefined ? preselectedId(item, match) : null;
  const choices: Choice[] = (match?.candidates ?? []).map((candidate) => ({ product: refOfCandidate(candidate), candidate }));
  // 검색으로 고른 상품·이미 확정한 상품은 추천에 없을 수 있다
  for (const extra of [confirmed, draft.product]) if (extra && !choices.some(({ product }) => product.id === extra.id)) choices.unshift({ product: extra, candidate: null });
  const selectedId = picked?.id ?? preselected;

  return (
    <fieldset disabled={locked || busy} className="flex flex-col gap-1 border-t pt-3">
      <legend className="sr-only">확정할 상품</legend>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h3 className="font-bold">매칭 추천</h3>
        {match ? <DecisionBadge decision={match.decision} /> : <span className="text-sm text-muted-foreground">추천 없음</span>}
        {match?.hold_reasons.map((reason) => (
          <span key={reason} className="text-sm">
            {HOLD_REASON_LABELS[reason]}
          </span>
        ))}
        {match?.barcode_excluded ? <span className="ml-auto text-xs text-muted-foreground">{BARCODE_EXCLUDED_LABELS[match.barcode_excluded]}</span> : null}
      </div>
      {preselected && !locked ? <p className="text-sm text-muted-foreground">승인하면 미리 선택한 상품으로 확정돼요.</p> : null}
      {choices.length === 0 ? <p className="py-2 text-sm text-muted-foreground">추천할 상품이 없어요. 상품을 검색하거나 새로 등록해 주세요.</p> : null}
      <ul className="flex max-h-60 flex-col overflow-y-auto">
        {choices.map(({ product, candidate }) => (
          <li key={product.id} className="border-b last:border-b-0">
            <label className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm">
              {/* 비활성 상품은 서버가 거부한다(422 inactive) */}
              <input type="radio" name={name} className="size-4 accent-primary" checked={product.id === selectedId} disabled={!product.active} onChange={() => onPick(product)} />
              <span className="[overflow-wrap:anywhere]">{product.name}</span>
              <span className="text-muted-foreground">{[product.brand, productSpec(product)].filter(Boolean).join(" · ")}</span>
              {product.id === confirmed?.id ? <span className="text-xs font-semibold text-primary">확정한 상품</span> : null}
              {product.active ? null : (
                <Badge tone="muted" icon={TriangleAlert}>
                  비활성
                </Badge>
              )}
              {candidate ? (
                <span className="ml-auto flex flex-wrap items-center gap-2">
                  <span className="text-xs text-muted-foreground">{candidate.signals.map((signal) => SIGNAL_LABELS[signal]).join(" · ")}</span>
                  <SpecBadge spec={candidate.spec} />
                </span>
              ) : null}
            </label>
          </li>
        ))}
      </ul>
      {picked && !locked ? (
        <Button type="button" variant="ghost" size="sm" className="self-start" onClick={() => onPick(null)}>
          상품 확정 풀기
        </Button>
      ) : null}
    </fieldset>
  );
}
