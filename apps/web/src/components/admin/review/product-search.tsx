"use client";

import { useState, useTransition } from "react";
import { LoaderCircle, Search } from "lucide-react";

import { searchProductsAction } from "@/app/admin/product-actions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { productSpec, refOfProduct, type ProductRef } from "@/lib/admin/review";

/** 활성 상품 검색. 고르면 그 품목의 '확정할 상품'이 되고 '수정 적용' 때 저장된다. */
export function ProductSearch({ initialQuery, onPick }: { initialQuery: string; onPick: (product: ProductRef) => void }) {
  const [query, setQuery] = useState(initialQuery);
  const [found, setFound] = useState<{ products: ProductRef[]; more: boolean } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, start] = useTransition();

  const search = () =>
    start(async () => {
      const result = await searchProductsAction(query).catch(() => null);
      setError(result?.ok ? null : (result?.message ?? "상품을 찾지 못했어요. 잠시 후 다시 시도해 주세요."));
      setFound(result?.ok ? { products: result.page.items.map(refOfProduct), more: result.page.nextCursor !== null } : null);
    });

  return (
    <div role="search" aria-label="상품 검색" className="flex flex-col gap-2 rounded-lg border bg-muted p-3">
      <div className="flex gap-2">
        <Input
          autoFocus
          aria-label="상품 검색어"
          value={query}
          className="h-9 text-sm"
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={(event) => {
            // 바깥 수정 폼이 제출되지 않게 한다. 한글 조합 중의 Enter는 조합 확정이다
            if (event.key !== "Enter" || event.nativeEvent.isComposing) return;
            event.preventDefault();
            search();
          }}
        />
        <Button type="button" size="sm" className="h-9" disabled={pending || !query.trim()} onClick={search}>
          {pending ? <LoaderCircle aria-hidden className="animate-spin" /> : <Search aria-hidden />}
          찾기
        </Button>
      </div>
      {error ? (
        <p role="alert" className="text-sm font-medium text-red-700">
          {error}
        </p>
      ) : null}
      {found ? (
        <div role="status" className="text-sm text-muted-foreground">
          {found.products.length === 0 ? "맞는 활성 상품이 없어요. 다른 검색어로 찾거나 새 상품을 등록해 주세요." : found.more ? "앞의 상품만 보여요. 검색어를 더 자세히 적으면 좁혀져요." : `${found.products.length}개를 찾았어요.`}
        </div>
      ) : null}
      {found && found.products.length > 0 ? (
        <ul className="flex max-h-56 flex-col overflow-y-auto rounded-md border bg-surface">
          {found.products.map((product) => (
            <li key={product.id} className="flex items-center justify-between gap-3 border-b px-3 py-1.5 text-sm last:border-b-0">
              <span className="min-w-0 [overflow-wrap:anywhere]">
                {product.name} <span className="text-muted-foreground">{[product.brand, productSpec(product)].filter(Boolean).join(" · ")}</span>
              </span>
              <Button type="button" variant="outline" size="sm" aria-label={`${product.name} ${productSpec(product)} 고르기`} onClick={() => onPick(product)}>
                고르기
              </Button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
