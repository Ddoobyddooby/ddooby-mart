import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ChevronLeft, CircleCheck, Download } from "lucide-react";

import { AdminShell } from "@/components/admin/admin-shell";
import { ListUnavailable } from "@/components/admin/catalog/catalog-screen";
import { CancelledNotice } from "@/components/admin/collections/cancel-collection";
import { CollectionStatusBadge, CollectionTypeTag } from "@/components/admin/collections/collection-display";
import { ResumeUploader } from "@/components/admin/collections/resume-uploader";
import { adminGate, fetchFailureScreen } from "@/components/admin/products/admin-page";
import { contentHref, formatBytes, storageOriginOf } from "@/lib/admin/collections";
import { getCollection } from "@/lib/admin/collections-server";
import type { AdminCollection, AdminCollectionImage } from "@/lib/admin/collections-types";
import { formatKstDateTime } from "@/lib/admin/kst";
import { getSupabasePublicEnv } from "@/lib/env";

export const metadata: Metadata = { title: "수집 상세" };

/** /admin/collections/[id]: 수집 정보 + 보기용 사진. '올리는 중'이면 이어 올리기·취소. */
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
          <ImageGallery collection={collection} />
        )}
      </section>
    </AdminShell>
  );
}

function CollectionFacts({ collection }: { collection: AdminCollection }) {
  const facts: [string, string][] = [
    ["사진", collection.status === "UPLOADING" ? `${collection.verified_count}/${collection.image_count}장 확인` : `${collection.image_count}장`],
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

/** 보기용 파생본(메타데이터 제거, JPEG)만 화면에 그린다. 원본은 내려받기 링크로만(위치 정보가 있을 수 있음). */
function ImageGallery({ collection }: { collection: AdminCollection }) {
  const images = (collection.images ?? []).filter((image) => image.status === "VERIFIED");
  return (
    <ol className="grid gap-4 sm:grid-cols-2" aria-label="사진">
      {images.map((image) => (
        <GalleryItem key={image.id} collectionId={collection.id} image={image} />
      ))}
    </ol>
  );
}

function GalleryItem({ collectionId, image }: { collectionId: string; image: AdminCollectionImage }) {
  const display = contentHref(collectionId, image.id, "display");
  const original = contentHref(collectionId, image.id, "original");
  return (
    <li className="flex flex-col gap-2 rounded-xl border bg-surface p-3">
      {display ? (
        <a href={display} target="_blank" rel="noopener" className="block overflow-hidden rounded-lg border bg-muted">
          {/* eslint-disable-next-line @next/next/no-img-element -- 관리자 전용 이미지(같은 출처 프록시, no-store)는 next/image 최적화·캐시를 거치지 않는다 */}
          <img src={display} alt={`${image.position}번 사진`} loading="lazy" className="max-h-[480px] w-full object-contain" />
        </a>
      ) : null}
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <span className="font-bold">{image.position}번</span>
        <span className="text-muted-foreground">
          {[image.format, image.width && image.height ? `${image.width}×${image.height}` : null, image.byte_size ? formatBytes(image.byte_size) : null].filter(Boolean).join(" · ")}
        </span>
      </div>
      {original ? (
        <a href={original} download className="inline-flex items-center gap-1 self-start text-sm font-medium underline underline-offset-4">
          <Download aria-hidden className="size-4" />
          원본 내려받기
        </a>
      ) : null}
    </li>
  );
}
