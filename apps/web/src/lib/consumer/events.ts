/** 할인·행사·마트 화면의 주소와 보던 자리. 조건은 주소가 유일한 기준이다. */
import { createListPlace } from "@/lib/consumer/list-place";
import { REGION_PARAM, requestedRegion, withRegion } from "@/lib/consumer/region";

export const STORE_PARAM = "store";

export const eventsHref = (store: string, regionCode: string) =>
  withRegion(store ? `/events?${new URLSearchParams({ [STORE_PARAM]: store })}` : "/events", regionCode);
export const eventHref = (id: string, regionCode: string) => withRegion(`/events/${encodeURIComponent(id)}`, regionCode);
export const storeHref = (id: string, regionCode: string) => withRegion(`/stores/${encodeURIComponent(id)}`, regionCode);

/** 주소가 가리키는 목록. 지역·마트가 같으면 표기가 달라도 같은 값이다. */
export function hrefOf({ pathname, search }: Pick<Location, "pathname" | "search">): string {
  const params = new URLSearchParams(search);
  const region = requestedRegion(params.get(REGION_PARAM));
  return pathname === "/events" ? eventsHref(params.get(STORE_PARAM) ?? "", region) : withRegion(pathname, region);
}

export const eventsPlace = createListPlace("eventsPlace", hrefOf);
export const eventPlace = createListPlace("eventPlace", hrefOf);
export const storeDealsPlace = createListPlace("storeDealsPlace", hrefOf);
export const storePricesPlace = createListPlace("storePricesPlace", hrefOf);

// ───────────────────────────── 앱 안에서 연 화면(행사·마트 상세, 스캔) ─────────────────────────────

const FIELD = "openedInApp";
/** 방금 누른 링크. 화면이 바뀌면 그 화면이 자기 방문 기록에 옮겨 적는다 */
let opening: string | null = null;

type Win = { history: Pick<History, "state" | "replaceState">; location: Pick<Location, "pathname"> };

export const openDetail = (href: string) => void (opening = href.split("?")[0]!);

/** 앱 안의 링크로 연 화면인지. 새로고침해도 남고, 주소로 직접 연 화면에는 없다. */
export const cameFromApp = (win: Win = window) => (win.history.state as Record<string, unknown> | null)?.[FIELD] === win.location.pathname;

export function keepOpened(win: Win = window): void {
  const path = win.location.pathname;
  if (opening === path) win.history.replaceState({ ...(win.history.state as object | null), [FIELD]: path }, "");
  opening = null;
}
