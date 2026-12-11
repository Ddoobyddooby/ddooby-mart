import type { Metadata } from "next";

import { CatalogScreen } from "@/components/admin/catalog/catalog-screen";

export const metadata: Metadata = { title: "상품군 관리" };

export default async function Page({ searchParams }: PageProps<"/admin/product-groups">) {
  return <CatalogScreen resource="product-groups" searchParams={await searchParams} />;
}
