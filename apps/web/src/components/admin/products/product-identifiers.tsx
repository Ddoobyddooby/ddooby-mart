"use client";

import { useEffect, useId, useRef, useState, useTransition } from "react";
import Link from "next/link";
import { LoaderCircle, Plus, X } from "lucide-react";

import { addAliasAction, addBarcodeAction, removeAliasAction, removeBarcodeAction } from "@/app/admin/product-actions";
import { ConfirmBox } from "@/components/admin/products/confirm-box";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { LABEL_MAX, validateAlias, validateBarcode, type Alias, type Barcode } from "@/lib/admin/products";

/** 행이 빠진 뒤 포커스: 같은 자리(다음 행) → 이전 행 → 입력칸. */
function nextFocusId(ids: string[], removedId: string): string | null {
  const index = ids.indexOf(removedId);
  const rest = ids.filter((id) => id !== removedId);
  return rest[index] ?? rest[index - 1] ?? null;
}

// ───────────────────────────── 바코드 ─────────────────────────────

export function BarcodeSection({
  productId,
  barcodes,
  onChange,
}: {
  productId: string;
  barcodes: Barcode[];
  onChange: (barcodes: Barcode[], message: string) => void;
}) {
  const formId = useId();
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [conflictId, setConflictId] = useState<string | null>(null);
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [removeError, setRemoveError] = useState<string | null>(null);
  const [adding, startAdding] = useTransition();
  const [removing, startRemoving] = useTransition();
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const focusTarget = useRef<string | "input" | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const target = focusTarget.current;
    if (!target || adding || removing) return;
    focusTarget.current = null;
    if (target === "input") inputRef.current?.focus();
    else listRef.current?.querySelector<HTMLElement>(`[data-row-id="${target}"] [data-action="remove"]`)?.focus();
  }, [tick, barcodes, confirmId, adding, removing]);

  function focusLater(target: string | "input") {
    focusTarget.current = target;
    setTick((n) => n + 1);
  }

  function add(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (adding) return;
    setConflictId(null);
    const validated = validateBarcode(code);
    if (!validated.ok) {
      setError(validated.fieldErrors.code ?? null);
      return focusLater("input");
    }
    setError(null);
    startAdding(async () => {
      const result = await addBarcodeAction(productId, code);
      if (!result.ok) {
        setError(result.failure.fieldErrors.code ?? result.failure.formError);
        setConflictId(result.failure.conflictProductId ?? null);
        return focusLater("input");
      }
      onChange([...barcodes, result.value], `바코드를 추가했어요: ${result.value.rawCode}`);
      setCode("");
      focusLater("input");
    });
  }

  function remove(barcode: Barcode) {
    startRemoving(async () => {
      const result = await removeBarcodeAction(productId, barcode.id);
      // 이미 떼어 낸 바코드(404)도 목록에서 뺀다
      if (!result.ok && result.failure.kind !== "not_found") {
        setRemoveError(result.failure.formError ?? "처리하지 못했어요.");
        return;
      }
      const next = nextFocusId(barcodes.map((entry) => entry.id), barcode.id);
      onChange(
        barcodes.filter((entry) => entry.id !== barcode.id),
        result.ok ? `바코드를 떼어 냈어요: ${barcode.rawCode}` : (result.failure.formError ?? ""),
      );
      setConfirmId(null);
      setRemoveError(null);
      focusLater(next ?? "input");
    });
  }

  function cancelRemove(id: string) {
    setConfirmId(null);
    setRemoveError(null);
    focusLater(id);
  }

  const errorId = `${formId}-code-error`;

  return (
    <section aria-labelledby={`${formId}-title`} className="rounded-xl border bg-surface p-4 sm:p-6">
      <h2 id={`${formId}-title`} className="text-lg font-bold">
        바코드 <span className="text-sm font-normal text-muted-foreground">{barcodes.length}개</span>
      </h2>
      <p className="mt-1 text-xs text-muted-foreground">
        같은 상품에 여러 바코드를 붙일 수 있어요. 저울 라벨 등 매장 내 바코드는 등록할 수 없어요.
      </p>

      <form onSubmit={add} noValidate className="mt-4 flex flex-col gap-1.5">
        <Label htmlFor={`${formId}-code`}>바코드 숫자</Label>
        <div className="flex gap-2">
          <Input
            ref={inputRef}
            id={`${formId}-code`}
            name="code"
            value={code}
            onChange={(event) => {
              setCode(event.target.value);
              if (error) setError(null);
              setConflictId(null);
            }}
            inputMode="numeric"
            autoComplete="off"
            spellCheck={false}
            maxLength={40}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? `${formId}-code-hint ${errorId}` : `${formId}-code-hint`}
            disabled={adding}
            className="font-mono"
          />
          <Button type="submit" disabled={adding} aria-busy={adding} className="h-11">
            {adding ? <LoaderCircle aria-hidden className="animate-spin" /> : <Plus aria-hidden />}
            추가
          </Button>
        </div>
        <p id={`${formId}-code-hint`} className="text-xs text-muted-foreground">
          8·12·13·14자리. 공백·하이픈(-)은 넣어도 돼요. 예: 880-1234-567893
        </p>
        {error ? (
          <p id={errorId} className="text-sm font-medium text-red-700">
            {error}
            {conflictId ? (
              <>
                {" "}
                <Link href={`/admin/products/${conflictId}`} className="underline underline-offset-4">
                  연결된 상품 보기
                </Link>
              </>
            ) : null}
          </p>
        ) : null}
      </form>

      {barcodes.length === 0 ? (
        <p className="mt-4 text-sm text-muted-foreground">등록된 바코드가 없어요.</p>
      ) : (
        <ul ref={listRef} className="mt-4 flex flex-col divide-y rounded-lg border" aria-label="바코드 목록">
          {barcodes.map((barcode) => (
            <li key={barcode.id} data-row-id={barcode.id} className="p-3">
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <p id={`${barcode.id}-code`} className="font-mono font-semibold break-all">
                    {barcode.rawCode}
                  </p>
                  {barcode.gtin !== barcode.rawCode ? <p className="font-mono text-xs break-all text-muted-foreground">GTIN-14 {barcode.gtin}</p> : null}
                </div>
                {confirmId !== barcode.id ? (
                  <Button type="button" variant="outline" size="sm" data-action="remove" aria-describedby={`${barcode.id}-code`} onClick={() => setConfirmId(barcode.id)}>
                    떼어 내기
                  </Button>
                ) : null}
              </div>
              {confirmId === barcode.id ? (
                <ConfirmBox
                  title={`이 바코드를 떼어 낼까요? ${barcode.rawCode}`}
                  description="이 바코드로는 상품을 찾을 수 없게 돼요. 잘못 붙인 바코드라면 떼어 내고 맞는 상품에 다시 붙여 주세요. 가격 기록은 그대로 남아요."
                  confirmLabel="떼어 내기"
                  pending={removing}
                  error={removeError}
                  onConfirm={() => remove(barcode)}
                  onCancel={() => cancelRemove(barcode.id)}
                />
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

// ───────────────────────────── 별칭 ─────────────────────────────

export function AliasSection({
  productId,
  productName,
  aliases,
  onChange,
}: {
  productId: string;
  productName: string;
  aliases: Alias[];
  onChange: (aliases: Alias[], message: string) => void;
}) {
  const formId = useId();
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [removeError, setRemoveError] = useState<string | null>(null);
  const [adding, startAdding] = useTransition();
  const [removing, startRemoving] = useTransition();
  const [removingId, setRemovingId] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const focusTarget = useRef<string | "input" | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const target = focusTarget.current;
    if (!target || adding || removing) return;
    focusTarget.current = null;
    if (target === "input") inputRef.current?.focus();
    else listRef.current?.querySelector<HTMLElement>(`[data-row-id="${target}"] [data-action="remove"]`)?.focus();
  }, [tick, aliases, adding, removing]);

  function focusLater(target: string | "input") {
    focusTarget.current = target;
    setTick((n) => n + 1);
  }

  function add(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (adding) return;
    const validated = validateAlias(value, productName);
    if (!validated.ok) {
      setError(validated.fieldErrors.alias ?? null);
      return focusLater("input");
    }
    setError(null);
    startAdding(async () => {
      const result = await addAliasAction(productId, value, productName);
      if (!result.ok) {
        setError(result.failure.fieldErrors.alias ?? result.failure.formError);
        return focusLater("input");
      }
      onChange([...aliases, result.value], `별칭을 추가했어요: ‘${result.value.alias}’`);
      setValue("");
      focusLater("input");
    });
  }

  function remove(alias: Alias) {
    setRemovingId(alias.id);
    setRemoveError(null);
    startRemoving(async () => {
      const result = await removeAliasAction(productId, alias.id);
      setRemovingId(null);
      if (!result.ok && result.failure.kind !== "not_found") {
        setRemoveError(result.failure.formError ?? "처리하지 못했어요.");
        return focusLater(alias.id);
      }
      const next = nextFocusId(aliases.map((entry) => entry.id), alias.id);
      onChange(
        aliases.filter((entry) => entry.id !== alias.id),
        result.ok ? `별칭을 삭제했어요: ‘${alias.alias}’` : (result.failure.formError ?? ""),
      );
      focusLater(next ?? "input");
    });
  }

  return (
    <section aria-labelledby={`${formId}-title`} className="rounded-xl border bg-surface p-4 sm:p-6">
      <h2 id={`${formId}-title`} className="text-lg font-bold">
        별칭 <span className="text-sm font-normal text-muted-foreground">{aliases.length}개</span>
      </h2>
      <p className="mt-1 text-xs text-muted-foreground">다른 이름으로 찾을 수 있게 해요. 예: 신라면 → 辛라면, 농심 라면</p>

      <form onSubmit={add} noValidate className="mt-4 flex flex-col gap-1.5">
        <Label htmlFor={`${formId}-alias`}>새 별칭</Label>
        <div className="flex gap-2">
          <Input
            ref={inputRef}
            id={`${formId}-alias`}
            name="alias"
            value={value}
            onChange={(event) => {
              setValue(event.target.value);
              if (error) setError(null);
            }}
            autoComplete="off"
            maxLength={LABEL_MAX + 50}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? `${formId}-alias-error` : undefined}
            disabled={adding}
          />
          <Button type="submit" disabled={adding} aria-busy={adding} className="h-11">
            {adding ? <LoaderCircle aria-hidden className="animate-spin" /> : <Plus aria-hidden />}
            추가
          </Button>
        </div>
        {error ? (
          <p id={`${formId}-alias-error`} className="text-sm font-medium text-red-700">
            {error}
          </p>
        ) : null}
      </form>

      {removeError ? (
        <p role="alert" className="mt-3 text-sm font-medium text-red-700">
          {removeError}
        </p>
      ) : null}

      {aliases.length === 0 ? (
        <p className="mt-4 text-sm text-muted-foreground">등록된 별칭이 없어요.</p>
      ) : (
        <ul ref={listRef} className="mt-4 flex flex-wrap gap-2" aria-label="별칭 목록">
          {aliases.map((alias) => (
            <li key={alias.id} data-row-id={alias.id} className="flex max-w-full items-center gap-1 rounded-full border bg-muted py-1 pr-1 pl-3 text-sm">
              <span id={`${alias.id}-alias`} className="min-w-0 [overflow-wrap:anywhere]">
                {alias.alias}
              </span>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                data-action="remove"
                className="size-8 rounded-full p-0"
                aria-label={`별칭 ‘${alias.alias}’ 삭제`}
                onClick={() => remove(alias)}
                disabled={removing}
              >
                {removingId === alias.id ? <LoaderCircle aria-hidden className="animate-spin" /> : <X aria-hidden />}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
