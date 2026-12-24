"use client";

import Link from "next/link";
import { openProduct } from "@/lib/consumer/product-place";
import { withRegion } from "@/lib/consumer/region";

/** 상품을 여는 링크. 최근 조회는 열린 상품 화면이 남긴다. */
export function ProductLink({
  productId,
  regionCode,
  className,
  back = 1,
  onOpen,
  children,
}: {
  productId: string;
  regionCode: string;
  className?: string;
  /** 열린 상품의 "뒤로"가 거슬러 갈 횟수. 기본은 이 화면이고, 관련 상품은 처음 들어온 화면까지 센다 */
  back?: number | (() => number);
  /** 이 화면을 떠나 상품으로 옮겨 갈 때만(새 탭으로 열 때는 부르지 않는다) */
  onOpen?: () => void;
  children: React.ReactNode;
}) {
  return (
    <Link
      href={withRegion(`/products/${productId}`, regionCode)}
      className={className}
      onNavigate={() => {
        openProduct(productId, typeof back === "function" ? back() : back);
        onOpen?.();
      }}
    >
      {children}
    </Link>
  );
}
