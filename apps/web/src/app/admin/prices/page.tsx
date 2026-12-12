import type { Metadata } from "next";
import Link from "next/link";
import { Plus, Store as StoreIcon } from "lucide-react";

import { AdminShell } from "@/components/admin/admin-shell";
import { ListUnavailable } from "@/components/admin/catalog/catalog-screen";
import { adminGate, fetchFailureScreen } from "@/components/admin/products/admin-page";
import { PriceList } from "@/components/admin/prices/price-list";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { isUuid, type Store } from "@/lib/admin/catalog";
import { listAll } from "@/lib/admin/catalog-server";
import { PRICE_TYPES, PRICE_TYPE_LABELS, parseStateFilter, type PriceType, type StateFilter } from "@/lib/admin/prices";
import { hasPriceFilter, listPrices } from "@/lib/admin/prices-server";
import { cn } from "@/lib/utils";

export const metadata: Metadata = { title: "가격 관리" };

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}
const uuidOrUndefined = (value: string | undefined) => (isUuid(value) ? value : undefined);

/**
 * /admin/prices: 가격 목록. ?store_id ?store_product_id ?product_id ?promotion_id ?state=current|all ?price_type.
 * 필터가 하나도 없으면 API를 부르지 않고 "마트를 고르세요"를 보여 준다(계약 D: 필터 필수).
 */
export default async function PricesPage({ searchParams }: PageProps<"/admin/prices">) {
  const path = "/admin/prices";
  const blocked = await adminGate(path);
  if (blocked) return blocked;

  const params = await searchParams;
  const storeId = uuidOrUndefined(first(params.store_id));
  const storeProductId = uuidOrUndefined(first(params.store_product_id));
  const productId = uuidOrUndefined(first(params.product_id));
  const promotionId = uuidOrUndefined(first(params.promotion_id));
  const state = parseStateFilter(first(params.state));
  const typeParam = first(params.price_type);
  const priceType = (PRICE_TYPES as readonly string[]).includes(typeParam ?? "") ? (typeParam as PriceType) : undefined;
  const filtered = hasPriceFilter({ storeId, storeProductId, productId, promotionId });

  const [stores, list] = await Promise.all([
    listAll("stores"),
    filtered ? listPrices({ storeId, storeProductId, productId, promotionId, state, priceType }) : Promise.resolve(null),
  ]);
  const failure = fetchFailureScreen(!stores.ok ? stores.status : list && !list.ok ? list.status : undefined, path);
  if (failure) return failure;

  const storeItems = stores.ok ? stores.items : [];
  const query = { storeId, storeProductId, productId, promotionId, state, priceType };
  const keep = { store_id: storeId, store_product_id: storeProductId, product_id: productId, promotion_id: promotionId, price_type: priceType };
  const narrowed = storeProductId || productId || promotionId;
  const newHref = storeProductId ? `/admin/prices/new?store_product_id=${storeProductId}` : "/admin/prices/new";

  return (
    <AdminShell signedIn section="prices">
      <section aria-labelledby="prices-title" className="flex flex-col gap-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <h1 id="prices-title" className="text-2xl font-bold">
              가격 관리
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">마트별 가격을 보고 입력해요. 가격을 누르면 정정·철회와 정정 이력을 볼 수 있어요.</p>
          </div>
          <Button asChild className="self-start">
            <Link href={newHref}>
              <Plus aria-hidden />
              가격 입력
            </Link>
          </Button>
        </div>

        <PriceFilters stores={storeItems} storeId={storeId} priceType={priceType} state={state} hidden={{ store_product_id: storeProductId, product_id: productId, promotion_id: promotionId }} />
        {narrowed ? (
          <p className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-muted-foreground">
              {storeProductId ? "마트별 상품 하나" : productId ? "상품 하나" : "행사 하나"}의 가격만 보고 있어요.
            </span>
            <Link href={storeId ? `${path}?store_id=${storeId}` : path} className="font-medium underline underline-offset-4">
              조건 풀기
            </Link>
          </p>
        ) : null}
        {filtered ? <StateTabs basePath={path} current={state} keep={keep} /> : null}

        {!filtered ? (
          <div className="rounded-xl border border-dashed bg-surface px-4 py-10 text-center">
            <StoreIcon aria-hidden className="mx-auto size-8 text-muted-foreground" />
            <p className="mt-2 font-bold">마트를 고르세요</p>
            <p className="mt-1 text-sm text-muted-foreground">가격은 마트별로 봐요. 위에서 마트를 고르고 &lsquo;보기&rsquo;를 눌러 주세요.</p>
          </div>
        ) : list && list.ok ? (
          <PriceList key={JSON.stringify(query)} initialPage={list.value} query={query} />
        ) : (
          <ListUnavailable retryHref={path} />
        )}
      </section>
    </AdminShell>
  );
}

/** 마트·유형 조건(GET 폼, 스크립트 없이 동작). 상품·행사 조건은 링크로만 들어오고 hidden으로 유지한다. */
function PriceFilters({
  stores,
  storeId,
  priceType,
  state,
  hidden,
}: {
  stores: Store[];
  storeId?: string;
  priceType?: PriceType;
  state: StateFilter;
  hidden: Record<string, string | undefined>;
}) {
  return (
    <form method="get" action="/admin/prices" role="search" aria-label="가격 찾기" className="grid gap-3 rounded-xl border bg-surface p-4 sm:grid-cols-[1.5fr_1fr_auto] sm:items-end">
      {Object.entries(hidden).map(([name, value]) => (value ? <input key={name} type="hidden" name={name} value={value} /> : null))}
      {state === "all" ? <input type="hidden" name="state" value="all" /> : null}
      <div className="flex min-w-0 flex-col gap-1.5">
        <Label htmlFor="price-store-filter">마트</Label>
        <NativeSelect id="price-store-filter" name="store_id" defaultValue={storeId ?? ""}>
          <option value="">마트 선택</option>
          {stores.map((store) => (
            <option key={store.id} value={store.id}>
              {store.name} ({store.regionCode}){store.active ? "" : " (비활성)"}
            </option>
          ))}
        </NativeSelect>
      </div>
      <div className="flex min-w-0 flex-col gap-1.5">
        <Label htmlFor="price-type-filter">가격 유형</Label>
        <NativeSelect id="price-type-filter" name="price_type" defaultValue={priceType ?? ""}>
          <option value="">모든 유형</option>
          {PRICE_TYPES.map((type) => (
            <option key={type} value={type}>
              {PRICE_TYPE_LABELS[type]}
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

/** 현재/전체 탭(링크). 선택은 aria-current와 굵은 글씨·밑줄. */
function StateTabs({ basePath, current, keep }: { basePath: string; current: StateFilter; keep: Record<string, string | undefined> }) {
  const tabs: { value: StateFilter; label: string }[] = [
    { value: "current", label: "현재 가격" },
    { value: "all", label: "전체(정정·철회 포함)" },
  ];
  return (
    <nav aria-label="가격 상태">
      <ul className="flex gap-1 rounded-lg border bg-surface p-1">
        {tabs.map((tab) => {
          const params = new URLSearchParams();
          for (const [key, value] of Object.entries(keep)) if (value) params.set(key, value);
          if (tab.value === "all") params.set("state", "all");
          const selected = tab.value === current;
          return (
            <li key={tab.value} className="flex-1">
              <Link
                href={`${basePath}?${params.toString()}`}
                aria-current={selected ? "page" : undefined}
                className={cn(
                  "flex min-h-9 items-center justify-center rounded-md px-3 py-1 text-center text-sm",
                  selected ? "bg-primary font-bold text-primary-foreground underline underline-offset-4" : "text-foreground hover:bg-accent",
                )}
              >
                {tab.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
