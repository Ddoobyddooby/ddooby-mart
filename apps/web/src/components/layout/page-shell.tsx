import { AppHeader } from "@/components/layout/app-header";
import type { RegionState } from "@/lib/consumer/region";

/** 탭 화면 공통 틀: 상단 헤더(상품 상세는 자기 헤더) + 본문. 하단 탭은 (consumer) 레이아웃이 둔다. */
export function PageShell({ region, showSearch = false, header, children }: { region: RegionState; showSearch?: boolean; header?: React.ReactNode; children: React.ReactNode }) {
  return (
    <>
      {header ?? <AppHeader region={region} showSearch={showSearch} />}
      <main className="mx-auto flex w-full max-w-[1100px] flex-1 flex-col pb-[calc(var(--tab-bar-offset)+1rem)]">{children}</main>
    </>
  );
}
