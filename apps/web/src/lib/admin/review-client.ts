/** 브라우저에서 부르는 검수·추출 복구 API(같은 출처 프록시, contract 5.8.5·5.12.2). */
import type { Schema } from "@ddooby-mart/api-client";

import { BAD_ID, call, type CallResult } from "@/lib/admin/collections-client";
import { isUuid } from "@/lib/admin/catalog";
import { parseApproved, parseExtraction, parseItem, parseMatches, type Extraction, type ItemPatch, type MatchMap, type ReviewItem } from "@/lib/admin/review";

export type ItemAction = "hold" | "reject" | "reopen";

export type ReviewApi = {
  extraction(collectionId: string): Promise<CallResult<Extraction>>;
  matches(collectionId: string): Promise<CallResult<MatchMap>>;
  updateItem(collectionId: string, itemId: string, body: ItemPatch): Promise<CallResult<ReviewItem>>;
  /** 보류·반려·되돌리기. version은 화면이 본 값 */
  transition(collectionId: string, item: Pick<ReviewItem, "id" | "version">, action: ItemAction): Promise<CallResult<ReviewItem>>;
  /** 전부 승인하거나 하나도 바꾸지 않는다. 승인 = 검수 확정, 공개 아님(BR-005) */
  approve(collectionId: string, items: Pick<ReviewItem, "id" | "version">[]): Promise<CallResult<ReviewItem[]>>;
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
    updateItem: (id, itemId, body) => guarded([id, itemId], () => call(fetchImpl, "PATCH", `/${id}/items/${itemId}`, parseItem, body)),
    transition: (id, item, action) =>
      guarded([id, item.id], () => call(fetchImpl, "POST", `/${id}/items/${item.id}/${action}`, parseItem, { version: item.version } satisfies Schema<"ItemVersion">)),
    approve: (id, items) =>
      guarded([id], () =>
        call(fetchImpl, "POST", `/${id}/items/approve`, parseApproved, { items: items.map(({ id: itemId, version }) => ({ id: itemId, version })) } satisfies Schema<"ItemsApprove">),
      ),
    rejectCollection: (id) => guarded([id], () => call(fetchImpl, "POST", `/${id}/reject`, parseExtraction)),
    startExtraction: (id) => guarded([id], () => call(fetchImpl, "POST", `/${id}/extraction`, parseExtraction)),
    recover: (id, action, attemptId) =>
      guarded([id], () => call(fetchImpl, "POST", `/${id}/extraction/${action}`, parseExtraction, { attempt_id: attemptId } satisfies Schema<"AttemptRef">)),
  };
}

export type ApproveTarget = { item: ReviewItem; preselected: string | null };
export type ApproveOutcome = { changed: ReviewItem[]; failed: Extract<CallResult<never>, { ok: false }> | null; /** 상품 확정 단계에서 막힌 품목 */ failedItemId?: string };

/**
 * 고른 품목 승인. '미리 선택' 상품은 먼저 확정(PATCH)하고 새 version으로 한 번에 승인한다.
 * 중간에 실패하면 멈춘다: 그때까지 확정한 상품은 남고(changed) 승인된 품목은 없다.
 * shortcut: 확정은 품목마다 요청 1번(수집 행을 잠가 순서대로), 수백 건 승인이 느리면 승인 API에 상품을 함께 받는다.
 */
export async function approveWithPreselected(api: Pick<ReviewApi, "updateItem" | "approve">, collectionId: string, targets: ApproveTarget[]): Promise<ApproveOutcome> {
  const changed: ReviewItem[] = [];
  const ready: ReviewItem[] = [];
  for (const { item, preselected } of targets) {
    if (preselected === null) {
      ready.push(item);
      continue;
    }
    const result = await api.updateItem(collectionId, item.id, { version: item.version, matched_product_id: preselected });
    if (!result.ok) return { changed, failed: result, failedItemId: item.id };
    changed.push(result.data);
    ready.push(result.data);
  }
  const approved = await api.approve(collectionId, ready);
  return approved.ok ? { changed: approved.data, failed: null } : { changed, failed: approved };
}
