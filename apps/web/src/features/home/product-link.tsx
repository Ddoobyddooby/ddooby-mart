"use client";

import Link from "next/link";
import { recordRecent, type RecentProduct } from "@/lib/consumer/recent";
import { withRegion } from "@/lib/consumer/region";

/** 상품을 여는 링크. 사용자가 실제로 누를 때만 최근 조회에 남긴다(미리 가져오기로는 남지 않는다). */
export function ProductLink({
  product,
  regionCode,
  className,
  onOpen,
  children,
}: {
  product: RecentProduct;
  regionCode: string;
  className?: string;
  /** 이 화면을 떠나 상품으로 옮겨 갈 때만(새 탭으로 열 때는 부르지 않는다) */
  onOpen?: () => void;
  children: React.ReactNode;
}) {
  return (
    <Link href={withRegion(`/products/${product.product_id}`, regionCode)} className={className} onClick={() => void recordRecent(product)} onNavigate={onOpen}>
      {children}
    </Link>
  );
}
