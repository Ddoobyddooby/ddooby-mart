"use client";

import Link from "next/link";
import { ChevronLeft } from "lucide-react";
import { useEffect } from "react";
import { RegionLink } from "@/components/layout/app-header";
import { readProductPlace, saveProductPlace } from "@/lib/consumer/product-place";
import { regionCodeOf, withRegion, type RegionState } from "@/lib/consumer/region";

/** 상품 상세 상단. 앱 안에서 왔으면 들어온 화면으로 뒤로 가고, 주소로 직접 열었으면 검색 화면을 연다. */
export function ProductHeader({ productId, region }: { productId: string; region: RegionState }) {
  // 새로고침해도 돌아갈 곳을 알 수 있게 방문 기록에 옮겨 적는다
  useEffect(() => saveProductPlace(productId), [productId]);
  return (
    <header className="bg-header px-5 py-2 min-[800px]:py-4">
      <div className="mx-auto flex max-w-[1060px] items-center justify-between gap-x-3">
        <Link
          href={withRegion("/search", regionCodeOf(region))}
          className="-ml-2 flex min-h-11 shrink-0 items-center gap-1.5 rounded-lg px-1 text-[17px] font-bold min-[800px]:text-[19px]"
          onNavigate={(event) => {
            const { back } = readProductPlace(productId);
            if (back === 0) return;
            event.preventDefault();
            window.history.go(-back);
          }}
        >
          <ChevronLeft aria-hidden="true" className="size-6 text-primary" />
          뒤로
        </Link>
        <RegionLink region={region} className="-mr-1 text-[17px] min-[800px]:text-[19px]" />
      </div>
    </header>
  );
}
