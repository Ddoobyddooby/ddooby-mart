import type { Metadata } from "next";
import Link from "next/link";
import { Plus } from "lucide-react";

import { AdminShell } from "@/components/admin/admin-shell";
import { ListUnavailable } from "@/components/admin/catalog/catalog-screen";
import { FilterTabs } from "@/components/admin/catalog/filter-tabs";
import { adminGate, fetchFailureScreen } from "@/components/admin/products/admin-page";
import { ProductList } from "@/components/admin/products/product-list";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { activeQuery, isUuid, parseActiveFilter, withCategoryLabels, type Category, type ProductGroup } from "@/lib/admin/catalog";
import { listAll } from "@/lib/admin/catalog-server";
import { QUERY_MAX, parseQuery } from "@/lib/admin/products";
import { listProducts } from "@/lib/admin/products-server";

export const metadata: Metadata = { title: "상품 관리" };

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

/**
 * /admin/products: 상품 목록(서버 컴포넌트). 검색 조건 ?category_id ?group_id ?active ?q — 잘못된 값은 무시.
 * 상품군 선택지는 고른 카테고리의 상품군(없으면 전체)만.
 */
export default async function ProductsPage({ searchParams }: PageProps<"/admin/products">) {
  const path = "/admin/products";
  const blocked = await adminGate(path);
  if (blocked) return blocked;

  const params = await searchParams;
  const filter = parseActiveFilter(first(params.active));
  const categoryParam = first(params.category_id);
  const groupParam = first(params.group_id);
  const categoryId = isUuid(categoryParam) ? categoryParam : undefined;
  const groupId = isUuid(groupParam) ? groupParam : undefined;
  const q = parseQuery(first(params.q));

  const [list, categoriesResult, groupsResult] = await Promise.all([
    listProducts({ filter, categoryId, groupId, q }),
    listAll("categories"),
    listAll("product-groups", { scopeId: categoryId }),
  ]);
  const failed = !list.ok ? list.status : !categoriesResult.ok ? categoriesResult.status : !groupsResult.ok ? groupsResult.status : undefined;
  const failure = fetchFailureScreen(failed, path);
  if (failure) return failure;

  // 이름이 같은 카테고리는 "이름 (code)"로 구분해 보여 준다(codex S2-1)
  const { categories, groups } = withCategoryLabels(categoriesResult.ok ? categoriesResult.items : [], groupsResult.ok ? groupsResult.items : []);
  const keep = { category_id: categoryId, group_id: groupId, q };

  return (
    <AdminShell signedIn section="products">
      <section aria-labelledby="products-title" className="flex flex-col gap-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <h1 id="products-title" className="text-2xl font-bold">
              상품 관리
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">
              상품을 찾고 등록해요. 상품을 누르면 바코드·별칭·파는 마트를 관리할 수 있어요.
            </p>
          </div>
          <Button asChild className="self-start">
            <Link href="/admin/products/new">
              <Plus aria-hidden />
              상품 등록
            </Link>
          </Button>
        </div>

        <ProductFilters categories={categories} groups={groups} categoryId={categoryId} groupId={groupId} q={q} active={activeQuery(filter)} />
        <FilterTabs basePath={path} current={filter} keep={keep} />

        {list.ok ? (
          <ProductList key={`${filter}:${categoryId ?? ""}:${groupId ?? ""}:${q ?? ""}`} initialPage={list.value} options={{ filter, categoryId, groupId, q }} filtered={Boolean(categoryId || groupId || q)} />
        ) : (
          <ListUnavailable retryHref={path} />
        )}
      </section>
    </AdminShell>
  );
}

/** 검색 조건(GET 폼). 스크립트 없이도 동작. 카테고리를 바꾸면 상품군 선택지는 '적용' 뒤에 그 카테고리 것으로 바뀐다. */
function ProductFilters({
  categories,
  groups,
  categoryId,
  groupId,
  q,
  active,
}: {
  categories: Category[];
  groups: ProductGroup[];
  categoryId?: string;
  groupId?: string;
  q?: string;
  active?: string;
}) {
  return (
    <form method="get" action="/admin/products" role="search" aria-label="상품 찾기" className="grid gap-3 rounded-xl border bg-surface p-4 sm:grid-cols-[1fr_1fr_1.5fr_auto] sm:items-end">
      {active ? <input type="hidden" name="active" value={active} /> : null}
      <div className="flex min-w-0 flex-col gap-1.5">
        <Label htmlFor="product-category-filter">카테고리</Label>
        <NativeSelect id="product-category-filter" name="category_id" defaultValue={categoryId ?? ""}>
          <option value="">전체 카테고리</option>
          {categories.map((category) => (
            <option key={category.id} value={category.id}>
              {category.name}
              {category.active ? "" : " (비활성)"}
            </option>
          ))}
        </NativeSelect>
      </div>
      <div className="flex min-w-0 flex-col gap-1.5">
        <Label htmlFor="product-group-filter">상품군</Label>
        <NativeSelect id="product-group-filter" name="group_id" defaultValue={groupId ?? ""}>
          <option value="">전체 상품군</option>
          {groups.map((group) => (
            <option key={group.id} value={group.id}>
              {categoryId ? group.name : `${group.categoryName} · ${group.name}`}
              {group.active ? "" : " (비활성)"}
            </option>
          ))}
        </NativeSelect>
      </div>
      <div className="flex min-w-0 flex-col gap-1.5">
        <Label htmlFor="product-q">이름·브랜드</Label>
        <Input
          id="product-q"
          name="q"
          type="search"
          defaultValue={q ?? ""}
          maxLength={QUERY_MAX}
          autoComplete="off"
          placeholder="예: 신라면"
          aria-describedby="product-q-hint"
        />
      </div>
      <Button type="submit" variant="outline" className="h-11">
        찾기
      </Button>
      <p id="product-q-hint" className="text-xs text-muted-foreground sm:col-span-4">
        이름·브랜드의 일부를 넣으면 공백 유무와 상관없이 찾아요.
      </p>
    </form>
  );
}
