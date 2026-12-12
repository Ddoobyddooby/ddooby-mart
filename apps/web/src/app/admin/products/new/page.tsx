import type { Metadata } from "next";
import Link from "next/link";
import { ChevronLeft } from "lucide-react";

import { AdminShell } from "@/components/admin/admin-shell";
import { ListUnavailable } from "@/components/admin/catalog/catalog-screen";
import { adminGate, fetchFailureScreen } from "@/components/admin/products/admin-page";
import { ProductCreateForm } from "@/components/admin/products/product-create-form";
import { listAll } from "@/lib/admin/catalog-server";
import { withCategoryLabels } from "@/lib/admin/catalog";

export const metadata: Metadata = { title: "상품 등록" };

/** /admin/products/new: 상품 등록. 상품군 선택지는 활성 상품군(활성 카테고리 소속)만. */
export default async function NewProductPage() {
  const path = "/admin/products/new";
  const blocked = await adminGate(path);
  if (blocked) return blocked;

  const [groupsResult, categoriesResult] = await Promise.all([listAll("product-groups", { filter: "active" }), listAll("categories")]);
  const failed = !groupsResult.ok ? groupsResult.status : !categoriesResult.ok ? categoriesResult.status : undefined;
  const failure = fetchFailureScreen(failed, path);
  if (failure) return failure;

  // 이름이 같은 카테고리는 "이름 (code)"로 구분해 보여 준다(codex S2-1)
  const labeled = withCategoryLabels(categoriesResult.ok ? categoriesResult.items : [], groupsResult.ok ? groupsResult.items : []);
  const categories = labeled.categories;
  const activeCategoryIds = new Set(categories.filter((category) => category.active).map((category) => category.id));
  // 비활성 카테고리의 상품군에는 등록할 수 없다(계약 A: 부모가 실효 활성이어야 함)
  const groups = groupsResult.ok ? labeled.groups.filter((group) => activeCategoryIds.has(group.categoryId)) : [];

  return (
    <AdminShell signedIn section="products">
      <section aria-labelledby="new-product-title" className="flex flex-col gap-4">
        <Link href="/admin/products" className="inline-flex items-center gap-1 self-start rounded-md text-sm text-muted-foreground hover:text-foreground">
          <ChevronLeft aria-hidden className="size-4" />
          상품 목록
        </Link>
        <h1 id="new-product-title" className="text-2xl font-bold">
          상품 등록
        </h1>
        {groupsResult.ok && categoriesResult.ok ? (
          <ProductCreateForm groups={groups} categories={categories} groupsTruncated={groupsResult.truncated} />
        ) : (
          <ListUnavailable retryHref={path} title="상품군을 불러오지 못했어요" />
        )}
      </section>
    </AdminShell>
  );
}
