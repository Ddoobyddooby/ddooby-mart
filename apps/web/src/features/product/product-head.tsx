import { CategoryArt, tileColor } from "@/components/icons";
import { productText } from "@/lib/consumer/offer-text";
import type { Product } from "@/lib/consumer/product";
import { cn } from "@/lib/utils";

/** 상품 그림·이름·규격. 상품 상세와 가격 체크가 함께 쓴다. */
export function ProductHead({ product }: { product: Product }) {
  const sold = product.quantity === null ? "규격 없이 판매" : null;
  return (
    <div className="flex items-center gap-3.5">
      <span className={cn("grid size-15 shrink-0 place-items-center rounded-[14px]", tileColor(product.category_code))}>
        <CategoryArt code={product.category_code} className="size-12" />
      </span>
      <div className="min-w-0 [overflow-wrap:anywhere]">
        <h1 className="text-[22px] leading-snug font-extrabold">{product.name}</h1>
        <p className="text-sm text-muted-foreground">{[productText(product), sold].filter(Boolean).join(" · ")}</p>
      </div>
    </div>
  );
}
