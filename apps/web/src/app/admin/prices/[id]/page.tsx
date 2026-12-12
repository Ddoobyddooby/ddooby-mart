import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ChevronLeft, CircleCheck } from "lucide-react";

import { AdminShell } from "@/components/admin/admin-shell";
import { ListUnavailable } from "@/components/admin/catalog/catalog-screen";
import { adminGate, fetchFailureScreen } from "@/components/admin/products/admin-page";
import { PriceActionsPanel } from "@/components/admin/prices/price-actions-panel";
import { PriceAmounts, PriceFacts, PriceStateBadge, PriceTypeTag } from "@/components/admin/prices/price-display";
import { loadProductSpecAction, loadStoreContextAction } from "@/app/admin/price-actions";
import { formatKstDateTime } from "@/lib/admin/kst";
import type { PriceRecord } from "@/lib/admin/prices";
import { getPrice } from "@/lib/admin/prices-server";
import { cn } from "@/lib/utils";

export const metadata: Metadata = { title: "가격 상세" };

const NOTICES: Record<string, string> = {
  created: "가격을 저장했어요.",
  corrected: "정정했어요. 이 기록이 새 현재 가격이에요.",
  revoked: "철회했어요.",
};

/** /admin/prices/[id]: 가격 기록 + 정정 이력(오래된 순). 현재 가격이면 정정·철회. */
export default async function PriceDetailPage({ params, searchParams }: PageProps<"/admin/prices/[id]">) {
  const { id } = await params;
  const path = `/admin/prices/${id}`;
  const blocked = await adminGate(path);
  if (blocked) return blocked;

  const result = await getPrice(id);
  if (!result.ok && result.status === 404) notFound();
  const failure = fetchFailureScreen(result.ok ? undefined : result.status, path);
  if (failure) return failure;
  if (!result.ok) {
    return (
      <AdminShell signedIn section="prices">
        <ListUnavailable retryHref={path} title="가격 기록을 불러오지 못했어요" />
      </AdminShell>
    );
  }
  const { record, chain } = result.value;
  const query = await searchParams;
  const notice = Object.keys(NOTICES).find((key) => query[key] === "1");

  // 현재 가격만 정정할 수 있어 그때만 선택지·규격을 불러 둔다
  const [context, spec] =
    record.state === "CURRENT" ? await Promise.all([loadStoreContextAction(record.storeId), loadProductSpecAction(record.productId)]) : [null, null];
  const latest = chain.findLast((entry) => entry.state === "CURRENT");

  return (
    <AdminShell signedIn section="prices">
      <section aria-labelledby="price-title" className="mx-auto flex w-full max-w-2xl flex-col gap-4">
        <Link
          href={`/admin/prices?store_id=${record.storeId}`}
          className="inline-flex items-center gap-1 self-start text-sm text-muted-foreground underline-offset-4 hover:underline"
        >
          <ChevronLeft aria-hidden className="size-4" />
          {record.storeName} 가격 목록
        </Link>
        {notice ? (
          <p role="status" className="flex items-center gap-2 rounded-lg border border-primary/30 bg-accent px-3 py-2 text-sm font-medium text-primary">
            <CircleCheck aria-hidden className="size-4" />
            {NOTICES[notice]}
          </p>
        ) : null}

        <div className="rounded-xl border bg-surface p-4">
          <div className="flex flex-wrap items-center gap-2">
            <h1 id="price-title" className="min-w-0 text-xl font-bold [overflow-wrap:anywhere]">
              <Link href={`/admin/products/${record.productId}`} className="underline-offset-4 hover:underline">
                {record.productName}
              </Link>
            </h1>
            <PriceTypeTag record={record} />
            <PriceStateBadge state={record.state} />
          </div>
          <div className="mt-2">
            <PriceAmounts record={record} large />
          </div>
          <PriceFacts record={record} />
          <p className="mt-2 text-xs text-muted-foreground">
            {formatKstDateTime(record.publishedAt)} 게시{record.createdByName ? ` · ${record.createdByName}` : ""}
          </p>
          {record.state === "SUPERSEDED" ? (
            <p className="mt-3 rounded-lg bg-muted px-3 py-2 text-sm">
              이 기록은 {record.supersededAt ? formatKstDateTime(record.supersededAt) : ""}에 정정됐어요.{" "}
              {latest && latest.id !== record.id ? (
                <Link href={`/admin/prices/${latest.id}`} className="font-medium underline underline-offset-4">
                  현재 가격 보기
                </Link>
              ) : null}
            </p>
          ) : null}
          {record.state === "REVOKED" ? (
            <p className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-900">
              {record.revokedAt ? `${formatKstDateTime(record.revokedAt)} 철회` : "철회됨"}
              {record.revokeReason ? ` · 사유: ${record.revokeReason}` : ""}
              <span className="block text-xs">철회한 가격은 정정할 수 없어요. 다시 올리려면 새 가격으로 입력해 주세요.</span>
            </p>
          ) : null}
        </div>

        {record.state === "CURRENT" ? (
          <PriceActionsPanel
            record={record}
            product={spec?.ok ? spec.value : null}
            context={context?.ok ? context.value : null}
          />
        ) : null}

        {chain.length > 1 ? <ChainHistory chain={chain} currentId={record.id} /> : null}
      </section>
    </AdminShell>
  );
}

/** 정정 이력: 같은 체인 전체(오래된 순). 지금 보고 있는 기록은 aria-current로 표시. */
function ChainHistory({ chain, currentId }: { chain: PriceRecord[]; currentId: string }) {
  return (
    <section aria-labelledby="chain-title" className="flex flex-col gap-2">
      <h2 id="chain-title" className="text-lg font-bold">
        정정 이력 <span className="text-sm font-normal text-muted-foreground">(오래된 순, {chain.length}건)</span>
      </h2>
      <ol className="flex flex-col gap-2">
        {chain.map((entry, index) => {
          const here = entry.id === currentId;
          return (
            <li
              key={entry.id}
              aria-current={here ? "true" : undefined}
              className={cn("rounded-xl border p-3", here ? "border-primary bg-accent/40" : "bg-surface")}
            >
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span className="font-bold">{index + 1}.</span>
                <PriceStateBadge state={entry.state} />
                <PriceTypeTag record={entry} />
                {here ? (
                  <span className="text-xs font-semibold">지금 보는 기록</span>
                ) : (
                  <Link href={`/admin/prices/${entry.id}`} className="text-xs font-medium underline underline-offset-4">
                    이 기록 보기
                  </Link>
                )}
              </div>
              <div className="mt-1">
                <PriceAmounts record={entry} />
              </div>
              <PriceFacts record={entry} showProduct={false} />
            </li>
          );
        })}
      </ol>
    </section>
  );
}
