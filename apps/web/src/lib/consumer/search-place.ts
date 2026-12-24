/** 검색 목록의 보던 자리. 규칙은 list-place.ts */
import { createListPlace } from "@/lib/consumer/list-place";
import { REGION_PARAM, requestedRegion } from "@/lib/consumer/region";
import { readConditions, searchHref } from "@/lib/consumer/search";

export { PLACE_MAX } from "@/lib/consumer/list-place";
export const placeKey = searchHref;

export const { read: readPlace, save: savePlace } = createListPlace("searchPlace", ({ pathname, search }) => {
  const params = new URLSearchParams(search);
  return pathname === "/search" ? searchHref(readConditions(params), requestedRegion(params.get(REGION_PARAM))) : null;
});
