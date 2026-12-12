import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ChevronLeft, CircleCheck } from "lucide-react";

import { AdminShell } from "@/components/admin/admin-shell";
import { ListUnavailable } from "@/components/admin/catalog/catalog-screen";
import { adminGate, fetchFailureScreen } from "@/components/admin/products/admin-page";
import { PeriodBadge, PromotionBadges } from "@/components/admin/prices/promotion-display";
import { ConfirmPeriod, PromotionEdit } from "@/components/admin/prices/promotion-manage";
import { formatKstDateTime } from "@/lib/admin/kst";
import { SOURCE_TYPE_LABELS } from "@/lib/admin/prices";
import { getPromotion } from "@/lib/admin/prices-server";

export const metadata: Metadata = { title: "행사 상세" };

/** /admin/promotions/[id]: 행사 정보, 이름·설명 수정, 활성 전환, 기간 확정(기간 모름만). 기간 확정 전후 행사를 서로 잇는다. */
export default async function PromotionDetailPage({ params, searchParams }: PageProps<"/admin/promotions/[id]">) {
  const { id } = await params;
  const path = `/admin/promotions/${id}`;
  const blocked = await adminGate(path);
  if (blocked) return blocked;

  const result = await getPromotion(id);
  if (!result.ok && result.status === 404) notFound();
  const failure = fetchFailureScreen(result.ok ? undefined : result.status, path);
  if (failure) return failure;
  if (!result.ok) {
    return (
      <AdminShell signedIn section="promotions">
        <ListUnavailable retryHref={path} title="행사를 불러오지 못했어요" />
      </AdminShell>
    );
  }
  const promotion = result.value;
  const query = await searchParams;
  const confirmed = typeof query.confirmed === "string" && /^[0-9]{1,6}$/.test(query.confirmed) ? query.confirmed : null;
  const created = query.created === "1";
  const unknownPeriod = !promotion.validFrom && !promotion.validUntil;

  return (
    <AdminShell signedIn section="promotions">
      <section aria-labelledby="promotion-title" className="mx-auto flex w-full max-w-2xl flex-col gap-4">
        <Link
          href={`/admin/promotions?store_id=${promotion.storeId}`}
          className="inline-flex items-center gap-1 self-start text-sm text-muted-foreground underline-offset-4 hover:underline"
        >
          <ChevronLeft aria-hidden className="size-4" />
          {promotion.storeName} 행사 목록
        </Link>
        {created || confirmed ? (
          <p role="status" className="flex items-center gap-2 rounded-lg border border-primary/30 bg-accent px-3 py-2 text-sm font-medium text-primary">
            <CircleCheck aria-hidden className="size-4 shrink-0" />
            {confirmed ? `기간을 확정했어요. 현재 가격 ${confirmed}개를 새 기간으로 정정했어요.` : "행사를 등록했어요."}
          </p>
        ) : null}

        <div className="rounded-xl border bg-surface p-4">
          <div className="flex flex-wrap items-center gap-2">
            <h1 id="promotion-title" className="min-w-0 text-xl font-bold [overflow-wrap:anywhere]">
              {promotion.title}
            </h1>
            <PromotionBadges promotion={promotion} />
          </div>
          <div className="mt-2">
            <PeriodBadge promotion={promotion} />
          </div>
          {promotion.description ? <p className="mt-2 text-sm whitespace-pre-line [overflow-wrap:anywhere]">{promotion.description}</p> : null}
          <dl className="mt-3 grid gap-x-4 gap-y-1 text-sm text-muted-foreground sm:grid-cols-[auto_1fr]">
            <dt>마트</dt>
            <dd className="font-medium text-foreground">{promotion.storeName}</dd>
            <dt>출처</dt>
            <dd className="font-medium text-foreground [overflow-wrap:anywhere]">
              {SOURCE_TYPE_LABELS[promotion.sourceType]} · {promotion.sourceLabel}
            </dd>
            <dt>현재 가격</dt>
            <dd className="font-medium text-foreground">
              {promotion.currentPriceCount}개{" "}
              <Link href={`/admin/prices?store_id=${promotion.storeId}&promotion_id=${promotion.id}`} className="underline underline-offset-4">
                가격 보기
              </Link>
            </dd>
            <dt>등록</dt>
            <dd>{formatKstDateTime(promotion.createdAt)}</dd>
          </dl>
          {promotion.replacedById ? (
            <p className="mt-3 rounded-lg bg-muted px-3 py-2 text-sm">
              기간 확정으로 새 행사로 대체됐어요.{" "}
              <Link href={`/admin/promotions/${promotion.replacedById}`} className="font-medium underline underline-offset-4">
                새 행사 보기
              </Link>
            </p>
          ) : null}
          {promotion.replacesId ? (
            <p className="mt-3 rounded-lg bg-muted px-3 py-2 text-sm">
              기간 모름 행사의 기간을 확정해 만든 행사예요.{" "}
              <Link href={`/admin/promotions/${promotion.replacesId}`} className="font-medium underline underline-offset-4">
                이전 행사 보기
              </Link>
            </p>
          ) : null}
        </div>

        <PromotionEdit key={promotion.updatedAt} promotion={promotion} />
        {unknownPeriod && !promotion.replacedById ? <ConfirmPeriod promotion={promotion} /> : null}
      </section>
    </AdminShell>
  );
}
