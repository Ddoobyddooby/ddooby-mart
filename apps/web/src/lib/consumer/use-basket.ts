"use client";

import { useSyncExternalStore } from "react";
import { LOADING, basket, type BasketState } from "@/lib/consumer/basket-store";

/** 서버와 첫 화면은 늘 "읽는 중"이라 서로 어긋나지 않는다. */
export const useBasket = (): BasketState => useSyncExternalStore(basket.subscribe, basket.getState, () => LOADING);

const onOnlineChange = (onChange: () => void) => {
  window.addEventListener("online", onChange);
  window.addEventListener("offline", onChange);
  return () => {
    window.removeEventListener("online", onChange);
    window.removeEventListener("offline", onChange);
  };
};
export const useOnline = () => useSyncExternalStore(onOnlineChange, () => navigator.onLine, () => true);
