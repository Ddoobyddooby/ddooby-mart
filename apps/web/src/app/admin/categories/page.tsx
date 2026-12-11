import type { Metadata } from "next";

import { CatalogScreen } from "@/components/admin/catalog/catalog-screen";

export const metadata: Metadata = { title: "카테고리 관리" };

export default async function Page({ searchParams }: PageProps<"/admin/categories">) {
  return <CatalogScreen resource="categories" searchParams={await searchParams} />;
}
