/**
 * 뒤로 왔을 때 보던 자리(T22 리뷰 S2-2). 방문 기록 항목(history.state)에 불러온 개수와 연 항목만 남긴다.
 * 항목마다 따로라 새로 연 목록에는 이어지지 않는다. 가격은 남기지 않고 돌아오면 항상 다시 읽는다.
 */
export type ListPlace = { count: number; opened: string | null };

/** 되살릴 최대 개수. 이보다 뒤에서 연 항목은 자리를 되돌리지 않는다. */
export const PLACE_MAX = 200;

type Loc = Pick<Location, "pathname" | "search">;
type Win = { history: Pick<History, "state" | "replaceState">; location: Loc };

/**
 * `field`는 방문 기록에 쓰는 이름(한 화면에 목록이 둘이면 서로 다르게). `keyOf`는 주소가 가리키는 목록의 key다.
 * 화면이 지금 보여 주는 목록과 주소가 같을 때만 읽고 쓴다(조건이 바뀌는 사이에 다른 항목을 건드리지 않게).
 */
export function createListPlace(field: string, keyOf: (location: Loc) => string | null) {
  return {
    read(key: string, win: Win = window): ListPlace | null {
      const saved = (win.history.state as Record<string, unknown> | null)?.[field] as { key?: unknown; count?: unknown; opened?: unknown } | undefined;
      if (!saved || saved.key !== key || keyOf(win.location) !== key || !Number.isInteger(saved.count) || (saved.count as number) < 1) return null;
      return { count: Math.min(saved.count as number, PLACE_MAX), opened: typeof saved.opened === "string" ? saved.opened : null };
    },
    save(key: string, { count, opened }: ListPlace, win: Win = window): void {
      if (keyOf(win.location) !== key) return;
      // Next가 같은 객체에 둔 값을 지우지 않는다
      win.history.replaceState({ ...(win.history.state as object | null), [field]: { key, count: Math.min(count, PLACE_MAX), opened } }, "");
    },
  };
}

export type ListPlaceStore = ReturnType<typeof createListPlace>;
