"use client";

import { ChevronRight, Clock } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { CategoryArt } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { ProductLink } from "@/features/home/product-link";
import { listRecent, type RecentProduct, type RecentResult } from "@/lib/consumer/recent";

/** 이 기기에서 연 상품(IndexedDB). 저장소를 쓸 수 없음·읽기 실패·없음을 구분한다. */
export function RecentItems({ regionCode }: { regionCode: string }) {
  const [result, setResult] = useState<RecentResult<RecentProduct[]> | null>(null);
  const load = useCallback(() => void listRecent().then(setResult), []);

  useEffect(() => {
    load();
    window.addEventListener("pageshow", load); // 뒤로 가기로 되살아난 화면
    return () => window.removeEventListener("pageshow", load);
  }, [load]);

  return (
    <section aria-labelledby="home-recent" className="px-5 pt-7 min-[800px]:pt-5">
      <h2 id="home-recent" className="mb-2 text-[17px] font-bold min-[800px]:text-[19px]">
        최근 조회
      </h2>
      <RecentBody result={result} regionCode={regionCode} onRetry={load} />
    </section>
  );
}

function RecentBody({ result, regionCode, onRetry }: { result: RecentResult<RecentProduct[]> | null; regionCode: string; onRetry: () => void }) {
  const note = "border-b py-6 text-center text-sm text-muted-foreground";
  if (result === null) return <p role="status" className={note}>불러오는 중이에요.</p>;
  if (!result.ok && result.reason === "unavailable") {
    return <p className={note}>이 브라우저에서는 최근 조회를 저장할 수 없어요.</p>;
  }
  if (!result.ok) {
    return (
      <div role="alert" className={note}>
        <p className="mb-3">최근 조회를 불러오지 못했어요.</p>
        <Button type="button" variant="outline" size="lg" onClick={onRetry}>
          다시 시도
        </Button>
      </div>
    );
  }
  if (result.value.length === 0) {
    return (
      <div className={note}>
        <Clock aria-hidden="true" className="mx-auto mb-2 size-9 text-primary" strokeWidth={1.75} />
        <p>이 기기에서 본 상품이 여기에 표시돼요.</p>
      </div>
    );
  }
  return (
    <ul>
      {result.value.map((item) => (
        <li key={item.product_id} className="border-b">
          <ProductLink productId={item.product_id} regionCode={regionCode} className="flex min-h-12 items-center gap-2.5 py-1.5 text-[15px] hover:bg-muted">
            <CategoryArt code={item.category_code} className="size-7 shrink-0" />
            <span className="min-w-0 [overflow-wrap:anywhere]">
              <strong className="font-bold">{item.name}</strong> <span className="ml-1 text-[13px] text-muted-foreground">{item.spec}</span>
            </span>
            <ChevronRight aria-hidden="true" className="ml-auto size-4 shrink-0 text-primary" />
          </ProductLink>
        </li>
      ))}
    </ul>
  );
}
