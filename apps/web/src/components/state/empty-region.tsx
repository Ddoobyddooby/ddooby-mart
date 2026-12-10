import Link from "next/link";
import { Button } from "@/components/ui/button";

/** 미지원 지역 빈 상태 (시안 state-unsupported-region). 특가·최근 조회는 숨긴다. */
export function EmptyRegionState() {
  return (
    <section aria-labelledby="empty-region-title" className="flex flex-1 flex-col items-center justify-center px-6 py-24 text-center">
      <h2 id="empty-region-title" className="text-xl font-bold">
        데이터 없음
      </h2>
      <p className="mt-2 text-sm text-muted-foreground">선택한 지역의 가격과 할인 정보가 아직 없어요.</p>
      <Button asChild size="lg" className="mt-5">
        <Link href="/region">지역 다시 선택</Link>
      </Button>
    </section>
  );
}
