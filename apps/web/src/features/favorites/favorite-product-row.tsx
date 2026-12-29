import { ProductRow, ProductRowBody, type RowPrice } from "@/features/search/product-row";
import type { FavoriteProduct } from "@/lib/consumer/favorites";

/** 관심 상품 한 줄. 지금 볼 수 없는 상품은 열어도 없는 화면이라 링크를 달지 않는다. regionCode가 null이면(오프라인 화면) 이름만 보인다. */
export function FavoriteProductRow({ item, price, regionCode }: { item: FavoriteProduct; price: RowPrice | "unavailable"; regionCode: string | null }) {
  if (price !== "unavailable" && regionCode !== null) return <ProductRow product={item} price={price} regionCode={regionCode} />;
  return (
    <div className="py-3 min-[800px]:py-4">
      <ProductRowBody product={item} price="none" note={price === "unavailable" ? "지금 볼 수 없는 상품이에요." : undefined} />
    </div>
  );
}
