/**
 * 관리자 목록의 변경 뒤 상태(리뷰 codex S2-2). 순수 함수라 테스트한다.
 * - 변경된 항목이 현재 필터(활성/비활성, 마트 지역)에 맞지 않으면 목록에서 뺀다
 * - 빠진 행이 있으면 포커스는 그 자리의 다음 행 → 이전 행 → (없으면) 등록 버튼
 * 서버 표시 순서는 이 뒤에 목록을 다시 받아 맞춘다(reloadAction).
 */
import type { ActiveFilter, ItemOf, Resource, Store } from "@/lib/admin/catalog";

export function itemVisible<R extends Resource>(resource: R, item: ItemOf<R>, filter: ActiveFilter, regionId?: string): boolean {
  if (filter === "active" && !item.active) return false;
  if (filter === "inactive" && item.active) return false;
  if (resource === "stores" && regionId && (item as Store).regionId !== regionId) return false;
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
