"use client";

import { useState, useTransition } from "react";
import Link from "next/link";
import { LoaderCircle } from "lucide-react";

import { loadMoreProductsAction } from "@/app/admin/product-actions";
import { StatusBadge } from "@/components/admin/catalog/status-badge";
import { Button } from "@/components/ui/button";
import type { ActiveFilter, Page } from "@/lib/admin/catalog";
import { mergeById } from "@/lib/admin/list-state";
import { PRODUCT_TYPE_LABELS, formatSpec, type Product } from "@/lib/admin/products";
import { cn } from "@/lib/utils";

type Options = { filter: ActiveFilter; categoryId?: string; groupId?: string; q?: string };

/** 상품 목록 + '더 보기'. 변경은 상세 화면에서 하므로 목록은 읽기만 한다(같은 ID는 새로 받은 값으로 한 행). */
export function ProductList({ initialPage, options, filtered }: { initialPage: Page<Product>; options: Options; filtered: boolean }) {
  const [items, setItems] = useState(initialPage.items);
  const [cursor, setCursor] = useState(initialPage.nextCursor);
  const [error, setError] = useState<string | null>(null);
  const [loading, startLoading] = useTransition();

  function loadMore() {
    if (!cursor) return;
    setError(null);
    startLoading(async () => {
      const result = await loadMoreProductsAction(options, cursor);
      if (!result.ok) return setError(result.message);
      setItems((current) => mergeById(current, result.page.items));
      setCursor(result.page.nextCursor);
    });
  }

  if (items.length === 0) {
    return (
      <p className="rounded-xl border border-dashed bg-surface px-4 py-10 text-center text-sm text-muted-foreground">
        {filtered ? "조건에 맞는 상품이 없어요." : options.filter === "inactive" ? "비활성 상품이 없어요." : "등록된 상품이 없어요."}
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <ul className="flex flex-col gap-3" aria-label="상품 목록">
        {items.map((product) => (
          <li key={product.id} className="rounded-xl border bg-surface p-4">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="min-w-0 font-bold [overflow-wrap:anywhere]">
                <Link href={`/admin/products/${product.id}`} className={cn("underline-offset-4 hover:underline", !product.active && "text-muted-foreground")}>
                  {product.name}
                </Link>
              </h2>
              <StatusBadge active={product.active} />
            </div>
            <ProductSummary product={product} />
          </li>
        ))}
      </ul>

      {cursor ? (
        <div className="flex flex-col items-center gap-2">
          <Button type="button" variant="outline" onClick={loadMore} disabled={loading} aria-busy={loading}>
            {loading ? (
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
      {error ? (
        <p role="alert" className="text-center text-sm font-medium text-red-700">
          {error}
        </p>
      ) : null}
    </div>
  );
}

export function ProductSummary({ product }: { product: Product }) {
  const rows: [string, string][] = [
    ["상품군", product.groupName],
    ["규격", formatSpec(product) ?? "확인 불가"],
    ["유형", PRODUCT_TYPE_LABELS[product.productType]],
  ];
  if (product.brand) rows.push(["브랜드", product.brand]);
  if (product.origin) rows.push(["원산지", product.origin]);
  return (
    <dl className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted-foreground">
      {rows.map(([label, value]) => (
        <div key={label} className="flex min-w-0 gap-1">
          <dt className="shrink-0">{label}</dt>
          <dd className="min-w-0 font-medium text-foreground [overflow-wrap:anywhere]">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
