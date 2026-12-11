import type { Metadata } from "next";

import { CatalogScreen } from "@/components/admin/catalog/catalog-screen";

export const metadata: Metadata = { title: "마트 관리" };

export default async function Page({ searchParams }: PageProps<"/admin/stores">) {
  return <CatalogScreen resource="stores" searchParams={await searchParams} />;
}
