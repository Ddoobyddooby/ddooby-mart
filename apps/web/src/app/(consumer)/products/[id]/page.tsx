import type { Metadata } from "next";
import Link from "next/link";
import { cache } from "react";
import { PageShell } from "@/components/layout/page-shell";
import { RegionErrorState, UnsupportedRegionState } from "@/components/state/region-states";
import { SectionError } from "@/components/state/section-states";
import { Button } from "@/components/ui/button";
import { ForgetSaved } from "@/features/offline/forget-saved";
import { ProductHeader } from "@/features/product/product-header";
import { ProductScreen } from "@/features/product/product-screen";
import { fetchProduct } from "@/lib/consumer/product";
import { withRegion } from "@/lib/consumer/region";
import { loadRegionState } from "@/lib/consumer/region-server";

const loadProduct = cache((id: string) => fetchProduct(id));

export async function generateMetadata({ params }: PageProps<"/products/[id]">): Promise<Metadata> {
  const result = await loadProduct((await params).id);
  if (result.kind === "ok") return { title: result.product.name };
  // 없는 상품만 색인에서 뺀다. 조회 실패는 있는 상품일 수 있다. loading.tsx 때문에 404로는 답할 수 없다
  return { title: "상품", ...(result.kind === "missing" && { robots: { index: false } }) };
}

/** 이름·규격만 서버에서 읽는다. 가격을 넣으면 뒤로 가기에서 철회된 가격이 되살아난다(T21 리뷰 S1-1). */
export default async function Page({ params, searchParams }: PageProps<"/products/[id]">) {
  const { id } = await params;
  const [region, result] = await Promise.all([loadRegionState(searchParams), loadProduct(id)]);
  return (
    <PageShell region={region} header={<ProductHeader productId={id} region={region} />}>
      {region.kind === "error" ? (
        <RegionErrorState />
      ) : region.kind === "unsupported" ? (
        <UnsupportedRegionState code={region.code} />
      ) : result.kind === "ok" ? (
        <ProductScreen key={`${id} ${region.region.code}`} product={result.product} regionCode={region.region.code} regionName={region.region.name} />
      ) : result.kind === "missing" ? (
        <section className="px-5 pt-20 pb-12 text-center">
          <ForgetSaved productId={id} />
          <h1 className="text-[22px] font-bold">상품을 찾을 수 없어요</h1>
          <p className="mt-2 mb-6 text-sm text-muted-foreground">주소가 잘못됐거나 더 이상 보여 주지 않는 상품이에요.</p>
          <Button asChild size="lg">
            <Link href={withRegion("/search", region.region.code)}>상품 검색하기</Link>
          </Button>
        </section>
      ) : (
        <div className="px-5 pt-8">
          <h1 className="sr-only">상품</h1>
          <SectionError message="상품을 불러오지 못했어요." />
        </div>
      )}
    </PageShell>
  );
}
