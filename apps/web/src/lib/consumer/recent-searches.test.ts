import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  RECENT_SEARCHES_KEY,
  addSearch,
  forgetAllSearches,
  forgetSearch,
  parseSearches,
  readSearches,
  recordSearch,
  showsSearches,
} from "./recent-searches";

const LONG = "가".repeat(101);

describe("목록 규칙", () => {
  it("새 검색어를 맨 위에 올리고 9번째부터 버린다", () => {
    const list = ["1", "2", "3", "4", "5", "6", "7", "8", "9"].reduce<string[]>(addSearch, []);
    expect(list).toEqual(["9", "8", "7", "6", "5", "4", "3", "2"]);
  });

  it("공백과 대소문자만 다르면 같은 검색어다. 다시 검색하면 맨 위로 온다", () => {
    expect(addSearch(["감자", "abc 우유"], "  ABC   우유 ")).toEqual(["ABC 우유", "감자"]);
  });

  it("빈 검색어와 100자를 넘는 검색어는 넣지 않는다. 바코드 숫자는 넣는다", () => {
    expect(addSearch(["감자"], "  ")).toEqual(["감자"]);
    expect(addSearch(["감자"], LONG)).toEqual(["감자"]);
    expect(addSearch([], "가".repeat(100))).toHaveLength(1);
    expect(addSearch(["감자"], "8801043014809")).toEqual(["8801043014809", "감자"]);
  });

  it.each([null, "", "{", "null", "3", '"감자"', '{"items":["감자"]}'])("손상됐거나 모양이 다른 값 %j은 빈 목록", (raw) => {
    expect(parseSearches(raw)).toEqual([]);
  });

  it("쓸 수 있는 항목만 순서대로 남긴다", () => {
    expect(parseSearches(JSON.stringify(["감자", 1, null, { q: "x" }, "", LONG, " 감자 ", "양파"]))).toEqual(["감자", "양파"]);
    expect(parseSearches(JSON.stringify([..."abcdefghij"]))).toEqual([..."abcdefgh"]);
  });
});

describe("저장", () => {
  let saved: Map<string, string>;
  const stub = (over: Partial<Storage> = {}) =>
    vi.stubGlobal("window", {
      localStorage: { getItem: (k: string) => saved.get(k) ?? null, setItem: (k: string, v: string) => void saved.set(k, v), ...over },
    });
  beforeEach(() => {
    saved = new Map();
    stub();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("기록하고 하나씩, 모두 지운다", () => {
    recordSearch("감자");
    expect(recordSearch("양파")).toEqual(["양파", "감자"]);
    expect(forgetSearch("양파")).toEqual(["감자"]);
    expect(readSearches()).toEqual(["감자"]);
    expect(forgetAllSearches()).toEqual([]);
    expect(readSearches()).toEqual([]);
  });

  it("다른 탭에서 바뀐 값을 덮지 않는다", () => {
    recordSearch("감자");
    saved.set(RECENT_SEARCHES_KEY, JSON.stringify(["두부", "감자"]));
    expect(recordSearch("양파")).toEqual(["양파", "두부", "감자"]);
    expect(forgetSearch("감자")).toEqual(["양파", "두부"]);
  });

  it("쓰지 못하면 예외 없이 저장된 목록을 그대로 돌려준다", () => {
    recordSearch("감자");
    stub({ setItem: () => { throw new DOMException("full", "QuotaExceededError"); } });
    expect(recordSearch("양파")).toEqual(["감자"]);
    expect(forgetSearch("감자")).toEqual(["감자"]);
  });

  it("저장소에 접근할 수 없으면 빈 목록이다", () => {
    vi.stubGlobal("window", { get localStorage() { throw new DOMException("denied", "SecurityError"); } });
    expect(readSearches()).toEqual([]);
    expect(recordSearch("감자")).toEqual([]);
    expect(forgetAllSearches()).toEqual([]);
  });
});

describe("보이는 조건", () => {
  it.each([
    ["", "", true],
    ["  ", "감자", true],
    ["감자", "감자", true],
    ["", "감자", true],
    ["감", "", false],
    ["감자칩", "감자", false],
    [LONG, LONG, false], // 길이 안내와 겹치지 않는다
  ])("입력 %j, 주소 %j → %s", (draft, query, shown) => {
    expect(showsSearches(draft, query)).toBe(shown);
  });
});
