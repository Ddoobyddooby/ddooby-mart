import type { Metadata } from "next";
import { PageShell } from "@/components/layout/page-shell";
import { RegionErrorState, UnsupportedRegionState } from "@/components/state/region-states";
import { SectionError } from "@/components/state/section-states";
import { Button } from "@/components/ui/button";
import { CheckHeader } from "@/features/price-check/check-header";
import { CheckScreen } from "@/features/price-check/check-screen";
import { StartScreen } from "@/features/price-check/start-screen";
import { NameSearchLink } from "@/features/search/name-search-link";
import { PRODUCT_PARAM } from "@/lib/consumer/price-check-place";
import { fetchProduct } from "@/lib/consumer/product";
import { loadRegionState } from "@/lib/consumer/region-server";

export const metadata: Metadata = { title: "가격 체크" };

/** 상품이 없으면 첫 화면, 있으면 가격 입력. 이름·규격만 서버에서 읽고 비교는 브라우저가 묻는다. */
export default async function Page({ searchParams }: PageProps<"/price-check">) {
  const param = (await searchParams)[PRODUCT_PARAM];
  const id = Array.isArray(param) ? param[0] : param;
  const [region, result] = await Promise.all([loadRegionState(searchParams), id ? fetchProduct(id) : null]);

  if (region.kind !== "ok") {
    return (
      <PageShell region={region}>
        <h1 className="sr-only">가격 체크</h1>
        {region.kind === "error" ? <RegionErrorState /> : <UnsupportedRegionState code={region.code} />}
      </PageShell>
    );
  }
  const { code } = region.region;
  if (!result) {
    return (
      <PageShell region={region}>
        <StartScreen regionCode={code} />
      </PageShell>
    );
  }
  // 규격이 없는데 기준 단위도 모르면 무엇을 입력받을지 정할 수 없다
  if (result.kind === "ok" && (result.product.quantity !== null || result.product.basis)) {
    return <CheckScreen key={`${result.product.id} ${code}`} product={result.product} region={region.region} />;
  }
  return (
    <PageShell region={region} header={<CheckHeader region={region} />}>
      {result.kind === "missing" ? (
        <section className="px-5 pt-20 pb-12 text-center">
          <h1 className="text-[22px] font-bold">상품을 찾을 수 없어요</h1>
          <p className="mt-2 mb-6 text-sm text-muted-foreground">주소가 잘못됐거나 더 이상 보여 주지 않는 상품이에요.</p>
          <Button asChild size="lg">
            <NameSearchLink regionCode={code}>상품 이름으로 찾기</NameSearchLink>
          </Button>
        </section>
      ) : (
        <div className="px-5 pt-8">
          <h1 className="sr-only">가격 체크</h1>
          <SectionError message="상품을 불러오지 못했어요." />
        </div>
      )}
    </PageShell>
  );
}
