/** 서버 전용(next/headers 쿠키 사용). 수집(T11) 관리자 API 조회. 클라이언트 컴포넌트에서 가져오지 않는다. */
import { PAGE_LIMIT, isUuid, isValidCursor } from "@/lib/admin/catalog";
import { adminApi } from "@/lib/admin/catalog-server";
import { parseCollection, parseCollectionPage, type CollectionPage } from "@/lib/admin/collections";
import type { AdminCollection, CollectionStatus, CollectionType } from "@/lib/admin/collections-types";
import type { Fetched } from "@/lib/admin/products-server";
import { parseExtraction, parseMatches, type Extraction, type MatchMap } from "@/lib/admin/review";

export type CollectionListQuery = { collectionType?: CollectionType; storeId?: string; status?: CollectionStatus };

export async function listCollections(query: CollectionListQuery, cursor?: string): Promise<Fetched<CollectionPage>> {
  if (cursor !== undefined && !isValidCursor(cursor)) return { ok: false, status: 400 };
  const result = await adminApi({
    method: "GET",
    path: "/api/v1/admin/collections",
    query: {
      collection_type: query.collectionType,
      store_id: query.storeId && isUuid(query.storeId) ? query.storeId : undefined,
      status: query.status,
      limit: String(PAGE_LIMIT),
      cursor,
    },
  });
  if (!result.ok) return { ok: false, status: result.status };
  const page = parseCollectionPage(result.data);
  return page ? { ok: true, value: page } : { ok: false, status: null };
}

export async function getCollection(id: string): Promise<Fetched<AdminCollection>> {
  if (!isUuid(id)) return { ok: false, status: 404 };
  const result = await adminApi({ method: "GET", path: `/api/v1/admin/collections/${id}` });
  if (!result.ok) return { ok: false, status: result.status };
  const collection = parseCollection(result.data);
  return collection && collection.images ? { ok: true, value: collection } : { ok: false, status: null };
}

/** 추출 상태·품목(contract 5.7.5). */
export async function getExtraction(id: string): Promise<Fetched<Extraction>> {
  if (!isUuid(id)) return { ok: false, status: 404 };
  const result = await adminApi({ method: "GET", path: `/api/v1/admin/collections/${id}/extraction` });
  if (!result.ok) return { ok: false, status: result.status };
  const extraction = parseExtraction(result.data);
  return extraction ? { ok: true, value: extraction } : { ok: false, status: null };
}

/** 매칭 추천(contract 5.10). 실패해도 검수는 할 수 있어 null로 준다(화면에서 다시 불러온다). */
export async function getMatches(id: string): Promise<MatchMap | null> {
  if (!isUuid(id)) return null;
  const result = await adminApi({ method: "GET", path: `/api/v1/admin/collections/${id}/matches` });
  return result.ok ? parseMatches(result.data) : null;
}
