import { searchHref, type SearchConditions } from "@/lib/consumer/search";

export const RESULTS_HEADING_ID = "search-results";

/**
 * 가격비교 화면 안에서 조건을 바꾼다. 지역·카테고리는 그대로라 서버에 화면을 다시 묻지 않고 주소만 바꾼다
 * (Next가 history.pushState를 useSearchParams에 이어 준다). 같은 조건이면 기록을 늘리지 않는다.
 */
export function openSearch(conditions: SearchConditions, regionCode: string, { focusResults = true } = {}) {
  const href = searchHref(conditions, regionCode);
  if (href !== window.location.pathname + window.location.search) window.history.pushState(null, "", href);
  if (!focusResults) return;
  // 누른 버튼이 사라져도 위치를 잃지 않고, 휴대폰에서는 자판이 닫혀 결과가 보인다
  window.scrollTo(0, 0);
  document.getElementById(RESULTS_HEADING_ID)?.focus({ preventScroll: true });
}
