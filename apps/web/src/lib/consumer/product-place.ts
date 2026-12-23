/**
 * 상품 상세에 어떻게 왔는지. 방문 기록 항목(history.state)에 검색 목록까지 몇 번 뒤로 가면 되는지와 보던 탭만 남긴다.
 * 새로고침해도 남고, 주소로 직접 연 상품에는 없다. 가격은 남기지 않는다.
 */
import type { TabId } from "@/lib/consumer/product-prices";

/** back이 0이면 검색에서 온 것이 아니다 */
export type ProductPlace = { back: number; tab: TabId | null };
const FIELD = "productPlace";
const NOWHERE: ProductPlace = { back: 0, tab: null };

type Win = { history: Pick<History, "state" | "replaceState">; location: Pick<Location, "pathname"> };

/** 방금 누른 상품 링크. 화면이 바뀌면 그 상품이 자기 방문 기록에 옮겨 적는다 */
let opening: { productId: string; back: number } | null = null;

/** 앱 안의 상품 링크를 누를 때마다 부른다. 그래야 취소된 이동의 값이 다음 상품에 섞이지 않는다. */
export function openProduct(productId: string, back: number): void {
  opening = { productId, back };
}

export function readProductPlace(productId: string, win: Win = window): ProductPlace {
  const saved = (win.history.state as Record<string, unknown> | null)?.[FIELD] as (ProductPlace & { productId?: unknown }) | undefined;
  if (win.location.pathname !== `/products/${productId}`) return NOWHERE;
  if (saved?.productId === productId && Number.isInteger(saved.back) && saved.back >= 0) return { back: saved.back, tab: saved.tab };
  return opening?.productId === productId ? { back: opening.back, tab: null } : NOWHERE;
}

export function saveProductPlace(productId: string, change: Partial<ProductPlace> = {}, win: Win = window): void {
  if (win.location.pathname !== `/products/${productId}`) return;
  const place = { ...readProductPlace(productId, win), ...change };
  if (opening?.productId === productId) opening = null;
  // Next가 같은 객체에 둔 값을 지우지 않는다
  win.history.replaceState({ ...(win.history.state as object | null), [FIELD]: { productId, ...place } }, "");
}
