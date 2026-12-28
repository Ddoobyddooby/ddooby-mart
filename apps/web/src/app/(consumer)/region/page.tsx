import type { Metadata } from "next";
import Form from "next/form";
import Link from "next/link";
import { Check, ChevronLeft } from "lucide-react";
import { BasketLink } from "@/components/layout/basket-link";
import { RegionErrorState } from "@/components/state/region-states";
import { Button } from "@/components/ui/button";
import { DEFAULT_REGION_CODE, REGION_PARAM, regionCodeOf, withRegion } from "@/lib/consumer/region";
import { loadRegions, loadRegionState } from "@/lib/consumer/region-server";

export const metadata: Metadata = { title: "지역 선택" };

export default async function Page({ searchParams }: PageProps<"/region">) {
  const [state, regions] = await Promise.all([loadRegionState(searchParams), loadRegions()]);
  const current = regionCodeOf(state);
  const selected = regions?.some((r) => r.code === current) ? current : regions?.[0]?.code;
  return (
    <>
      <header className="bg-header px-5 pt-3 pb-4">
        <div className="mx-auto flex max-w-[1060px] items-center">
          <Link href={withRegion("/", current)} aria-label="홈으로 돌아가기" className="-ml-2 grid size-11 place-items-center rounded-lg text-primary">
            <ChevronLeft aria-hidden="true" className="size-6" />
          </Link>
          <h1 className="mr-auto text-[21px] font-bold tracking-tight">지역 선택</h1>
          <BasketLink regionCode={current} />
        </div>
      </header>
      <main className="mx-auto w-full max-w-[480px] flex-1 px-5 pt-6 pb-[calc(var(--tab-bar-offset)+1rem)]">
        {regions === null ? (
          <RegionErrorState />
        ) : regions.length === 0 ? (
          <p className="py-10 text-center text-sm text-muted-foreground">선택할 수 있는 지역이 아직 없어요.</p>
        ) : (
          <Form action="/">
            <fieldset>
              <legend className="text-[22px] font-extrabold">어디에서 장보세요?</legend>
              <p className="mt-1.5 mb-5 text-sm text-muted-foreground">선택한 지역의 마트 가격과 행사를 보여드려요.</p>
              {regions.map((r) => (
                <label
                  key={r.code}
                  className="my-2.5 flex min-h-[66px] cursor-pointer items-center gap-3 rounded-lg border px-4 py-3 outline-offset-2 has-checked:border-primary has-checked:bg-[#effaf4] has-checked:ring-1 has-checked:ring-primary has-focus-visible:outline-3 has-focus-visible:outline-ring"
                >
                  <input type="radio" name={REGION_PARAM} value={r.code} defaultChecked={r.code === selected} className="peer sr-only" />
                  <span className="min-w-0 [overflow-wrap:anywhere]">
                    <strong className="block font-bold">{r.name}</strong>
                    {r.code === DEFAULT_REGION_CODE ? <span className="text-sm text-muted-foreground">기본 지역</span> : null}
                  </span>
                  <Check aria-hidden="true" className="ml-auto size-5 shrink-0 text-primary opacity-0 peer-checked:opacity-100" />
                </label>
              ))}
            </fieldset>
            <Button type="submit" size="lg" className="mt-6 w-full">
              이 지역으로 보기
            </Button>
          </Form>
        )}
      </main>
    </>
  );
}
