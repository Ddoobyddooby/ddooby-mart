import { describe, expect, it } from "vitest";

import { cameFromApp, eventHref, eventsHref, eventsPlace, hrefOf, keepOpened, openDetail, storeHref } from "./events";
import { DEFAULT_REGION_CODE } from "./region";

const at = (pathname: string, search = "", state: object = { __NA: true }) => {
  const win = { location: { pathname, search }, history: { state: state as unknown, replaceState(next: unknown) { win.history.state = structuredClone(next); } } };
  return win;
};

describe("주소", () => {
  it("고른 마트와 지역을 주소에 남긴다", () => {
    expect(eventsHref("", DEFAULT_REGION_CODE)).toBe("/events");
    expect(eventsHref("s1", DEFAULT_REGION_CODE)).toBe("/events?store=s1");
    expect(eventsHref("a&b", "other")).toBe("/events?store=a%26b&region=other");
    expect(eventHref("m1", "other")).toBe("/events/m1?region=other");
    expect(storeHref("s1", DEFAULT_REGION_CODE)).toBe("/stores/s1");
  });

  it("화면이 만든 주소와 브라우저 주소를 같은 값으로 읽는다", () => {
    for (const href of [eventsHref("", "other"), eventsHref("s1", "other"), eventsHref("s1", DEFAULT_REGION_CODE), eventHref("m", "other"), storeHref("s", DEFAULT_REGION_CODE)]) {
      const [pathname, query] = href.split("?");
      expect(hrefOf({ pathname: pathname!, search: query ? `?${query}` : "" })).toBe(href);
    }
    expect(hrefOf({ pathname: "/events", search: `?region=${DEFAULT_REGION_CODE}&store=s1` })).toBe("/events?store=s1");
  });

  it("마트가 다르면 보던 자리를 되살리지 않는다", () => {
    const win = at("/events", "?store=s1");
    const key = eventsHref("s1", DEFAULT_REGION_CODE);
    eventsPlace.save(key, { count: 40, opened: "p9" }, win);
    expect(eventsPlace.read(key, win)).toEqual({ count: 40, opened: "p9" });
    win.location.search = "?store=s2";
    expect(eventsPlace.read(eventsHref("s2", DEFAULT_REGION_CODE), win)).toBeNull();
    expect(eventsPlace.read(key, win)).toBeNull();
  });
});

describe("상세에서 뒤로", () => {
  it("앱 안의 링크로 연 상세만 뒤로 가고, 새로고침해도 기억한다", () => {
    openDetail("/stores/a?region=other");
    const win = at("/stores/a");
    keepOpened(win);
    keepOpened(win); // 개발 모드에서는 두 번 부른다
    expect(cameFromApp(win)).toBe(true);
    expect(win.history.state).toMatchObject({ __NA: true });
    const direct = at("/stores/a");
    keepOpened(direct);
    expect(cameFromApp(direct)).toBe(false);
  });

  it("취소한 이동이나 다른 상세의 값은 쓰지 않는다", () => {
    openDetail("/events/m");
    const other = at("/stores/a");
    keepOpened(other);
    expect(cameFromApp(other)).toBe(false);
    const later = at("/events/m");
    keepOpened(later);
    expect(cameFromApp(later)).toBe(false);
    expect(cameFromApp(at("/stores/b", "", { openedInApp: "/stores/a" }))).toBe(false);
  });
});
