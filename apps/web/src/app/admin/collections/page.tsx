import type { Metadata } from "next";
import Link from "next/link";
import { Plus } from "lucide-react";

import { AdminShell } from "@/components/admin/admin-shell";
import { ListUnavailable } from "@/components/admin/catalog/catalog-screen";
import { CollectionList } from "@/components/admin/collections/collection-list";
import { adminGate, fetchFailureScreen } from "@/components/admin/products/admin-page";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { isUuid, type Store } from "@/lib/admin/catalog";
import { listAll } from "@/lib/admin/catalog-server";
import { COLLECTION_STATUSES, COLLECTION_STATUS_LABELS, COLLECTION_TYPES, COLLECTION_TYPE_LABELS, type CollectionStatus, type CollectionType } from "@/lib/admin/collections";
import { listCollections } from "@/lib/admin/collections-server";

export const metadata: Metadata = { title: "수집" };

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}
function oneOf<T extends string>(values: readonly T[], value: string | undefined): T | undefined {
  return (values as readonly string[]).includes(value ?? "") ? (value as T) : undefined;
}

/** /admin/collections: 수집 목록(만든 시각 최신순). ?collection_type ?store_id ?status. */
export default async function CollectionsPage({ searchParams }: PageProps<"/admin/collections">) {
  const path = "/admin/collections";
  const blocked = await adminGate(path);
  if (blocked) return blocked;

  const params = await searchParams;
  const query = {
    collectionType: oneOf<CollectionType>(COLLECTION_TYPES, first(params.collection_type)),
    storeId: isUuid(first(params.store_id)) ? first(params.store_id) : undefined,
    status: oneOf<CollectionStatus>(COLLECTION_STATUSES, first(params.status)),
  };

  const [stores, list] = await Promise.all([listAll("stores"), listCollections(query)]);
  const failure = fetchFailureScreen(!stores.ok ? stores.status : !list.ok ? list.status : undefined, path);
  if (failure) return failure;

  return (
    <AdminShell signedIn section="collections">
      <section aria-labelledby="collections-title" className="flex flex-col gap-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <h1 id="collections-title" className="text-2xl font-bold">
              수집
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">전단지·영수증·가격표 사진을 올려요. 사진은 관리자만 볼 수 있어요.</p>
          </div>
          <Button asChild className="self-start">
            <Link href={query.storeId ? `/admin/collections/new?store_id=${query.storeId}` : "/admin/collections/new"}>
              <Plus aria-hidden />
              사진 올리기
            </Link>
          </Button>
        </div>

        <CollectionFilters stores={stores.ok ? stores.items : []} {...query} />

        {list.ok ? <CollectionList key={JSON.stringify(query)} initialPage={list.value} query={query} /> : <ListUnavailable retryHref={path} />}
      </section>
    </AdminShell>
  );
}

/** 유형·마트·상태 조건(GET 폼, 스크립트 없이 동작). */
function CollectionFilters({ stores, collectionType, storeId, status }: { stores: Store[]; collectionType?: CollectionType; storeId?: string; status?: CollectionStatus }) {
  return (
    <form method="get" action="/admin/collections" role="search" aria-label="수집 찾기" className="grid gap-3 rounded-xl border bg-surface p-4 sm:grid-cols-[1fr_1.5fr_1fr_auto] sm:items-end">
      <div className="flex min-w-0 flex-col gap-1.5">
        <Label htmlFor="collection-type-filter">유형</Label>
        <NativeSelect id="collection-type-filter" name="collection_type" defaultValue={collectionType ?? ""}>
          <option value="">모든 유형</option>
          {COLLECTION_TYPES.map((value) => (
            <option key={value} value={value}>
              {COLLECTION_TYPE_LABELS[value]}
            </option>
          ))}
        </NativeSelect>
      </div>
      <div className="flex min-w-0 flex-col gap-1.5">
        <Label htmlFor="collection-store-filter">마트</Label>
        <NativeSelect id="collection-store-filter" name="store_id" defaultValue={storeId ?? ""}>
          <option value="">모든 마트</option>
          {stores.map((store) => (
            <option key={store.id} value={store.id}>
              {store.name} ({store.regionCode}){store.active ? "" : " (비활성)"}
            </option>
          ))}
        </NativeSelect>
      </div>
      <div className="flex min-w-0 flex-col gap-1.5">
        <Label htmlFor="collection-status-filter">상태</Label>
        <NativeSelect id="collection-status-filter" name="status" defaultValue={status ?? ""}>
          <option value="">모든 상태</option>
          {COLLECTION_STATUSES.map((value) => (
            <option key={value} value={value}>
              {COLLECTION_STATUS_LABELS[value]}
            </option>
          ))}
        </NativeSelect>
      </div>
      <Button type="submit" variant="outline" className="h-11">
        보기
      </Button>
    </form>
  );
}
