/**
 * 관리자 목록의 변경 뒤 상태(리뷰 codex S2-2). 순수 함수라 테스트한다.
 * - 변경된 항목이 현재 필터(활성/비활성, 마트 지역·상품군 카테고리)에 맞지 않으면 목록에서 뺀다
 * - 빠진 행이 있으면 포커스는 그 자리의 다음 행 → 이전 행 → (없으면) 등록 버튼
 * 서버 표시 순서는 이 뒤에 목록을 다시 받아 맞춘다(reloadAction).
 */
import { scopeOf, type ActiveFilter, type ItemOf, type Page, type Resource } from "@/lib/admin/catalog";

/** scopeId: 마트 지역 필터 또는 상품군 카테고리 필터(SCOPE_PARAM). */
export function itemVisible<R extends Resource>(resource: R, item: ItemOf<R>, filter: ActiveFilter, scopeId?: string): boolean {
  if (filter === "active" && !item.active) return false;
  if (filter === "inactive" && item.active) return false;
  if (scopeId && scopeOf(resource, item) !== scopeId) return false;
  return true;
}

export type UpdateResult<T> = { items: T[]; removedIndex: number | null };

/** 같은 id 항목을 바꾸고, 보이지 않게 됐으면 뺀다. 목록에 없던 항목은 무시. */
export function applyUpdate<T extends { id: string }>(items: T[], updated: T, visible: boolean): UpdateResult<T> {
  const index = items.findIndex((entry) => entry.id === updated.id);
  if (index === -1) return { items, removedIndex: null };
  if (!visible) return { items: [...items.slice(0, index), ...items.slice(index + 1)], removedIndex: index };
  return { items: items.map((entry, i) => (i === index ? updated : entry)), removedIndex: null };
}

/** 행이 빠진 뒤 포커스할 행 id: 같은 자리(원래 다음 행) → 이전 행 → null(등록 버튼). */
export function focusAfterRemoval(ids: string[], removedIndex: number): string | null {
  return ids[removedIndex] ?? ids[removedIndex - 1] ?? null;
}

export type FocusRequest = { kind: "row"; id: string; action: "edit" | "toggle" } | { kind: "create" };

/** 변경 뒤 포커스 대상. 행이 남았으면 그 행의 같은 버튼, 빠졌으면 인접 행의 '수정' 버튼, 행이 없으면 등록 버튼. */
export function focusAfterUpdate(result: UpdateResult<{ id: string }>, updatedId: string, action: "edit" | "toggle"): FocusRequest {
  if (result.removedIndex === null) return { kind: "row", id: updatedId, action };
  const next = focusAfterRemoval(result.items.map((entry) => entry.id), result.removedIndex);
  return next ? { kind: "row", id: next, action: "edit" } : { kind: "create" };
}

/**
 * 목록을 다시 받은 뒤 포커스 대상 확인(리뷰 codex S2-R2). 이름·정렬 변경으로 대상 행이 표시 범위(펼친 개수) 밖으로
 * 밀려나도 포커스가 본문으로 떨어지지 않게: 대상이 남았으면 그대로, 없으면 원래 자리의 다음 행 → 이전 행의 '수정' →
 * 등록 버튼.
 */
export function focusAfterReload(prevIds: string[], nextIds: string[], request: FocusRequest | null): FocusRequest | null {
  if (!request || request.kind === "create") return request;
  if (nextIds.includes(request.id)) return request;
  const index = Math.max(prevIds.indexOf(request.id), 0);
  const fallback = nextIds[index] ?? nextIds[index - 1] ?? nextIds[nextIds.length - 1];
  return fallback ? { kind: "row", id: fallback, action: "edit" } : { kind: "create" };
}

/** 변경한 항목이 필터에는 맞지만 다시 받은 표시 범위에 없으면 정렬로 뒤쪽에 밀려난 것. */
export function movedOutOfRange(updatedId: string, stillVisible: boolean, nextIds: string[]): boolean {
  return stillVisible && !nextIds.includes(updatedId);
}

/**
 * 받은 페이지를 ID로 합친다(리뷰 codex S2-R4). 같은 ID가 다시 오면 앞서 받은 행을 지우고 새로 받은 값을 새 위치에 둔다.
 * 근거: 커서는 발급 당시 경계를 유지하므로, 두 페이지 사이에 이름이 정렬상 뒤로 바뀐 행은 다음 페이지에 다시 나온다.
 * 나중에 받은 쪽이 최신 값이고 위치도 지금 정렬 순서에 맞으므로 그것만 남긴다(ID당 한 행).
 */
export function mergeById<T extends { id: string }>(items: T[], incoming: T[]): T[] {
  const ids = new Set(incoming.map((item) => item.id));
  const kept = items.filter((item) => !ids.has(item.id));
  const seen = new Set<string>();
  const added = incoming.filter((item) => !seen.has(item.id) && Boolean(seen.add(item.id)));
  return [...kept, ...added];
}

export type PageFetchResult<T, E> = { ok: true; page: Page<T> } | { ok: false; error: E };

export type CollectResult<T, E> = { ok: true; page: Page<T>; complete: boolean } | { ok: false; error: E };

/**
 * 펼쳐 둔 개수(target)만큼 처음부터 다시 받는다. 고유 행 수가 target에 이르거나 마지막 페이지가 나오면 멈추고,
 * 같은 행이 되풀이되는 응답에도 끝나도록 maxPages를 넘지 않는다. 다음 '더 보기' 커서는 마지막으로 받은 페이지의 것.
 *
 * complete=false(리뷰 codex S2-R4 15쪽 상한): 목표 미달·마지막 페이지 아님 상태로 상한에 닿았다. 이때 받은 결과는
 * 펼친 행 일부가 빠져 있을 수 있으므로 화면은 쓰지 않는다(resolveReload).
 */
export async function collectPages<T extends { id: string }, E>(
  fetchPage: (cursor: string | undefined, limit: number) => Promise<PageFetchResult<T, E>>,
  target: number,
  options: { pageSize: number; maxPages: number },
): Promise<CollectResult<T, E>> {
  let items: T[] = [];
  let cursor: string | undefined;
  for (let pageNo = 1; ; pageNo++) {
    const result = await fetchPage(cursor, Math.max(1, Math.min(target - items.length, options.pageSize)));
    if (!result.ok) return result;
    items = mergeById(items, result.page.items);
    const next = result.page.nextCursor;
    if (!next || items.length >= target) return { ok: true, page: { items, nextCursor: next }, complete: true };
    if (pageNo >= options.maxPages) return { ok: true, page: { items, nextCursor: next }, complete: false };
    cursor = next;
  }
}

export type ReloadOutcome<T> = { items: T[]; cursor: string | null; focus: FocusRequest | null; notice: "partial" | "moved" | null };

/**
 * 재적재 결과를 화면 상태로(리뷰 codex S2-R4, 수정 6차). current는 방금 바꾼 행을 이미 반영한 화면 목록과 기존 커서.
 * - 완료: 받은 목록·커서로 바꾸고, 포커스 대상이 빠졌으면 인접 행. 바꾼 행이 필터에 남았는데 범위 밖이면 "moved"
 * - 미완료: 받은 결과를 버리고 current(펼침 상태·기존 next_cursor)와 포커스 요청을 그대로 둔다. 데이터를 잃지 않는다. "partial"
 */
export function resolveReload<T extends { id: string }>(
  current: { items: T[]; cursor: string | null },
  result: { page: Page<T>; complete: boolean },
  request: FocusRequest | null,
  prevIds: string[],
  track?: { id: string; visible: boolean },
): ReloadOutcome<T> {
  if (!result.complete) return { items: current.items, cursor: current.cursor, focus: request, notice: "partial" };
  const nextIds = result.page.items.map((entry) => entry.id);
  return {
    items: result.page.items,
    cursor: result.page.nextCursor,
    focus: focusAfterReload(prevIds, nextIds, request),
    notice: track && movedOutOfRange(track.id, track.visible, nextIds) ? "moved" : null,
  };
}
