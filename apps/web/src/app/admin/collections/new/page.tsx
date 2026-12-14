import type { Metadata } from "next";
import Link from "next/link";
import { ChevronLeft } from "lucide-react";

import { AdminShell } from "@/components/admin/admin-shell";
import { ListUnavailable } from "@/components/admin/catalog/catalog-screen";
import { NewCollectionForm } from "@/components/admin/collections/new-collection-form";
import { adminGate, fetchFailureScreen } from "@/components/admin/products/admin-page";
import { isUuid } from "@/lib/admin/catalog";
import { listAll } from "@/lib/admin/catalog-server";
import { storageOriginOf } from "@/lib/admin/collections";
import { getSupabasePublicEnv } from "@/lib/env";

export const metadata: Metadata = { title: "사진 올리기" };

/** /admin/collections/new: 유형·마트·사진을 골라 올린다. 마트는 활성인 것만 고를 수 있다(최종 판정은 API). */
export default async function NewCollectionPage({ searchParams }: PageProps<"/admin/collections/new">) {
  const path = "/admin/collections/new";
  const blocked = await adminGate(path);
  if (blocked) return blocked;

  const stores = await listAll("stores", { filter: "active" });
  const failure = fetchFailureScreen(stores.ok ? undefined : stores.status, path);
  if (failure) return failure;
  const params = await searchParams;
  const requested = Array.isArray(params.store_id) ? params.store_id[0] : params.store_id;
  const items = stores.ok ? stores.items : [];
  const initialStoreId = isUuid(requested) && items.some((store) => store.id === requested) ? requested : undefined;

  return (
    <AdminShell signedIn section="collections">
      <section aria-labelledby="new-collection-title" className="mx-auto flex w-full max-w-2xl flex-col gap-4">
        <Link href="/admin/collections" className="inline-flex items-center gap-1 self-start text-sm text-muted-foreground underline-offset-4 hover:underline">
          <ChevronLeft aria-hidden className="size-4" />
          수집 목록
        </Link>
        <div>
          <h1 id="new-collection-title" className="text-2xl font-bold">
            사진 올리기
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            전단지 여러 페이지는 한 번에 올려 한 수집으로 묶어요. 원본은 받은 그대로 보관하고, 화면에는 위치 정보 등을 지운 보기용 사진만 보여요.
          </p>
        </div>
        {stores.ok ? (
          <NewCollectionForm stores={items} storageOrigin={storageOriginOf(getSupabasePublicEnv()?.url)} initialStoreId={initialStoreId} />
        ) : (
          <ListUnavailable retryHref={path} title="마트 목록을 불러오지 못했어요" />
        )}
      </section>
    </AdminShell>
  );
}
