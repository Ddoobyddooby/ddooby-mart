import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { expect, it } from "vitest";

import Loading from "@/app/(consumer)/loading";
import { ScriptNotice } from "./script-notice";

it("서버가 안내를 그려 두고, 꺼진 브라우저에서는 바로 보이며 불러오는 중을 감춘다", () => {
  const notice = renderToString(createElement(ScriptNotice));
  expect(notice).toContain("JavaScript를 켠 뒤 새로 고쳐 주세요");
  expect(notice).toContain("noscript:animate-none");
  expect(renderToString(createElement(Loading))).toContain("noscript:hidden");
});
