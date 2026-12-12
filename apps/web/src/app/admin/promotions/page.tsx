import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/admin-shell";
import { ListUnavailable } from "@/components/admin/catalog/catalog-screen";
import { FilterTabs } from "@/components/admin/catalog/filter-tabs";
import { adminGate, fetchFailureScreen } from "@/components/admin/products/admin-page";
import { PromotionCreateForm } from "@/components/admin/prices/promotion-create-form";
import { PromotionList } from "@/components/admin/prices/promotion-list";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { activeQuery, isUuid, parseActiveFilter } from "@/lib/admin/catalog";
import { listAll } from "@/lib/admin/catalog-server";
import { listPromotions } from "@/lib/admin/prices-server";

export const metadata: Metadata = { title: "행사 관리" };

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

/** /admin/promotions: 행사 목록 ?store_id ?active ?current=true. 행사를 누르면 수정·비활성화·기간 확정. */
export default async function PromotionsPage({ searchParams }: PageProps<"/admin/promotions">) {
  const path = "/admin/promotions";
  const blocked = await adminGate(path);
  if (blocked) return blocked;

  const params = await searchParams;
  const storeParam = first(params.store_id);
  const storeId = isUuid(storeParam) ? storeParam : undefined;
  const filter = parseActiveFilter(first(params.active));
  const current = first(params.current) === "true" ? true : undefined;

  const [list, stores, regions] = await Promise.all([
    listPromotions({ storeId, filter, current }),
    listAll("stores"),
    listAll("regions", { filter: "active" }),
  ]);
  const failed = !list.ok ? list.status : !stores.ok ? stores.status : !regions.ok ? regions.status : undefined;
  const failure = fetchFailureScreen(failed, path);
  if (failure) return failure;

  const storeItems = stores.ok ? stores.items : [];
  const activeRegions = new Set(regions.ok ? regions.items.map((region) => region.id) : []);
  const usable = storeItems.filter((store) => store.active && activeRegions.has(store.regionId));
  const active = activeQuery(filter);

  return (
    <AdminShell signedIn section="promotions">
      <section aria-labelledby="promotions-title" className="flex flex-col gap-4">
        <div>
          <h1 id="promotions-title" className="text-2xl font-bold">
            행사 관리
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            전단지·매장 행사를 등록해요. 행사가는 가격 입력에서 행사를 골라 넣어요. 기간을 모르면 &lsquo;기간 모름&rsquo;으로 등록하고 나중에 확정해요.
          </p>
        </div>

        <PromotionCreateForm stores={usable} initialStoreId={storeId && usable.some((store) => store.id === storeId) ? storeId : undefined} />

        <form method="get" action={path} role="search" aria-label="행사 찾기" className="grid gap-3 rounded-xl border bg-surface p-4 sm:grid-cols-[1.5fr_auto_auto] sm:items-end">
          {active ? <input type="hidden" name="active" value={active} /> : null}
          <div className="flex min-w-0 flex-col gap-1.5">
            <Label htmlFor="promotion-store-filter">마트</Label>
            <NativeSelect id="promotion-store-filter" name="store_id" defaultValue={storeId ?? ""}>
              <option value="">모든 마트</option>
              {storeItems.map((store) => (
                <option key={store.id} value={store.id}>
                  {store.name} ({store.regionCode}){store.active ? "" : " (비활성)"}
                </option>
              ))}
            </NativeSelect>
          </div>
          <label className="flex h-11 items-center gap-2 text-sm">
            <input type="checkbox" name="current" value="true" defaultChecked={current} className="size-4" />
            지금 진행 중만
          </label>
          <Button type="submit" variant="outline" className="h-11">
            보기
          </Button>
        </form>
        <FilterTabs basePath={path} current={filter} keep={{ store_id: storeId, current: current ? "true" : undefined }} />

        {list.ok ? (
          <PromotionList key={`${storeId ?? ""}:${filter}:${current ?? ""}`} initialPage={list.value} options={{ storeId, filter, current }} />
        ) : (
          <ListUnavailable retryHref={path} />
        )}
        <p className="text-xs text-muted-foreground">&lsquo;지금 진행 중&rsquo;은 지금이 기간 안인 행사예요. 시작일·종료일 한쪽이 미상이면 그쪽은 열린 것으로 보고, 기간 모름 행사는 빠져요.</p>
      </section>
    </AdminShell>
  );
}
