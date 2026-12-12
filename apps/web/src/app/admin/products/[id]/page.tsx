import type { Metadata } from "next";
import Link from "next/link";
import { ChevronLeft, CircleAlert } from "lucide-react";

import { AdminShell } from "@/components/admin/admin-shell";
import { ListUnavailable } from "@/components/admin/catalog/catalog-screen";
import { adminGate, fetchFailureScreen } from "@/components/admin/products/admin-page";
import { ProductDetailView } from "@/components/admin/products/product-detail";
import type { StoreOption } from "@/components/admin/products/store-products";
import { Button } from "@/components/ui/button";
import { isUuid, withCategoryLabels } from "@/lib/admin/catalog";
import { listAll } from "@/lib/admin/catalog-server";
import { getProduct, listStoreProducts } from "@/lib/admin/products-server";

export const metadata: Metadata = { title: "상품 상세" };

/**
 * /admin/products/[id]: 상품 상세. 상품(바코드·별칭 포함), 같은 카테고리 상품군(이동용), 파는 마트 첫 쪽,
 * 마트 추가 선택지(실효 활성 마트 = 마트·지역 모두 활성)를 서버에서 받는다.
 */
export default async function ProductDetailPage({ params, searchParams }: PageProps<"/admin/products/[id]">) {
  const { id } = await params;
  const path = isUuid(id) ? `/admin/products/${id}` : "/admin/products";
  const blocked = await adminGate(path);
  if (blocked) return blocked;
  const created = (await searchParams).created === "1";

  const productResult = await getProduct(id);
  if (!productResult.ok) {
    const failure = fetchFailureScreen(productResult.status, path);
    if (failure) return failure;
    return (
      <AdminShell signedIn section="products">
        <BackLink />
        {productResult.status === 404 ? <NotFound /> : <ListUnavailable retryHref={path} title="상품을 불러오지 못했어요" />}
      </AdminShell>
    );
  }
  const product = productResult.value;

  const [groupsResult, storeProductsResult, storesResult, regionsResult, categoriesResult] = await Promise.all([
    listAll("product-groups", { scopeId: product.categoryId }),
    listStoreProducts({ productId: product.id }),
    listAll("stores", { filter: "active" }),
    listAll("regions"),
    // 카테고리 표시명 구분용(이름이 같은 카테고리, codex S2-1)
    listAll("categories"),
  ]);
  const failed = [groupsResult, storeProductsResult, storesResult, regionsResult, categoriesResult].find((result) => !result.ok);
  if (failed && !failed.ok) {
    const failure = fetchFailureScreen(failed.status, path);
    if (failure) return failure;
    return (
      <AdminShell signedIn section="products">
        <BackLink />
        <ListUnavailable retryHref={path} title="상품 정보를 불러오지 못했어요" />
      </AdminShell>
    );
  }
  if (!groupsResult.ok || !storeProductsResult.ok || !storesResult.ok || !regionsResult.ok || !categoriesResult.ok) return null;
  const { groups } = withCategoryLabels(categoriesResult.items, groupsResult.items);

  // 마트 추가 선택지: 활성 마트 중 지역도 활성인 것(실효 활성). 목록 표시용 지역 이름은 비활성 지역 포함
  const regionNames: Record<string, string> = Object.fromEntries(regionsResult.items.map((region) => [region.code, region.name]));
  const activeRegionIds = new Set(regionsResult.items.filter((region) => region.active).map((region) => region.id));
  const stores: StoreOption[] = storesResult.items
    .filter((store) => activeRegionIds.has(store.regionId))
    .map((store) => ({ id: store.id, name: store.name, regionName: regionNames[store.regionCode] ?? store.regionCode }));

  return (
    <AdminShell signedIn section="products">
      <div className="flex flex-col gap-4">
        <BackLink />
        <ProductDetailView
          key={product.id}
          initialProduct={product}
          groups={groups}
          storeProducts={storeProductsResult.value}
          stores={stores}
          regionNames={regionNames}
          storesTruncated={storesResult.truncated || regionsResult.truncated}
          created={created}
        />
      </div>
    </AdminShell>
  );
}

function BackLink() {
  return (
    <Link href="/admin/products" className="inline-flex items-center gap-1 self-start rounded-md text-sm text-muted-foreground hover:text-foreground">
      <ChevronLeft aria-hidden className="size-4" />
      상품 목록
    </Link>
  );
}

function NotFound() {
  return (
    <div role="alert" className="mt-4 rounded-xl border bg-surface p-6 text-center">
      <CircleAlert aria-hidden className="mx-auto size-8 text-muted-foreground" />
      <h1 className="mt-3 font-bold">상품을 찾을 수 없어요</h1>
      <p className="mt-1 text-sm text-muted-foreground">주소가 잘못됐거나 없는 상품이에요.</p>
      <Button asChild className="mt-4">
        <Link href="/admin/products">상품 목록으로</Link>
      </Button>
    </div>
  );
}
