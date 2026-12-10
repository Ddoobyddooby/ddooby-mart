import Link from "next/link";
import { ChevronDown, MapPin, Search, Settings2 } from "lucide-react";
import type { Region } from "@/mocks/home";

/**
 * 공통 상단: 지역 선택 · 설정. 홈에서는 검색창을 함께 보여준다.
 * 서버에서 그대로 렌더해 첫 화면부터 지역 이름과 검색창이 보이게 한다.
 * 지역은 T02에서 목 데이터(?region=)로만 바뀐다. 실제 지역 선택은 /region (후속 태스크).
 */
export function AppHeader({ region, showSearch = false }: { region: Region; showSearch?: boolean }) {
  const regionName = region.name;
  return (
    <header className="bg-header px-5 pt-3 pb-4">
      <div className="flex items-center justify-between gap-3">
        <Link
          href="/region"
          aria-label={`지역 선택, 현재 ${regionName}`}
          className="-ml-1 flex min-h-11 min-w-0 items-center gap-1.5 rounded-lg px-1 text-primary"
        >
          <MapPin aria-hidden="true" className="size-6 shrink-0" strokeWidth={2} />
          <span className="truncate text-[22px] font-bold tracking-tight text-foreground">{regionName}</span>
          <ChevronDown aria-hidden="true" className="size-5 shrink-0 text-foreground" />
        </Link>
        <Link
          href="/settings"
          aria-label="설정"
          className="flex size-11 shrink-0 items-center justify-center rounded-lg border bg-header text-primary hover:bg-accent"
        >
          <Settings2 aria-hidden="true" className="size-5" />
        </Link>
      </div>
      {showSearch ? (
        <form action="/search" role="search" className="mt-3">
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
    </header>
  );
}
