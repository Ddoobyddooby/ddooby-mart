import type { Metadata } from "next";
import { PageShell } from "@/components/layout/page-shell";
import { OpenedProduct } from "@/features/product/opened-product";
import { loadRegionState } from "@/lib/consumer/region-server";

export const metadata: Metadata = { title: "상품" };

/** 임시 화면. 가격·비교는 T23이 만든다. 지금은 방금 누른 상품이 무엇인지만 보여 준다. */
export default async function Page({ params, searchParams }: PageProps<"/products/[id]">) {
  const { id } = await params;
  return (
    <PageShell region={await loadRegionState(searchParams)}>
      <OpenedProduct productId={id} />
    </PageShell>
  );
}
