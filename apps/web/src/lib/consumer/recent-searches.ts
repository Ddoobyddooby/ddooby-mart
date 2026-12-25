import { isTooLong } from "@/lib/consumer/search";

/**
 * 최근 검색어(localStorage, 이 기기에만). 검색창에서 직접 검색했거나 최근 검색어를 눌렀을 때만 기록한다.
 * 서버로 보내지 않고 주소와 로그에도 목록을 넣지 않는다. 저장소를 쓸 수 없으면 빈 목록이고 검색은 그대로 된다.
 */

export const RECENT_SEARCHES_KEY = "ddooby-mart:recent-searches";
export const RECENT_SEARCHES_MAX = 8;

const clean = (q: string) => q.trim().replace(/\s+/g, " ");
/** 공백과 대소문자만 다른 검색어는 같은 것으로 본다. */
const keyOf = (q: string) => clean(q).toLowerCase();

const without = (list: readonly string[], q: string) => list.filter((item) => keyOf(item) !== keyOf(q));

/** 맨 위에 올린다. 빈 검색어와 너무 긴 검색어는 넣지 않는다. */
export function addSearch(list: readonly string[], q: string): string[] {
  const text = clean(q);
  if (!text || isTooLong(q)) return [...list];
  return [text, ...without(list, text)].slice(0, RECENT_SEARCHES_MAX);
}

/** 저장된 값을 읽는다. 손상됐거나 모양이 다른 값은 버린다. */
export function parseSearches(raw: string | null): string[] {
  let value: unknown;
  try {
    value = JSON.parse(raw ?? "[]");
  } catch {
    return [];
  }
  if (!Array.isArray(value)) return [];
  // 뒤에서부터 넣어 순서, 중복, 개수 규칙을 기록할 때와 같게 맞춘다
  return value.filter((item) => typeof item === "string").reduceRight<string[]>(addSearch, []);
}

export function readSearches(): string[] {
  try {
    return parseSearches(window.localStorage.getItem(RECENT_SEARCHES_KEY));
  } catch {
    return []; // 저장소 차단
  }
}

/** 다른 탭에서 바뀐 값을 덮지 않게 쓰기 직전에 다시 읽고, 실제로 저장된 목록을 돌려준다. */
function update(change: (list: string[]) => string[]): string[] {
  try {
    window.localStorage.setItem(RECENT_SEARCHES_KEY, JSON.stringify(change(readSearches())));
  } catch {
    // 저장소 차단이나 용량 초과. 기록하지 못해도 검색은 막지 않는다
  }
  return readSearches();
}

export const recordSearch = (q: string) => update((list) => addSearch(list, q));
export const forgetSearch = (q: string) => update((list) => without(list, q));
export const forgetAllSearches = () => update(() => []);

/** 비었거나 지금 주소의 검색어 그대로일 때만 보인다. 다른 글자를 입력하는 동안은 숨긴다. */
export const showsSearches = (draft: string, query: string) => (draft.trim() === "" || draft === query) && !isTooLong(draft);
