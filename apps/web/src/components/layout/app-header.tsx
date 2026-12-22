import Link from "next/link";
import { ChevronDown, MapPin, Search, Settings2 } from "lucide-react";
import { REGION_PARAM, DEFAULT_REGION_CODE, regionCodeOf, withRegion, type RegionState } from "@/lib/consumer/region";

/**
 * 공통 상단: 지역 선택 · 설정. 홈에서는 검색창을 함께 보여준다.
 * 서버에서 그대로 렌더해 첫 화면부터 지역 이름과 검색창이 보이게 한다.
 * 지역은 URL의 ?region=이 기준이고 모든 링크·검색에 이어 붙인다.
 */
export function AppHeader({ region, showSearch = false }: { region: RegionState; showSearch?: boolean }) {
  const code = regionCodeOf(region);
  const regionName = region.kind === "ok" ? region.region.name : region.kind === "unsupported" ? "지원하지 않는 지역" : "지역 확인 불가";
  return (
    <header className="bg-header px-5 pt-3 pb-4 min-[800px]:py-5">
      <div className="mx-auto flex max-w-[1060px] flex-wrap items-center justify-between gap-x-3">
        <Link
          href={withRegion("/region", code)}
          aria-label={`지역 선택, 현재 ${regionName}`}
          className="-ml-1 flex min-h-11 min-w-0 flex-1 items-center gap-1.5 min-[800px]:flex-none rounded-lg px-1 text-primary"
        >
          <MapPin aria-hidden="true" className="size-6 shrink-0" strokeWidth={2} />
          <span className="truncate text-[21px] font-bold tracking-tight text-foreground">{regionName}</span>
          <ChevronDown aria-hidden="true" className="size-5 shrink-0 text-foreground" />
        </Link>
        <Link
          href={withRegion("/settings", code)}
          aria-label="설정"
          className="flex size-11 shrink-0 items-center justify-center rounded-lg border bg-header text-primary hover:bg-accent min-[800px]:order-last"
        >
          <Settings2 aria-hidden="true" className="size-5" />
        </Link>
        {showSearch ? (
          <form action="/search" role="search" className="mt-2.5 w-full min-[800px]:mt-0 min-[800px]:w-[48%]">
            {code === DEFAULT_REGION_CODE ? null : <input type="hidden" name={REGION_PARAM} value={code} />}
            <label htmlFor="home-search" className="sr-only">
              상품 검색
            </label>
            <div className="flex h-12 items-center gap-2.5 rounded-lg border bg-surface px-3.5 focus-within:outline-3 focus-within:outline-offset-2 focus-within:outline-ring">
              <Search aria-hidden="true" className="size-5 shrink-0 text-foreground" />
              <input
                id="home-search"
                name="q"
                type="search"
                enterKeyHint="search"
                autoComplete="off"
                placeholder="상품 이름으로 가격 찾기"
                className="h-full w-full min-w-0 bg-transparent text-[15px] font-medium outline-none placeholder:text-muted-foreground focus-visible:outline-none"
              />
            </div>
          </form>
        ) : null}
      </div>
    </header>
  );
}
