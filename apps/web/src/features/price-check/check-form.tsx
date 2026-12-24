"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { useKeyboardRoom } from "@/features/price-check/use-keyboard-room";
import { ProductHead } from "@/features/product/product-head";
import { UNIT_LABELS } from "@/lib/consumer/offer-text";
import { MEASURES, amountText, caretAfter, cleanAmount, readDraft, type CheckDraft, type CheckErrors, type CheckUnit } from "@/lib/consumer/price-check";
import type { Product } from "@/lib/consumer/product";
import { valueText } from "@/lib/consumer/product-prices";
import { cn } from "@/lib/utils";

type Measure = (typeof MEASURES)[keyof typeof MEASURES];

const FIELD = "mt-1.5 flex items-baseline gap-2 border-b-2 border-primary has-[input:focus]:outline-3 has-[input:focus]:outline-offset-1 has-[input:focus]:outline-ring";
const INPUT =
  "h-12 w-full min-w-0 scroll-mt-10 bg-transparent text-right text-[34px] font-extrabold tracking-tight tabular-nums outline-none placeholder:text-xl placeholder:font-medium placeholder:tracking-normal placeholder:text-muted-foreground focus-visible:outline-none";

/** 가격표 금액 입력. 규격 없는 상품은 양도 함께 받는다. */
export function CheckForm({
  product,
  measure,
  initial,
  focusOnOpen,
  onSubmit,
}: {
  product: Product;
  measure: Measure | null;
  initial: CheckDraft | null;
  focusOnOpen: () => boolean;
  onSubmit: (draft: CheckDraft) => void;
}) {
  const [amount, setAmount] = useState(initial?.amount ?? "");
  const [quantity, setQuantity] = useState(initial?.quantity ?? "");
  const [unit, setUnit] = useState<CheckUnit>(initial?.unit ?? measure?.units[0] ?? "ea");
  const [errors, setErrors] = useState<CheckErrors>({});
  const amountRef = useRef<HTMLInputElement>(null);
  const quantityRef = useRef<HTMLInputElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const shown = amountText(amount);

  const reveal = useKeyboardRoom(buttonRef);
  useEffect(() => reveal(), [errors, reveal]);

  useEffect(() => {
    if (focusOnOpen()) amountRef.current?.focus();
    // 처음 열릴 때만
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /** 쉼표를 다시 찍어도 고치던 자리에 커서를 둔다 */
  const caret = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (caret.current === null) return;
    const at = caretAfter(shown, caret.current);
    caret.current = null;
    amountRef.current?.setSelectionRange(at, at);
  });

  function submit(event: React.FormEvent) {
    event.preventDefault();
    const draft = { amount, quantity: quantity.trim(), unit };
    const result = readDraft(draft, measure);
    if ("input" in result) return onSubmit(draft);
    setErrors(result.errors);
    (result.errors.amount ? amountRef : quantityRef).current?.focus();
  }

  const per = product.basis && valueText("1.00", product.basis)?.split("당 ")[0];
  return (
    <div className="mx-auto w-full max-w-[520px] px-5 pt-5">
      <ProductHead product={product} />
      <form noValidate onSubmit={submit} className="mt-4 border-t pt-3.5">
        <label htmlFor="check-amount" className="text-base font-bold">
          가격표 금액
        </label>
        <div className={cn(FIELD, errors.amount && "border-red-700")}>
          <input
            ref={amountRef}
            id="check-amount"
            type="text"
            inputMode="numeric"
            enterKeyHint={measure ? "next" : "go"}
            autoComplete="off"
            placeholder="금액 입력"
            value={shown}
            onChange={(event) => {
              const { value, selectionStart } = event.target;
              const next = cleanAmount(value);
              // 지우고 남은 글자 기준으로 커서 앞 글자 수를 센다
              caret.current = Math.max(0, next.length - cleanAmountLength(value.slice(selectionStart ?? value.length)));
              setAmount(next);
              setErrors((before) => ({ ...before, amount: undefined }));
            }}
            aria-invalid={errors.amount ? true : undefined}
            aria-describedby="check-amount-note"
            className={INPUT}
          />
          <span aria-hidden="true" className="text-[22px] font-bold">
            원
          </span>
        </div>
        <FieldNote id="check-amount-note" error={errors.amount} />

        {measure ? (
          <>
            <label htmlFor="check-quantity" className="mt-3 block text-base font-bold">
              {measure.label}
            </label>
            <div className="flex items-end gap-2.5">
              <div className={cn(FIELD, "min-w-0 flex-1", errors.quantity && "border-red-700")}>
                <input
                  ref={quantityRef}
                  id="check-quantity"
                  type="text"
                  inputMode="decimal"
                  enterKeyHint="go"
                  autoComplete="off"
                  placeholder={measure.units.length > 1 ? "예: 1.5" : "예: 3"}
                  value={quantity}
                  onChange={(event) => {
                    setQuantity(event.target.value);
                    setErrors((before) => ({ ...before, quantity: undefined }));
                  }}
                  aria-invalid={errors.quantity ? true : undefined}
                  aria-describedby="check-quantity-note"
                  className={INPUT}
                />
              </div>
              {measure.units.length > 1 ? (
                <select
                  aria-label={`${measure.label} 단위`}
                  value={unit}
                  onChange={(event) => setUnit(event.target.value as CheckUnit)}
                  className="select-chevron h-12 w-[92px] shrink-0 rounded-lg border border-[#a5beb3] bg-surface pr-8 pl-4 text-[17px] font-bold text-primary"
                >
                  {measure.units.map((value) => (
                    <option key={value} value={value}>
                      {UNIT_LABELS[value]}
                    </option>
                  ))}
                </select>
              ) : (
                <span className="pb-2 text-[22px] font-bold">{UNIT_LABELS[measure.units[0]]}</span>
              )}
            </div>
            <FieldNote id="check-quantity-note" error={errors.quantity} />
          </>
        ) : null}

        <Button ref={buttonRef} type="submit" className="mt-4 h-13 w-full text-[17px]">
          가격 비교하기
        </Button>
        {/* 자판이 올라와도 입력칸과 버튼이 함께 보이게 안내는 버튼 아래에 둔다 */}
        <p className="mt-2.5 text-center text-[13px] text-muted-foreground">
          {measure && per ? `${per}당 가격으로 비교해요. ` : ""}입력한 가격은 저장하지 않아요.
        </p>
      </form>
    </div>
  );
}

const cleanAmountLength = (text: string) => text.normalize("NFKC").replace(/[,\s원]/g, "").length;

function FieldNote({ id, error }: { id: string; error?: string }) {
  return (
    <p id={id} aria-live="polite" className="text-sm font-semibold text-red-700 not-empty:mt-1.5">
      {error ?? ""}
    </p>
  );
}
