/**
 * 행사·조건부·지난 가격이 섞인 지역의 마트 3곳. 비교에 넣으면 안 되는 가격을 모두 일반가보다 싸게 두어, 섞이면 화면의 줄이나 최저가 달라진다.
 *
 * |                     | 가마트             | 나마트                   | 다마트                 |
 * | 일반가              | 4,280              | 3,980                    | 1,000(8일 전 확인)     |
 * | 조건 없는 행사가    | 2,480(8일 전 확인) |                          | 900(어제 끝남)         |
 * | 조건부              |                    | 회원가 1,500 · 1+1 2,900 |                        |
 *
 * - 일반가는 확인한 지 7일이 지나면 비교에서 빠지고, 기간이 확정된 진행 중 행사가는 언제 확인했든 쓴다(SPEC 6절)
 * - 행사는 모레, 회원가는 5일 뒤, 1+1은 9일 뒤까지다. 할인 목록은 이 순서다
 */
import type { Page } from "@playwright/test";

import { dayFromToday, daysAgo, recordPrice, registerBarcode, registerProduct, registerPromotion, registerRegion, registerStore, sellAt, type Period, type Shop } from "./shop.ts";

type Promotion = { id: string; title: string; period: Period };
export type Deals = {
  region: Shop["region"];
  ga: Shop["store"];
  na: Shop["store"];
  da: Shop["store"];
  /** 우유 카테고리. 위 표의 상품이고 바코드가 있다 */
  milk: Shop["product"];
  /** 음료 카테고리. 가격이 없다 */
  juice: Shop["product"];
  membership: string;
  sale: Promotion;
  ended: Promotion;
  barcode: { upcA: string; upcE: string };
};

/** 같은 상품의 UPC-A 12자리와 줄여 쓴 UPC-E 8자리. 줄임 숫자가 5~9이면 그 앞의 0 네 개를 뺀 것이다. */
function newBarcode() {
  const digit = (from: number) => from + Math.floor(Math.random() * (10 - from));
  const maker = `${digit(1)}${digit(0)}${digit(0)}${digit(0)}${digit(0)}`; // 0으로 시작하면 회사 안에서만 쓰는 번호다
  const last = digit(5);
  const body = `0${maker}0000${last}`;
  const sum = [...body].reduce((total, n, i) => total + Number(n) * (i % 2 === 0 ? 3 : 1), 0);
  const check = (10 - (sum % 10)) % 10;
  return { upcA: `${body}${check}`, upcE: `0${maker}${last}${check}` };
}

export async function registerDeals(page: Page): Promise<Deals> {
  const region = await registerRegion(page);
  const ga = await registerStore(page, region, "가마트");
  const na = await registerStore(page, region, "나마트");
  const da = await registerStore(page, region, "다마트");
  const today = dayFromToday(0);
  const running = { from: dayFromToday(-10), until: dayFromToday(2) };
  const over = { from: dayFromToday(-10), until: dayFromToday(-1) };
  const sale = { ...(await registerPromotion(page, { region, store: ga }, "연말 세일", running)), period: running };
  const ended = { ...(await registerPromotion(page, { region, store: da }, "끝난 세일", over)), period: over };

  const juice = await registerProduct(page, "시험주스", "음료 (beverages)");
  const milk = await registerProduct(page, "특가우유");
  const barcode = newBarcode();
  await registerBarcode(page, milk, barcode.upcA);

  const membership = "시험 멤버십 회원";
  await sellAt(page, milk, { region, store: ga }, "4280");
  await recordPrice(page, milk, { region, store: ga }, "2480", { type: "행사가", promotion: sale.title, observedAt: daysAgo(8) });
  await sellAt(page, milk, { region, store: na }, "3980");
  await recordPrice(page, milk, { region, store: na }, "1500", { type: "회원가", condition: membership, period: { from: today, until: dayFromToday(5) } });
  await recordPrice(page, milk, { region, store: na }, "2900", { type: "N+M 증정", buy: 1, free: 1, period: { from: today, until: dayFromToday(9) } });
  await sellAt(page, milk, { region, store: da }, "1000", { observedAt: daysAgo(8) });
  await recordPrice(page, milk, { region, store: da }, "900", { type: "행사가", promotion: ended.title, observedAt: daysAgo(5) });
  return { region, ga, na, da, milk, juice, membership, sale, ended, barcode };
}
