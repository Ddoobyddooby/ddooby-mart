import { expect, it } from "vitest";

import { focusSearchNext, takeSearchFocus } from "./open-search";

it("검색창 초점은 요청한 다음 화면에서 한 번만 준다", () => {
  expect(takeSearchFocus()).toBe(false);
  focusSearchNext();
  expect([takeSearchFocus(), takeSearchFocus()]).toEqual([true, false]);
});
