"use client";

import Link from "next/link";
import { openProduct } from "@/lib/consumer/product-place";
import { withRegion } from "@/lib/consumer/region";

/** 상품을 여는 링크. 최근 조회는 열린 상품 화면이 남긴다. */
export function ProductLink({
  productId,
  regionCode,
  className,
  searchBack = 0,
  onOpen,
  children,
}: {
  productId: string;
  regionCode: string;
  className?: string;
  /** 열린 상품에서 검색 목록까지 뒤로 갈 횟수. 0이면 검색에서 온 것이 아니다 */
  searchBack?: number | (() => number);
  /** 이 화면을 떠나 상품으로 옮겨 갈 때만(새 탭으로 열 때는 부르지 않는다) */
  onOpen?: () => void;
  children: React.ReactNode;
}) {
  return (
    <Link
      href={withRegion(`/products/${productId}`, regionCode)}
      className={className}
      onNavigate={() => {
        openProduct(productId, typeof searchBack === "function" ? searchBack() : searchBack);
        onOpen?.();
      }}
    >
      {children}
    </Link>
  );
}
