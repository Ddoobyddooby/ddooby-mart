/**
 * 관심 상품·마트의 규칙(SPEC F-13). 이 기기에만 두고 알아볼 정보만 담는다. **가격은 담지 않는다.**
 * 저장(favorite-store.ts)과 화면이 같은 `applyFavorite`를 쓴다. 늘 최근에 저장한 순서다.
 */
import type { Applied, ListState } from "@/lib/consumer/list-store";
import { productText } from "@/lib/consumer/offer-text";
import type { Product } from "@/lib/consumer/product";
import { isObj, isText, isTextOrNull } from "@/lib/consumer/response-check";
import type { Store } from "@/lib/consumer/stores";

export const FAVORITE_PRODUCTS_MAX = 50;
export const FAVORITE_STORES_MAX = 20;
/** 홈에 보이는 관심 상품 */
export const FAVORITES_SHOWN = 5;

export type FavoriteProductInfo = {
  id: string;
  name: string;
  /** 예: "국산 · 1,000mL" */
  spec: string;
  category_code: string;
};
export type FavoriteStoreInfo = { id: string; name: string; address: string | null; region_code: string };
type Info = { id: string; name: string };
/** position: 클수록 나중에 저장했다. 되돌리면 원래 자리로 간다 */
export type Favorite<I> = I & { position: number };
export type FavoriteProduct = Favorite<FavoriteProductInfo>;
export type FavoriteStore = Favorite<FavoriteStoreInfo>;

export type FavoriteOp<I> =
  | { type: "add"; info: I }
  | { type: "remove"; id: string }
  | { type: "restore"; item: Favorite<I> }
  /** 서버가 알려 준 새 이름·규격·주소 */
  | { type: "describe"; infos: readonly I[] }
  | { type: "clear" };

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
const isFavorite = (v: unknown) => isObj(v) && typeof v.id === "string" && UUID.test(v.id) && isText(v.name) && Number.isFinite(v.position);
export const isFavoriteProduct = (v: unknown): v is FavoriteProduct => isFavorite(v) && isObj(v) && typeof v.spec === "string" && isText(v.category_code);
export const isFavoriteStore = (v: unknown): v is FavoriteStore => isFavorite(v) && isObj(v) && isTextOrNull(v.address) && isText(v.region_code);

const newestFirst = (a: Favorite<Info>, b: Favorite<Info>) => b.position - a.position || a.id.localeCompare(b.id);

/** 저장소에서 꺼낸 값. 모양이 다른 것(예전 버전·손상)은 버린다. */
export const parseFavorites = <T extends Favorite<Info>>(values: readonly unknown[], valid: (v: unknown) => v is T, max: number): T[] =>
  values.filter(valid).sort(newestFirst).slice(0, max);

const sameInfo = <I extends Info>(info: I, item: Favorite<I>) => (Object.keys(info) as (keyof I)[]).every((key) => info[key] === item[key]);

export function applyFavorite<I extends Info>(items: Favorite<I>[], op: FavoriteOp<I>, max: number): Applied<Favorite<I>> {
  const same = { items, outcome: "same" } as const;
  const has = (id: string) => items.some((i) => i.id === id);
  switch (op.type) {
    case "add":
      if (has(op.info.id)) return same;
      if (items.length >= max) return { items, outcome: "full" };
      return { items: [{ ...op.info, position: (items[0]?.position ?? 0) + 1 }, ...items], outcome: "done" };
    case "remove":
      return has(op.id) ? { items: items.filter((i) => i.id !== op.id), outcome: "done" } : same;
    case "restore": {
      if (has(op.item.id)) return same; // 그사이 다시 저장했다
      if (items.length >= max) return { items, outcome: "full" };
      let { position } = op.item;
      // 뺀 뒤에 저장한 것이 같은 자리를 받았을 수 있다. 그보다 먼저 저장했으므로 바로 아래에 끼운다
      if (items.some((i) => i.position === position)) {
        const below = items.find((i) => i.position < position)?.position ?? position - 1;
        position = (position + below) / 2;
      }
      return { items: [...items, { ...op.item, position }].sort(newestFirst), outcome: "done" };
    }
    case "describe": {
      const infos = new Map(op.infos.map((i) => [i.id, i]));
      let changed = false;
      const next = items.map((item) => {
        const info = infos.get(item.id);
        if (!info || sameInfo(info, item)) return item;
        changed = true;
        return { ...info, position: item.position };
      });
      return changed ? { items: next, outcome: "done" } : same;
    }
    case "clear":
      return { items: [], outcome: "done" };
  }
}

type Named = Pick<Product, "id" | "name" | "brand" | "origin" | "category_code" | "quantity" | "quantity_unit" | "pack_count">;
export const toFavoriteProduct = (product: Named): FavoriteProductInfo => ({
  id: product.id.toLowerCase(),
  name: product.name,
  spec: productText(product),
  category_code: product.category_code,
});
export const toFavoriteStore = ({ id, name, address, region_code }: Store): FavoriteStoreInfo => ({ id: id.toLowerCase(), name, address, region_code });

/** 관심 마트를 맨 위로. 두 묶음 안의 순서는 받은 그대로다. */
export function favoritesOnTop<S extends { id: string }>(stores: readonly S[], favoriteIds: ReadonlySet<string>): S[] {
  const isTop = (s: S) => favoriteIds.has(s.id.toLowerCase());
  return [...stores.filter(isTop), ...stores.filter((s) => !isTop(s))];
}

/**
 * 마트 목록의 맨 위에 둘 관심 마트를 한 번만 정한다. null이면 아직 정하지 않았다.
 * 저장소를 읽기 전에 목록이 이미 보였으면(shown) 누르려던 줄이 움직이지 않게 아무것도 올리지 않는다.
 */
export function fixTop(fixed: ReadonlySet<string> | null, state: ListState<{ id: string }>, shown: boolean): ReadonlySet<string> | null {
  if (fixed || (state.kind === "loading" && !shown)) return fixed;
  return new Set(state.kind === "ready" && !shown ? state.items.map((i) => i.id) : []);
}

/**
 * 저장한 마트를 지금 지역의 것과 다른 지역의 개수로 나눈다.
 * gone은 지금 마트 목록에 없음이다. 목록을 읽지 못했으면(null) 없다고 말하지 않는다.
 */
export function splitStores<T extends FavoriteStoreInfo>(items: readonly T[], regionCode: string, listed: readonly { id: string }[] | null) {
  const ids = listed && new Set(listed.map((s) => s.id.toLowerCase()));
  const here = items.filter((i) => i.region_code === regionCode);
  return { here, gone: new Set(ids ? here.filter((i) => !ids.has(i.id)).map((i) => i.id) : []), elsewhere: items.length - here.length };
}
