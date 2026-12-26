import type { Metadata } from "next";
import Link from "next/link";
import { cache } from "react";
import { PageShell } from "@/components/layout/page-shell";
import { NoIndex } from "@/components/state/no-index";
import { RegionErrorState, UnsupportedRegionState } from "@/components/state/region-states";
import { SectionError } from "@/components/state/section-states";
import { Button } from "@/components/ui/button";
import { BackHeader } from "@/features/deals/back-header";
import { StoreScreen } from "@/features/stores/store-screen";
import { regionCodeOf, withRegion } from "@/lib/consumer/region";
import { loadRegionState } from "@/lib/consumer/region-server";
import { fetchStore, storeInRegion } from "@/lib/consumer/stores";

const loadStore = cache((id: string) => fetchStore(id));

export async function generateMetadata({ params }: PageProps<"/stores/[id]">): Promise<Metadata> {
  const result = await loadStore((await params).id);
  return { title: result.kind === "ok" ? result.store.name : "마트" };
}

/** 이름·주소만 서버에서 읽는다. 할인과 일반가는 브라우저가 읽는다(T21 리뷰 S1-1). */
export default async function Page({ params, searchParams }: PageProps<"/stores/[id]">) {
  const { id } = await params;
  const [region, found] = await Promise.all([loadRegionState(searchParams), loadStore(id)]);
  const result = region.kind === "ok" ? storeInRegion(found, region.region.code) : found;
  const listHref = withRegion("/stores", regionCodeOf(region));
  return (
    <PageShell region={region} header={<BackHeader key={id} listHref={listHref} region={region} />}>
      {region.kind === "error" ? (
        <RegionErrorState />
      ) : region.kind === "unsupported" ? (
        <UnsupportedRegionState code={region.code} />
      ) : result.kind === "error" ? (
        <div className="px-5 pt-8">
          <h1 className="sr-only">마트</h1>
          <SectionError message="마트 정보를 불러오지 못했어요." />
        </div>
      ) : result.kind === "ok" ? (
        <StoreScreen key={`${id} ${region.region.code}`} store={result.store} region={region.region} />
      ) : (
        <section className="px-5 pt-20 pb-12 text-center">
          <NoIndex />
          <h1 className="text-[22px] font-bold">마트를 찾을 수 없어요</h1>
          <p className="mt-2 mb-6 text-sm text-muted-foreground">주소가 잘못됐거나 {region.region.name}에서 볼 수 없는 마트예요.</p>
          <Button asChild size="lg">
            <Link href={listHref}>마트 목록 보기</Link>
          </Button>
        </section>
      )}
    </PageShell>
  );
}
