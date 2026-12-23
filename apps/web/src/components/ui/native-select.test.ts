import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";

import { NativeSelect } from "./native-select";

it("사용처가 좌우 여백을 넘겨도 화살표 자리가 남는다", () => {
  const html = renderToStaticMarkup(createElement(NativeSelect, { className: "px-2 pr-1" }));
  const classes = /class="([^"]*)"/.exec(html)![1]!.split(" ");
  expect(classes).toContain("pr-9");
  expect(classes).not.toContain("pr-1");
  expect(classes.indexOf("pr-9")).toBeGreaterThan(classes.indexOf("px-2"));
});
