import type { Metadata } from "next";
import Link from "next/link";
import { ChevronLeft } from "lucide-react";

import { AdminShell } from "@/components/admin/admin-shell";
import { ListUnavailable } from "@/components/admin/catalog/catalog-screen";
import { adminGate, fetchFailureScreen } from "@/components/admin/products/admin-page";
import { PriceForm } from "@/components/admin/prices/price-form";
import { loadProductSpecAction, loadStoreContextAction } from "@/app/admin/price-actions";
import { isUuid } from "@/lib/admin/catalog";
import { listAll } from "@/lib/admin/catalog-server";
import { kstLocalNow } from "@/lib/admin/kst";

export const metadata: Metadata = { title: "가격 입력" };

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

/**
 * /admin/prices/new: 가격 입력. ?store_id&store_product_id로 열면 그 마트·상품을 미리 고른다(상품 상세 '가격 입력').
 * 고를 수 있는 마트는 실효 활성(마트·지역 모두 활성)만. 판정은 API가 다시 한다(422 inactive).
 */
export default async function NewPricePage({ searchParams }: PageProps<"/admin/prices/new">) {
  const path = "/admin/prices/new";
  const blocked = await adminGate(path);
  if (blocked) return blocked;

  const params = await searchParams;
  const storeParam = first(params.store_id);
  const storeProductParam = first(params.store_product_id);

  const [stores, regions] = await Promise.all([listAll("stores", { filter: "active" }), listAll("regions", { filter: "active" })]);
  const failure = fetchFailureScreen(!stores.ok ? stores.status : !regions.ok ? regions.status : undefined, path);
  if (failure) return failure;

  const activeRegions = new Set(regions.ok ? regions.items.map((region) => region.id) : []);
  const usable = stores.ok ? stores.items.filter((store) => store.active && activeRegions.has(store.regionId)) : [];
  const initialStoreId = isUuid(storeParam) && usable.some((store) => store.id === storeParam) ? storeParam : undefined;

  // 미리 고를 마트·상품이 있으면 선택지와 규격을 서버에서 불러 둔다(실패하면 빈 상태로 열고 다시 고르게 한다)
  const context = initialStoreId ? await loadStoreContextAction(initialStoreId) : null;
  const storeProduct =
    context?.ok && isUuid(storeProductParam) ? context.value.storeProducts.find((item) => item.id === storeProductParam) : undefined;
  const spec = storeProduct ? await loadProductSpecAction(storeProduct.productId) : null;
  const preselectMissed = Boolean(context?.ok && isUuid(storeProductParam) && !storeProduct);

  return (
    <AdminShell signedIn section="prices">
      <section aria-labelledby="new-price-title" className="mx-auto flex w-full max-w-2xl flex-col gap-4">
        <Link href="/admin/prices" className="inline-flex items-center gap-1 self-start text-sm text-muted-foreground underline-offset-4 hover:underline">
          <ChevronLeft aria-hidden className="size-4" />
          가격 목록
        </Link>
        <div>
          <h1 id="new-price-title" className="text-2xl font-bold">
            가격 입력
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">마트와 상품을 고르면 그 상품에 맞는 칸이 나와요. 저장 전에 한 번 더 확인해요.</p>
          {isUuid(storeParam) && !initialStoreId ? (
            <p role="status" className="mt-2 text-sm text-amber-800">
              연결된 마트가 운영 중이 아니라 미리 고르지 않았어요. 마트를 다시 골라 주세요.
            </p>
          ) : null}
          {preselectMissed ? (
            <p role="status" className="mt-2 text-sm text-amber-800">
              연결된 상품이 지금 가격을 넣을 수 없는 상태예요(비활성). 상품을 다시 골라 주세요.
            </p>
          ) : null}
        </div>
        {stores.ok && regions.ok ? (
          <PriceForm
            mode="create"
            stores={usable}
            initialStoreId={context?.ok ? initialStoreId : undefined}
            initialContext={context?.ok ? context.value : undefined}
            initialStoreProductId={spec?.ok ? storeProduct?.id : undefined}
            initialProduct={spec?.ok ? spec.value : undefined}
            initialObservedAt={kstLocalNow()}
          />
        ) : (
          <ListUnavailable retryHref={path} title="마트 목록을 불러오지 못했어요" />
        )}
      </section>
    </AdminShell>
  );
}
