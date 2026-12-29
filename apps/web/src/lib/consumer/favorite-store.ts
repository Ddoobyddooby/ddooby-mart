/** 관심 상품·마트 저장소(IndexedDB, 이 기기에만). 서로와 다른 저장소를 막거나 지우지 않게 DB를 하나씩 쓴다. 저장 방식은 list-store.ts */
import {
  FAVORITE_PRODUCTS_MAX,
  FAVORITE_STORES_MAX,
  applyFavorite,
  isFavoriteProduct,
  isFavoriteStore,
  parseFavorites,
  type Favorite,
  type FavoriteOp,
  type FavoriteProductInfo,
  type FavoriteStoreInfo,
} from "@/lib/consumer/favorites";
import { createStore } from "@/lib/consumer/idb";
import { browserSignal, createListStore, type Run, type Signal } from "@/lib/consumer/list-store";

export function createFavorites<I extends { id: string; name: string }>(run: Run, signal: Signal, valid: (v: unknown) => v is Favorite<I>, max: number) {
  const store = createListStore<Favorite<I>, FavoriteOp<I>>(run, signal, {
    parse: (values) => parseFavorites(values, valid, max),
    apply: (items, op) => applyFavorite(items, op, max),
    keyOf: (item) => item.id,
  });
  return { ...store, max, describe: (infos: readonly I[]): Promise<void> => store.dispatchIfChanged({ type: "describe", infos }) };
}
export type FavoritesStore<I extends { id: string; name: string }> = ReturnType<typeof createFavorites<I>>;

const open = (name: string) => [createStore(name, "items", "id"), browserSignal(name)] as const;

export const favoriteProducts = createFavorites<FavoriteProductInfo>(...open("ddooby-mart-favorite-products"), isFavoriteProduct, FAVORITE_PRODUCTS_MAX);
export const favoriteStores = createFavorites<FavoriteStoreInfo>(...open("ddooby-mart-favorite-stores"), isFavoriteStore, FAVORITE_STORES_MAX);
