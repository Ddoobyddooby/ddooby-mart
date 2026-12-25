/**
 * 상품 상세에 어떻게 왔는지. 방문 기록 항목(history.state)에 상품을 보러 들어온 화면(검색·홈·할인·마트 등)까지
 * 몇 번 뒤로 가면 되는지와 보던 탭, 가격 이력에서 고른 기간과 마트만 남긴다.
 * 새로고침해도 남고, 주소로 직접 연 상품에는 없다. 가격은 남기지 않는다.
 */
import { cameFromApp } from "@/lib/consumer/events";
import type { Period } from "@/lib/consumer/price-history";
import type { ViewId } from "@/lib/consumer/product-prices";

/** back이 0이면 주소로 직접 열었거나 돌아갈 화면을 모른다 */
export type ProductPlace = { back: number; tab: ViewId | null; history?: { period: Period; store: string | null } };
const FIELD = "productPlace";
const NOWHERE: ProductPlace = { back: 0, tab: null };

type Win = { history: Pick<History, "state" | "replaceState">; location: Pick<Location, "pathname"> };

/** 방금 누른 상품 링크. 화면이 바뀌면 그 상품이 자기 방문 기록에 옮겨 적는다 */
let opening: { productId: string; back: number } | null = null;

/**
 * 앱 안의 상품 링크를 누를 때마다 부른다. 그래야 취소된 이동의 값이 다음 상품에 섞이지 않는다.
 * back을 생략하면 링크를 누른 화면으로 돌아간다.
 */
export function openProduct(productId: string, back = 1): void {
  opening = { productId, back };
}

/** 스캔 화면은 상품으로 바뀌므로 한 칸 뒤가 스캔을 연 화면이다. 주소로 직접 연 스캔이면 돌아갈 곳이 없다. */
export function openScannedProduct(productId: string, win: Win = window): void {
  openProduct(productId, cameFromApp(win) ? 1 : 0);
}

export function readProductPlace(productId: string, win: Win = window): ProductPlace {
  const saved = (win.history.state as Record<string, unknown> | null)?.[FIELD] as (ProductPlace & { productId?: unknown }) | undefined;
  if (win.location.pathname !== `/products/${productId}`) return NOWHERE;
  if (saved?.productId === productId && Number.isInteger(saved.back) && saved.back >= 0) return { back: saved.back, tab: saved.tab, history: saved.history };
  return opening?.productId === productId ? { back: opening.back, tab: null } : NOWHERE;
}

/** 이 상품에서 관련 상품을 열 때의 back. 여러 상품을 거쳐도 처음 들어온 화면까지 한 번에 돌아간다. */
export function backThrough(productId: string, win: Win = window): number {
  const { back } = readProductPlace(productId, win);
  return back === 0 ? 0 : back + 1;
}

export function saveProductPlace(productId: string, change: Partial<ProductPlace> = {}, win: Win = window): void {
  if (win.location.pathname !== `/products/${productId}`) return;
  const place = { ...readProductPlace(productId, win), ...change };
  if (opening?.productId === productId) opening = null;
  // Next가 같은 객체에 둔 값을 지우지 않는다
  win.history.replaceState({ ...(win.history.state as object | null), [FIELD]: { productId, ...place } }, "");
}
