"use client";

import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { PageShell } from "@/components/layout/page-shell";
import { CheckForm } from "@/features/price-check/check-form";
import { CheckHeader } from "@/features/price-check/check-header";
import { CheckResult } from "@/features/price-check/check-result";
import { MEASURES, readDraft, type CheckDraft } from "@/lib/consumer/price-check";
import { RESULT_STEP, STEP_PARAM, backToInput, openResult, recallDraft } from "@/lib/consumer/price-check-place";
import type { Product } from "@/lib/consumer/product";
import type { Region } from "@/lib/consumer/region";

/** 상품 하나의 가격 체크. 입력과 결과는 방문 기록 두 칸이고, 입력한 값은 메모리에만 있다. */
export function CheckScreen({ product, region }: { product: Product; region: Region }) {
  const measure = product.quantity === null && product.basis ? MEASURES[product.basis.base_unit] : null;
  // 상품 상세에 다녀와도 결과가 이어진다. 서버 렌더와 새로 고침한 화면에는 값이 없다
  const [draft, setDraft] = useState<CheckDraft | null>(() => (typeof window === "undefined" ? null : recallDraft(product.id)));
  const step = useSearchParams().get(STEP_PARAM);
  const showResult = step === RESULT_STEP && draft !== null;

  /** 가격 수정을 눌러 돌아왔을 때만 입력칸에 초점을 둔다 */
  const editing = useRef(false);
  useEffect(() => {
    editing.current = false;
  }, [showResult]);
  const edit = () => {
    if (editing.current) return; // 연타하면 입력 화면보다 더 뒤로 간다
    editing.current = true;
    backToInput(product.id, region.code);
  };

  return (
    <PageShell region={{ kind: "ok", region }} header={<CheckHeader region={{ kind: "ok", region }} onEdit={showResult ? edit : undefined} />}>
      {showResult ? (
        <CheckResult product={product} regionCode={region.code} draft={draft} measure={measure} onEdit={edit} />
      ) : (
        <CheckForm
          product={product}
          measure={measure}
          initial={draft}
          focusOnOpen={() => editing.current}
          onSubmit={(next) => {
            if ("errors" in readDraft(next, measure)) return;
            setDraft(next);
            openResult(product.id, region.code, next);
            window.scrollTo(0, 0);
          }}
        />
      )}
    </PageShell>
  );
}
