/**
 * 소비자 화면 테스트가 함께 읽는 지역 2곳의 마트와 가격.
 *
 * |            | 가마트 | 나마트 | 다마트 | 다른 지역 라마트 |
 * | 우유       | 4,280  | 4,980  | 3,100  | 1,000            |
 * | 두유       | 2,580  | 1,980  | 없음   | 없음             |
 *
 * - 두유는 이름과 등록 순서가 뒤인 나마트가 싸다. 이름순이나 등록순으로 늘어놓으면 틀린다
 * - 다마트는 두유가 없어 합계가 가장 작게 나온다. 빠진 가격을 0원으로 세면 최저가 된다
 * - 다른 지역의 우유가 가장 싸다. 지역이 섞이면 최저가 바뀐다
 */
import type { Page } from "@playwright/test";

import { registerProduct, registerRegion, registerStore, sellAt, type Shop } from "./shop.ts";

export type Market = {
  region: Shop["region"];
  ga: Shop["store"];
  na: Shop["store"];
  da: Shop["store"];
  /** 마트 3곳에 가격이 있다 */
  milk: Shop["product"];
  /** 마트 2곳에만 가격이 있다 */
  soy: Shop["product"];
  other: { region: Shop["region"]; store: Shop["store"] };
};

export async function registerMarket(page: Page): Promise<Market> {
  const region = await registerRegion(page);
  const ga = await registerStore(page, region, "가마트");
  const na = await registerStore(page, region, "나마트");
  const da = await registerStore(page, region, "다마트");
  const otherRegion = await registerRegion(page);
  const other = { region: otherRegion, store: await registerStore(page, otherRegion, "라마트") };

  const milk = await registerProduct(page);
  await sellAt(page, milk, { region, store: ga }, "4280");
  await sellAt(page, milk, { region, store: na }, "4980");
  await sellAt(page, milk, { region, store: da }, "3100");
  await sellAt(page, milk, other, "1000");
  const soy = await registerProduct(page, "시험두유");
  await sellAt(page, soy, { region, store: ga }, "2580");
  await sellAt(page, soy, { region, store: na }, "1980");
  return { region, ga, na, da, milk, soy, other };
}
