import Link from "next/link";
import { ChevronDown, MapPin, Settings2 } from "lucide-react";
import { BasketLink } from "@/components/layout/basket-link";
import { SearchBox } from "@/components/layout/search-box";
import { regionCodeOf, withRegion, type RegionState } from "@/lib/consumer/region";
import { cn } from "@/lib/utils";

const regionNameOf = (region: RegionState) =>
  region.kind === "ok" ? region.region.name : region.kind === "unsupported" ? "지원하지 않는 지역" : "지역 확인 불가";

/**
 * 공통 상단: 지역 선택 · 장바구니 · 설정. 홈·가격비교에서는 검색창을 함께 보여준다.
 * 서버에서 그대로 렌더해 첫 화면부터 지역 이름과 검색창이 보이게 한다.
 * 지역은 URL의 ?region=이 기준이고 모든 링크·검색에 이어 붙인다.
 */
export function RegionLink({ region, className }: { region: RegionState; className?: string }) {
  return (
    <Link
      href={withRegion("/region", regionCodeOf(region))}
      aria-label={`지역 선택, 현재 ${regionNameOf(region)}`}
      className={cn("flex min-h-11 min-w-0 items-center gap-1.5 rounded-lg px-1 text-primary", className)}
    >
      <MapPin aria-hidden="true" className="size-6 shrink-0" strokeWidth={2} />
      <span className="truncate font-bold tracking-tight text-foreground">{regionNameOf(region)}</span>
      <ChevronDown aria-hidden="true" className="size-5 shrink-0 text-foreground" />
    </Link>
  );
}

/** 뒤로 가기가 있는 상단의 오른쪽: 지역 선택과 장바구니 */
export function HeaderTools({ region }: { region: RegionState }) {
  return (
    <div className="flex min-w-0 items-center gap-x-2">
      <RegionLink region={region} className="text-[17px] min-[800px]:text-[19px]" />
      <BasketLink regionCode={regionCodeOf(region)} />
    </div>
  );
}

export function AppHeader({ region, showSearch = false }: { region: RegionState; showSearch?: boolean }) {
  const code = regionCodeOf(region);
  return (
    <header className="bg-header px-5 pt-3 pb-4 min-[800px]:py-5">
      <div className="mx-auto flex max-w-[1060px] flex-wrap items-center justify-between gap-x-3">
        <RegionLink region={region} className="-ml-1 flex-1 text-[21px] min-[800px]:flex-none" />
        <div className="flex shrink-0 items-center gap-x-2.5 min-[800px]:order-last">
          <BasketLink regionCode={code} />
          <Link
            href={withRegion("/settings", code)}
            aria-label="설정"
            className="flex size-11 shrink-0 items-center justify-center rounded-lg border bg-header text-primary hover:bg-accent"
          >
            <Settings2 aria-hidden="true" className="size-5" />
          </Link>
        </div>
        {showSearch ? (
          <SearchBox regionCode={code} className="mt-2.5 w-full min-[800px]:mt-0 min-[800px]:w-[48%]" />
        ) : null}
      </div>
    </header>
  );
}
