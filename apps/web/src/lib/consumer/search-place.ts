/**
 * 뒤로 왔을 때 보던 자리(T22 리뷰 S2-2). 방문 기록 항목(history.state)에 불러온 개수와 연 상품만 남긴다.
 * 항목마다 따로라 새 검색에는 이어지지 않는다. 가격은 남기지 않고 돌아오면 항상 다시 읽는다.
 */
import { REGION_PARAM, requestedRegion } from "@/lib/consumer/region";
import { readConditions, searchHref, type SearchConditions } from "@/lib/consumer/search";

export type SearchPlace = { count: number; opened: string | null };

/** 되살릴 최대 개수. 이보다 뒤에서 연 상품은 자리를 되돌리지 않는다. */
export const PLACE_MAX = 200;
const FIELD = "searchPlace";

type Win = { history: Pick<History, "state" | "replaceState">; location: Pick<Location, "pathname" | "search"> };

/** 화면이 지금 보여 주는 조건과 주소가 같을 때만 읽고 쓴다(조건이 바뀌는 사이에 다른 항목을 건드리지 않게). */
function isCurrent(key: string, { location }: Win): boolean {
  const params = new URLSearchParams(location.search);
  return location.pathname === "/search" && searchHref(readConditions(params), requestedRegion(params.get(REGION_PARAM))) === key;
}

export const placeKey = (conditions: SearchConditions, regionCode: string) => searchHref(conditions, regionCode);

export function readPlace(key: string, win: Win = window): SearchPlace | null {
  const saved = (win.history.state as Record<string, unknown> | null)?.[FIELD] as { key?: unknown; count?: unknown; opened?: unknown } | undefined;
  if (!saved || saved.key !== key || !isCurrent(key, win) || !Number.isInteger(saved.count) || (saved.count as number) < 1) return null;
  return { count: Math.min(saved.count as number, PLACE_MAX), opened: typeof saved.opened === "string" ? saved.opened : null };
}

export function savePlace(key: string, { count, opened }: SearchPlace, win: Win = window): void {
  if (!isCurrent(key, win)) return;
  // Next가 같은 객체에 둔 값을 지우지 않는다
  win.history.replaceState({ ...(win.history.state as object | null), [FIELD]: { key, count: Math.min(count, PLACE_MAX), opened } }, "");
}
