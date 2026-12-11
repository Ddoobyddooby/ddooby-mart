import type { Metadata } from "next";

import { CatalogScreen } from "@/components/admin/catalog/catalog-screen";

export const metadata: Metadata = { title: "지역 관리" };

export default async function Page({ searchParams }: PageProps<"/admin/regions">) {
  return <CatalogScreen resource="regions" searchParams={await searchParams} />;
}
