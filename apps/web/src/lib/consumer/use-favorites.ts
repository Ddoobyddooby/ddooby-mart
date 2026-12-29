"use client";

import { useSyncExternalStore } from "react";
import { favoriteProducts, favoriteStores, type FavoritesStore } from "@/lib/consumer/favorite-store";
import type { Favorite } from "@/lib/consumer/favorites";
import { LOADING, type ListState } from "@/lib/consumer/list-store";

/** 서버와 첫 화면은 늘 "읽는 중"이라 서로 어긋나지 않는다. */
export const useFavorites = <I extends { id: string; name: string }>(store: FavoritesStore<I>): ListState<Favorite<I>> =>
  useSyncExternalStore(store.subscribe, store.getState, () => LOADING);

export const useFavoriteProducts = () => useFavorites(favoriteProducts);
export const useFavoriteStores = () => useFavorites(favoriteStores);
