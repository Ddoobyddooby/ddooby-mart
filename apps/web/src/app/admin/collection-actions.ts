"use server";

import { redirect } from "next/navigation";

import { isUuid, isValidCursor } from "@/lib/admin/catalog";
import { COLLECTION_STATUSES, COLLECTION_TYPES, type CollectionPage } from "@/lib/admin/collections";
import { listCollections, type CollectionListQuery } from "@/lib/admin/collections-server";
import { adminLoginHref } from "@/lib/admin/redirect";

/**
 * 수집 목록 '더 보기'(T11). 액션은 공개 엔드포인트라 인자 형식을 다시 확인한다.
 * 업로드·확인·취소는 화면이 같은 출처 프록시로 직접 부른다(lib/admin/collections-client.ts).
 */
export async function loadMoreCollectionsAction(
  query: CollectionListQuery,
  cursor: string,
): Promise<{ ok: true; page: CollectionPage } | { ok: false; message: string }> {
  const clean: CollectionListQuery = {
    collectionType: (COLLECTION_TYPES as readonly unknown[]).includes(query?.collectionType) ? query.collectionType : undefined,
    storeId: isUuid(query?.storeId) ? query.storeId : undefined,
    status: (COLLECTION_STATUSES as readonly unknown[]).includes(query?.status) ? query.status : undefined,
  };
  if (!isValidCursor(cursor)) return { ok: false, message: "목록을 더 불러오지 못했어요. 화면을 새로 고쳐 주세요." };
  const result = await listCollections(clean, cursor);
  if (!result.ok && result.status === 401) redirect(adminLoginHref("/admin/collections"));
  if (!result.ok) return { ok: false, message: "목록을 더 불러오지 못했어요. 잠시 후 다시 시도해 주세요." };
  return { ok: true, page: result.value };
}
