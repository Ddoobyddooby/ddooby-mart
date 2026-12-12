import Link from "next/link";
import { redirect } from "next/navigation";
import { CircleAlert } from "lucide-react";

import { AdminShell } from "@/components/admin/admin-shell";
import { AdminForbidden, AdminUnavailable } from "@/components/admin/admin-status";
import { CatalogManager } from "@/components/admin/catalog/catalog-manager";
import { FilterTabs } from "@/components/admin/catalog/filter-tabs";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { SCOPE_PARAM, activeQuery, isUuid, parseActiveFilter, withCategoryLabels, type Category, type Region, type Resource } from "@/lib/admin/catalog";
import { listAll, listResource } from "@/lib/admin/catalog-server";
import { adminLoginHref } from "@/lib/admin/redirect";
import { requireAdmin } from "@/lib/admin/session";

const TITLES: Record<Resource, { title: string; description: string }> = {
  regions: { title: "지역 관리", description: "소비자가 고르는 동네(지역)를 관리해요. 코드는 주소·필터에 쓰여 등록 후 바꿀 수 없어요." },
  stores: {
    title: "마트 관리",
    description: "지역별 마트를 관리해요. 같은 지역 안에서 이름이 겹치면 안 되고, 비활성 마트는 소비자 화면과 비교에서 빠져요.",
  },
  categories: { title: "카테고리 관리", description: "상품 분류와 단위가격 비교 기준량을 관리해요. 기준 단위는 등록 후 바꿀 수 없어요." },
  "product-groups": {
    title: "상품군 관리",
    description: "카테고리 안의 상품 묶음(예: 라면, 계란)을 관리해요. 카테고리는 등록 후 바꿀 수 없고, 비활성 상품군의 상품은 소비자 화면에서 빠져요.",
  },
};

/** 부모 범위 필터 이름(마트: 지역, 상품군: 카테고리). */
const SCOPE_LABELS: Partial<Record<Resource, { label: string; all: string; truncated: string }>> = {
  stores: { label: "지역", all: "전체 지역", truncated: "지역이 많아 처음 1,000개만 선택할 수 있어요." },
  "product-groups": { label: "카테고리", all: "전체 카테고리", truncated: "카테고리가 많아 처음 1,000개만 선택할 수 있어요." },
};

type SearchParams = Record<string, string | string[] | undefined>;

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

/**
 * /admin/{regions,stores,categories} 공통 화면(서버 컴포넌트).
 * 관리자 확인(requireAdmin) → 목록 첫 쪽 조회(no-store) → 클라이언트 목록 관리자에 넘긴다.
 * 검색 조건: ?active=true|false, (마트) ?region_id=<uuid>, (상품군) ?category_id=<uuid>. 잘못된 값은 무시한다.
 */
export async function CatalogScreen({ resource, searchParams }: { resource: Resource; searchParams: SearchParams }) {
  const basePath = `/admin/${resource}`;
  const gate = await requireAdmin(basePath);
  if (gate.status === "forbidden") {
    return (
      <AdminShell signedIn>
        <AdminForbidden />
      </AdminShell>
    );
  }
  if (gate.status === "unavailable") {
    return (
      <AdminShell signedIn={false}>
        <AdminUnavailable retryHref={basePath} />
      </AdminShell>
    );
  }

  const filter = parseActiveFilter(first(searchParams.active));
  const scopeParam = SCOPE_PARAM[resource];
  const scopeIdParam = scopeParam ? first(searchParams[scopeParam]) : undefined;
  const scopeId = isUuid(scopeIdParam) ? scopeIdParam : undefined;

  const [list, parentsResult] = await Promise.all([
    listResource(resource, { filter, scopeId }),
    resource === "stores" ? listAll("regions") : resource === "product-groups" ? listAll("categories") : Promise.resolve(null),
  ]);
  const failedStatus = !list.ok ? list.status : parentsResult && !parentsResult.ok ? parentsResult.status : undefined;
  if (failedStatus === 401) redirect(adminLoginHref(basePath));
  if (failedStatus === 403) {
    return (
      <AdminShell signedIn>
        <AdminForbidden />
      </AdminShell>
    );
  }

  const { title, description } = TITLES[resource];
  const rawParents = parentsResult?.ok ? parentsResult.items : [];
  // 이름이 같은 카테고리는 "이름 (code)"로 구분해 보여 준다(codex S2-1)
  const parents = resource === "product-groups" ? withCategoryLabels(rawParents as Category[]).categories : rawParents;
  const regions = resource === "stores" ? (parents as Region[]) : [];
  const categories = resource === "product-groups" ? (parents as Category[]) : [];
  const scopeLabels = SCOPE_LABELS[resource];

  return (
    <AdminShell signedIn section={resource}>
      <section aria-labelledby="catalog-title" className="flex flex-col gap-4">
        <div>
          <h1 id="catalog-title" className="text-2xl font-bold">
            {title}
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">{description}</p>
        </div>

        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <FilterTabs basePath={basePath} current={filter} keep={scopeParam ? { [scopeParam]: scopeId } : {}} />
          {scopeParam && scopeLabels && list.ok ? (
            <ScopeFilter
              basePath={basePath}
              param={scopeParam}
              label={scopeLabels.label}
              allLabel={scopeLabels.all}
              options={parents}
              value={scopeId}
              filter={activeQuery(filter)}
            />
          ) : null}
        </div>

        {parentsResult?.ok && parentsResult.truncated && scopeLabels ? (
          <p className="text-sm text-muted-foreground">{scopeLabels.truncated}</p>
        ) : null}

        {list.ok && (!scopeParam || parentsResult?.ok) ? (
          <CatalogManager
            key={`${filter}:${scopeId ?? ""}`}
            resource={resource}
            initialPage={list.page}
            filter={filter}
            scopeId={scopeId}
            regions={regions}
            categories={categories}
          />
        ) : (
          <ListUnavailable retryHref={basePath} />
        )}
      </section>
    </AdminShell>
  );
}

/** 부모 범위 필터(GET 폼): 마트 지역, 상품군 카테고리. 스크립트 없이도 동작하고 키보드로 쓸 수 있다. */
function ScopeFilter({
  basePath,
  param,
  label,
  allLabel,
  options,
  value,
  filter,
}: {
  basePath: string;
  param: string;
  label: string;
  allLabel: string;
  options: { id: string; name: string; active: boolean }[];
  value?: string;
  filter?: string;
}) {
  const id = `${param}-filter`;
  return (
    <form method="get" action={basePath} className="flex items-end gap-2">
      {filter ? <input type="hidden" name="active" value={filter} /> : null}
      <div className="flex min-w-0 flex-col gap-1.5">
        <Label htmlFor={id}>{label}</Label>
        <NativeSelect id={id} name={param} defaultValue={value ?? ""} className="sm:w-56">
          <option value="">{allLabel}</option>
          {options.map((option) => (
            <option key={option.id} value={option.id}>
              {option.name}
              {option.active ? "" : " (비활성)"}
            </option>
          ))}
        </NativeSelect>
      </div>
      <Button type="submit" variant="outline" className="h-11">
        적용
      </Button>
    </form>
  );
}

export function ListUnavailable({ retryHref, title = "목록을 불러오지 못했어요" }: { retryHref: string; title?: string }) {
  return (
    <div role="alert" className="rounded-xl border bg-surface p-6 text-center">
      <CircleAlert aria-hidden className="mx-auto size-8 text-muted-foreground" />
      <p className="mt-3 font-bold">{title}</p>
      <p className="mt-1 text-sm text-muted-foreground">연결을 확인하고 잠시 후 다시 시도해 주세요.</p>
      <Button asChild className="mt-4">
        <Link href={retryHref}>다시 시도</Link>
      </Button>
    </div>
  );
}
