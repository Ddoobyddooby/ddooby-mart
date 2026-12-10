import { AppHeader } from "@/components/layout/app-header";
import { getMockRegion, type Region } from "@/mocks/home";

/** 탭 화면 공통 틀: 상단 헤더 + 본문. 하단 탭은 루트 레이아웃이 둔다. */
export function PageShell({
  region = getMockRegion(null),
  showSearch = false,
  children,
}: {
  region?: Region;
  showSearch?: boolean;
  children: React.ReactNode;
}) {
  return (
    <>
      <AppHeader region={region} showSearch={showSearch} />
      <main className="flex flex-1 flex-col pb-[calc(70px+env(safe-area-inset-bottom)+1rem)]">{children}</main>
    </>
  );
}
