"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

const MAX_DELAY_MS = 24 * 60 * 60 * 1000; // setTimeout 상한(약 24.8일)을 넘기지 않게
const REFRESH_AFTER_HIDDEN_MS = 60_000;

/**
 * 화면을 켜 둔 채 행사가 끝나면 목록을 다시 받는다. 다른 앱에 있다 돌아왔을 때도 같다.
 * 남은 시간은 서버 시각끼리의 차이라 기기 시계가 틀려도 맞다.
 */
export function RefreshDeals({ asOf, nextEnd }: { asOf: string; nextEnd: string | null }) {
  const router = useRouter();
  useEffect(() => {
    const loadedAt = Date.now();
    const remaining = nextEnd ? Date.parse(nextEnd) - Date.parse(asOf) : MAX_DELAY_MS;
    const timer = setTimeout(() => router.refresh(), Math.min(Math.max(remaining, 0) + 1_000, MAX_DELAY_MS));
    const onReturn = () => {
      if (document.visibilityState === "visible" && Date.now() - loadedAt > REFRESH_AFTER_HIDDEN_MS) router.refresh();
    };
    document.addEventListener("visibilitychange", onReturn);
    window.addEventListener("pageshow", onReturn);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onReturn);
      window.removeEventListener("pageshow", onReturn);
    };
  }, [router, asOf, nextEnd]);
  return null;
}
