"use client";

import { useEffect, useState } from "react";
import { CategoryArt, tileColor } from "@/components/icons";
import { cn } from "@/lib/utils";
import { findRecent, type RecentProduct } from "@/lib/consumer/recent";

/** 이 기기에서 누른 상품의 이름·규격. 가격은 저장하지 않으므로 보여 주지 않는다. */
export function OpenedProduct({ productId }: { productId: string }) {
  // undefined: 읽는 중, null: 이 기기에 기록이 없거나 읽을 수 없음
  const [product, setProduct] = useState<RecentProduct | null | undefined>(undefined);
  useEffect(() => {
    let current = true;
    void findRecent(productId).then((r) => current && setProduct(r.ok ? r.value : null));
    return () => {
      current = false;
    };
  }, [productId]);

  return (
    <section aria-labelledby="page-title" className="mx-auto w-full max-w-[640px] px-5 py-8">
      <div className="flex items-center gap-3">
        {product ? (
          <span className={cn("grid size-14 shrink-0 place-items-center rounded-[14px]", tileColor(product.category_code))}>
            <CategoryArt code={product.category_code} className="size-11" />
          </span>
        ) : null}
        <div className="min-w-0 [overflow-wrap:anywhere]">
          <h1 id="page-title" className="text-xl font-bold">
            {product?.name ?? "상품"}
          </h1>
          {product ? <p className="text-sm text-muted-foreground">{product.spec}</p> : null}
        </div>
      </div>
      <p role="status" className="mt-6 rounded-lg border border-dashed px-4 py-10 text-center text-sm text-muted-foreground">
        {product === undefined ? "불러오는 중이에요." : "상품별 가격 비교는 준비 중이에요."}
      </p>
    </section>
  );
}
