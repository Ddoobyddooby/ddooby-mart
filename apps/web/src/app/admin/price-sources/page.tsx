import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/admin-shell";
import { ListUnavailable } from "@/components/admin/catalog/catalog-screen";
import { adminGate, fetchFailureScreen } from "@/components/admin/products/admin-page";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { isUuid } from "@/lib/admin/catalog";
import { listAll } from "@/lib/admin/catalog-server";
import { formatKstDateTime } from "@/lib/admin/kst";
import { SOURCE_TYPES, SOURCE_TYPE_LABELS, type SourceType } from "@/lib/admin/prices";
import { listAllSources } from "@/lib/admin/prices-server";

export const metadata: Metadata = { title: "출처" };

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

/** /admin/price-sources: 출처 목록(읽기 전용). 새 출처는 가격 입력·행사 등록 화면에서 그 자리에서 만든다. */
export default async function PriceSourcesPage({ searchParams }: PageProps<"/admin/price-sources">) {
  const path = "/admin/price-sources";
  const blocked = await adminGate(path);
  if (blocked) return blocked;

  const params = await searchParams;
  const storeParam = first(params.store_id);
  const storeId = isUuid(storeParam) ? storeParam : undefined;
  // "shared": 공유 출처만(계약 보완 3: store_id 없이 include_shared=true)
  const sharedOnly = storeParam === "shared";
  const typeParam = first(params.source_type);
  const sourceType = (SOURCE_TYPES as readonly string[]).includes(typeParam ?? "") ? (typeParam as SourceType) : undefined;

  const [sources, stores] = await Promise.all([listAllSources({ storeId, includeShared: sharedOnly || undefined, sourceType }), listAll("stores")]);
  const failure = fetchFailureScreen(!sources.ok ? sources.status : !stores.ok ? stores.status : undefined, path);
  if (failure) return failure;

  return (
    <AdminShell signedIn section="price-sources">
      <section aria-labelledby="sources-title" className="flex flex-col gap-4">
        <div>
          <h1 id="sources-title" className="text-2xl font-bold">
            출처
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">가격의 근거예요. 새 출처는 가격 입력·행사 등록 화면에서 만들어요.</p>
        </div>
        <form method="get" action={path} role="search" aria-label="출처 찾기" className="grid gap-3 rounded-xl border bg-surface p-4 sm:grid-cols-[1.5fr_1fr_auto] sm:items-end">
          <div className="flex min-w-0 flex-col gap-1.5">
            <Label htmlFor="source-store-filter">마트</Label>
            <NativeSelect id="source-store-filter" name="store_id" defaultValue={sharedOnly ? "shared" : (storeId ?? "")}>
              <option value="">모든 출처</option>
              <option value="shared">공유 출처만(모든 마트)</option>
              {(stores.ok ? stores.items : []).map((store) => (
                <option key={store.id} value={store.id}>
                  {store.name} ({store.regionCode})
                </option>
              ))}
            </NativeSelect>
          </div>
          <div className="flex min-w-0 flex-col gap-1.5">
            <Label htmlFor="source-type-filter">유형</Label>
            <NativeSelect id="source-type-filter" name="source_type" defaultValue={sourceType ?? ""}>
              <option value="">모든 유형</option>
              {SOURCE_TYPES.map((type) => (
                <option key={type} value={type}>
                  {SOURCE_TYPE_LABELS[type]}
                </option>
              ))}
            </NativeSelect>
          </div>
          <Button type="submit" variant="outline" className="h-11">
            보기
          </Button>
        </form>

        {!sources.ok ? (
          <ListUnavailable retryHref={path} />
        ) : sources.value.items.length === 0 ? (
          <p className="rounded-xl border border-dashed bg-surface px-4 py-10 text-center text-sm text-muted-foreground">조건에 맞는 출처가 없어요.</p>
        ) : (
          <>
            <ul className="flex flex-col gap-2" aria-label="출처 목록">
              {sources.value.items.map((source) => (
                <li key={source.id} className="rounded-xl border bg-surface p-3">
                  <p className="font-semibold [overflow-wrap:anywhere]">{source.label}</p>
                  <p className="mt-1 text-sm text-muted-foreground [overflow-wrap:anywhere]">
                    {SOURCE_TYPE_LABELS[source.sourceType]} · {source.storeName ?? "공유(모든 마트)"} · {formatKstDateTime(source.createdAt)}
                    {source.createdByName ? ` · ${source.createdByName}` : ""}
                  </p>
                </li>
              ))}
            </ul>
            {sources.value.truncated ? <p className="text-xs text-amber-800">출처가 많아 처음 1,000건만 보여요. 마트·유형으로 좁혀 주세요.</p> : null}
          </>
        )}
      </section>
    </AdminShell>
  );
}
