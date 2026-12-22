import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ChevronLeft, CircleCheck, Images } from "lucide-react";

import { AdminShell } from "@/components/admin/admin-shell";
import { ListUnavailable } from "@/components/admin/catalog/catalog-screen";
import { CancelledNotice } from "@/components/admin/collections/cancel-collection";
import { CollectionStatusBadge, CollectionTypeTag } from "@/components/admin/collections/collection-display";
import { RedactionGallery } from "@/components/admin/collections/redaction-gallery";
import { ResumeUploader } from "@/components/admin/collections/resume-uploader";
import { adminGate, fetchFailureScreen } from "@/components/admin/products/admin-page";
import { FailedState, ProcessingState } from "@/components/admin/review/extraction-state";
import { ReviewHistory } from "@/components/admin/review/review-history";
import { ReviewScreen } from "@/components/admin/review/review-screen";
import { COLLECTION_TYPE_LABELS, storageOriginOf, type CollectionStatus } from "@/lib/admin/collections";
import { getCollection, getExtraction, getMatches } from "@/lib/admin/collections-server";
import type { AdminCollection } from "@/lib/admin/collections-types";
import { formatKstDateTime } from "@/lib/admin/kst";
import { getSupabasePublicEnv } from "@/lib/env";

export const metadata: Metadata = { title: "수집 상세" };

/** AI 추출을 시작한 뒤의 상태: 처리 중·실패 안내 또는 검수 화면(T16) */
const EXTRACTION_STATUSES: readonly CollectionStatus[] = ["PROCESSING", "FAILED", "PENDING_REVIEW", "REJECTED", "COMPLETED"];

/** /admin/collections/[id]: 추출 전이면 사진·가림('올리는 중'이면 이어 올리기·취소), 추출 뒤면 상태 안내·검수. */
export default async function CollectionDetailPage({ params, searchParams }: PageProps<"/admin/collections/[id]">) {
  const { id } = await params;
  const path = `/admin/collections/${id}`;
  const blocked = await adminGate(path);
  if (blocked) return blocked;

  const result = await getCollection(id);
  if (!result.ok && result.status === 404) notFound();
  const failure = fetchFailureScreen(result.ok ? undefined : result.status, path);
  if (failure) return failure;
  if (!result.ok) {
    return (
      <AdminShell signedIn section="collections">
        <ListUnavailable retryHref={path} title="수집을 불러오지 못했어요" />
      </AdminShell>
    );
  }
  const collection = result.value;
  if (EXTRACTION_STATUSES.includes(collection.status)) return <ExtractionView collection={collection} path={path} />;
  const query = await searchParams;
  const justUploaded = query.uploaded === "1" && collection.status === "UPLOADED";
  // 취소 직후의 삭제 결과(취소 응답 objects_deleted). 직접 연 상세에서는 모른다
  const cancelledResult = query.cancelled === "deleted" || query.cancelled === "pending" ? query.cancelled : null;

  return (
    <AdminShell signedIn section="collections">
      <section aria-labelledby="collection-title" className="mx-auto flex w-full max-w-3xl flex-col gap-5">
        <Link href="/admin/collections" className="inline-flex items-center gap-1 self-start text-sm text-muted-foreground underline-offset-4 hover:underline">
          <ChevronLeft aria-hidden className="size-4" />
          수집 목록
        </Link>
        {justUploaded ? (
          <p role="status" className="flex items-center gap-2 rounded-lg border bg-accent p-3 text-sm font-medium">
            <CircleCheck aria-hidden className="size-4 text-primary" />
            모든 사진을 올렸어요.
          </p>
        ) : null}
        <header className="flex flex-col gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <h1 id="collection-title" className="text-2xl font-bold [overflow-wrap:anywhere]">
              {collection.store_name}
            </h1>
            <CollectionTypeTag type={collection.collection_type} />
            <CollectionStatusBadge status={collection.status} />
          </div>
          <CollectionFacts collection={collection} />
        </header>

        {collection.status === "UPLOADING" ? (
          <ResumeUploader key={collection.updated_at} collection={collection} storageOrigin={storageOriginOf(getSupabasePublicEnv()?.url)} />
        ) : collection.status === "CANCELLED" ? (
          <CancelledNotice collectionId={collection.id} result={cancelledResult} />
        ) : (
          <RedactionGallery collection={collection} />
        )}
      </section>
    </AdminShell>
  );
}

async function ExtractionView({ collection, path }: { collection: AdminCollection; path: string }) {
  const [result, matches] = await Promise.all([getExtraction(collection.id), collection.status === "PENDING_REVIEW" ? getMatches(collection.id) : null]);
  const failure = fetchFailureScreen(result.ok ? undefined : result.status, path);
  if (failure) return failure;
  // 두 조회 사이에 상태가 바뀌었으면(만료·되돌리기) 섞어 그리지 않는다
  if (!result.ok || result.value.status !== collection.status) {
    return (
      <AdminShell signedIn section="collections">
        <ListUnavailable retryHref={path} title="검수 정보를 불러오지 못했어요" />
      </AdminShell>
    );
  }
  const extraction = result.value;
  // 상태·시도가 바뀌면 화면 안의 임시 상태(수정·안내)를 버린다
  const key = `${extraction.status}:${extraction.current_attempt_id}`;
  return (
    <AdminShell signedIn section="collections" wide>
      <section aria-labelledby="collection-title" className="flex flex-1 flex-col gap-4">
        <header className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
          <div className="flex flex-wrap items-center gap-3">
            <h1 id="collection-title" className="text-2xl font-bold">
              {COLLECTION_TYPE_LABELS[collection.collection_type]} 검수
            </h1>
            <CollectionStatusBadge status={extraction.status} />
            <span className="text-sm [overflow-wrap:anywhere]">{collection.store_name}</span>
          </div>
          <div className="flex flex-wrap items-center gap-x-6 gap-y-1 text-sm text-muted-foreground">
            <span className="inline-flex items-center gap-1">
              <Images aria-hidden className="size-4" />
              이미지 {collection.image_count}장
            </span>
            {extraction.extraction_model ? <span>추출 모델 {extraction.extraction_model}</span> : null}
            <Link href="/admin/collections" className="inline-flex items-center gap-1 underline-offset-4 hover:underline">
              <ChevronLeft aria-hidden className="size-4" />
              수집 목록
            </Link>
          </div>
        </header>
        {extraction.status === "PROCESSING" ? (
          <ProcessingState />
        ) : extraction.status === "FAILED" ? (
          <FailedState key={key} extraction={extraction} />
        ) : (
          <>
            <ReviewScreen key={key} collection={collection} extraction={extraction} initialMatches={matches} />
            <ReviewHistory collectionId={collection.id} />
          </>
        )}
      </section>
    </AdminShell>
  );
}

function CollectionFacts({ collection }: { collection: AdminCollection }) {
  const facts: [string, string][] = [
    // 올리는 중의 확인 장수는 이어 올리기의 진행 표시(같은 상태에서 계산)에만 둔다
    ["사진", `${collection.image_count}장`],
    ["만든 시각", formatKstDateTime(collection.created_at) ?? "확인 불가"],
  ];
  if (collection.uploaded_at) facts.push(["올린 시각", formatKstDateTime(collection.uploaded_at) ?? "확인 불가"]);
  if (collection.cancelled_at) facts.push(["취소한 시각", formatKstDateTime(collection.cancelled_at) ?? "확인 불가"]);
  if (collection.created_by_name) facts.push(["올린 사람", collection.created_by_name]);
  return (
    <dl className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-muted-foreground">
      {facts.map(([term, value]) => (
        <div key={term} className="flex gap-1">
          <dt>{term}</dt>
          <dd className="text-foreground">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
