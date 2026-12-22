/** 브라우저에서 부르는 검수·추출 복구 API(같은 출처 프록시, contract 5.8.5·5.12.2·5.13.1). */
import type { Schema } from "@ddooby-mart/api-client";

import { BAD_ID, call, type CallResult } from "@/lib/admin/collections-client";
import { isUuid } from "@/lib/admin/catalog";
import { parseReviewLogPage, type ReviewLogPage } from "@/lib/admin/review-log";
import { parseExtraction, parseItem, parseItemList, parseMatches, type ApproveRef, type Extraction, type ItemPatch, type ItemRef, type MatchMap, type PublishBody, type ReviewItem } from "@/lib/admin/review";

export type ItemAction = "hold" | "reject" | "reopen";

export type ReviewApi = {
  extraction(collectionId: string): Promise<CallResult<Extraction>>;
  matches(collectionId: string): Promise<CallResult<MatchMap>>;
  /** 검수 이력(최신순, contract 5.15) */
  reviewLogs(collectionId: string, cursor?: string): Promise<CallResult<ReviewLogPage>>;
  updateItem(collectionId: string, itemId: string, body: ItemPatch): Promise<CallResult<ReviewItem>>;
  /** 보류·반려·되돌리기. version은 화면이 본 값 */
  transition(collectionId: string, item: Pick<ReviewItem, "id" | "version">, action: ItemAction): Promise<CallResult<ReviewItem>>;
  /** 체크할 때 본 상품을 확정하고 승인한다. 전부 하거나 하나도 바꾸지 않는다. 승인 = 검수 확정, 공개 아님(BR-005) */
  approve(collectionId: string, items: ApproveRef[]): Promise<CallResult<ReviewItem[]>>;
  /** 승인한 품목을 가격 기록으로 만든다. 전부 하거나 하나도 만들지 않는다 */
  publish(collectionId: string, body: PublishBody): Promise<CallResult<ReviewItem[]>>;
  /** 검수 완료. rejectItems = 함께 반려할 남은 품목 전부(화면이 본 version) */
  complete(collectionId: string, rejectItems: ItemRef[]): Promise<CallResult<Extraction>>;
  rejectCollection(collectionId: string): Promise<CallResult<Extraction>>;
  /** 추출 시작(UPLOADED → PROCESSING). 본문 없음 */
  startExtraction(collectionId: string): Promise<CallResult<Extraction>>;
  /** attemptId = 화면이 본 current_attempt_id 그대로(없으면 null). 다르면 409 attempt_mismatch */
  recover(collectionId: string, action: "retry" | "revert", attemptId: string | null): Promise<CallResult<Extraction>>;
};

export function createReviewApi(fetchImpl: Parameters<typeof call>[0] = (input, init) => fetch(input, init)): ReviewApi {
  const guarded = <T>(ids: string[], run: () => Promise<CallResult<T>>): Promise<CallResult<T>> => (ids.every(isUuid) ? run() : Promise.resolve(BAD_ID));
  return {
    extraction: (id) => guarded([id], () => call(fetchImpl, "GET", `/${id}/extraction`, parseExtraction)),
    matches: (id) => guarded([id], () => call(fetchImpl, "GET", `/${id}/matches`, parseMatches)),
    reviewLogs: (id, cursor) => guarded([id], () => call(fetchImpl, "GET", `/${id}/review-logs?${new URLSearchParams({ limit: "20", ...(cursor ? { cursor } : {}) })}`, parseReviewLogPage)),
    updateItem: (id, itemId, body) => guarded([id, itemId], () => call(fetchImpl, "PATCH", `/${id}/items/${itemId}`, parseItem, body)),
    transition: (id, item, action) =>
      guarded([id, item.id], () => call(fetchImpl, "POST", `/${id}/items/${item.id}/${action}`, parseItem, { version: item.version } satisfies Schema<"ItemVersion">)),
    approve: (id, items) => guarded([id], () => call(fetchImpl, "POST", `/${id}/items/approve`, parseItemList, { items } satisfies Schema<"ItemsApprove">)),
    publish: (id, body) => guarded([id], () => call(fetchImpl, "POST", `/${id}/items/publish`, parseItemList, body)),
    complete: (id, items) => guarded([id], () => call(fetchImpl, "POST", `/${id}/complete`, parseExtraction, { reject_items: items } satisfies Schema<"CollectionComplete">)),
    rejectCollection: (id) => guarded([id], () => call(fetchImpl, "POST", `/${id}/reject`, parseExtraction)),
    startExtraction: (id) => guarded([id], () => call(fetchImpl, "POST", `/${id}/extraction`, parseExtraction)),
    recover: (id, action, attemptId) =>
      guarded([id], () => call(fetchImpl, "POST", `/${id}/extraction/${action}`, parseExtraction, { attempt_id: attemptId } satisfies Schema<"AttemptRef">)),
  };
}
