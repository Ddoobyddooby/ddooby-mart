import { ChevronLeft } from "lucide-react";
import Link from "next/link";
import { RegionLink } from "@/components/layout/app-header";
import { CHECK_PATH } from "@/lib/consumer/price-check-place";
import { regionCodeOf, withRegion, type RegionState } from "@/lib/consumer/region";

const BACK = "-ml-2 flex min-h-11 shrink-0 items-center gap-1.5 rounded-lg px-1 text-[17px] font-bold min-[800px]:text-[19px]";

/** 결과에서는 가격 입력으로, 그 밖에는 가격 체크 첫 화면으로 돌아간다. */
export function CheckHeader({ region, onEdit }: { region: RegionState; onEdit?: () => void }) {
  const arrow = <ChevronLeft aria-hidden="true" className="size-6 text-primary" />;
  return (
    <header className="bg-header px-5 py-2 min-[800px]:py-4">
      <div className="mx-auto flex max-w-[1060px] items-center justify-between gap-x-3">
        {onEdit ? (
          <button type="button" onClick={onEdit} className={BACK}>
            {arrow}
            가격 입력
          </button>
        ) : (
          <Link href={withRegion(CHECK_PATH, regionCodeOf(region))} replace className={BACK}>
            {arrow}
            가격 체크
          </Link>
        )}
        <RegionLink region={region} className="-mr-1 text-[17px] min-[800px]:text-[19px]" />
      </div>
    </header>
  );
}
