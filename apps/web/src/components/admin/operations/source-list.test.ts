import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";

import { SourceList } from "./source-list";

/** API의 실제 값(apps/api/app/modules/reference/provider.py ATTRIBUTION). 접두어 "출처:"가 이미 들어 있다(리뷰 S3-1) */
const ATTRIBUTION = {
  KAMIS: "출처: 한국농수산식품유통공사 KAMIS 농산물유통정보",
  KCA: "출처: 한국소비자원 참가격(공공누리 1유형 출처표시)",
} as const;

it("출처 문구를 API 값 그대로 한 번만 보여 준다", () => {
  const sources = (["KAMIS", "KCA"] as const).map((source) => ({ source, attribution: ATTRIBUTION[source], enabled: false, last_success: null, last_attempt: null }));
  const html = renderToStaticMarkup(createElement(SourceList, { sources, readAt: 0 }));
  for (const text of Object.values(ATTRIBUTION)) expect(html).toContain(`>${text}</p>`);
  expect(html.match(/출처:/g)).toHaveLength(2);
});
