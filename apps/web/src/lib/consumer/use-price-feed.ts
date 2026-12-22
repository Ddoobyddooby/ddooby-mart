"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import type { FeedOptions, FeedState, PriceFeed } from "@/lib/consumer/price-feed";

/**
 * 가격 목록을 화면에 잇는다. 화면을 떠날 때 가격을 지우고 돌아오면 다시 읽는다(T21 리뷰 S1-1).
 * `create`가 바뀌면 그 순간부터 앞 목록을 내보내지 않고 새로 시작한다. useCallback으로 감싸 넘긴다.
 */
export function usePriceFeed<P, O = null>(create: (on: Pick<FeedOptions<P, O>, "onState" | "onRegionGone">) => PriceFeed) {
  const router = useRouter();
  const [latest, setLatest] = useState<{ from: unknown; state: FeedState<P, O> } | null>(null);
  const feedRef = useRef<PriceFeed | null>(null);

  useEffect(() => {
    const feed = create({
      onState: (state) => setLatest({ from: create, state }),
      onRegionGone: () => router.refresh(), // 지역이 비활성으로 바뀜: 미지원 화면으로
    });
    feedRef.current = feed;
    feed.start();
    const onVisible = () => document.visibilityState === "visible" && feed.resume();
    // 브라우저가 화면을 통째로 보관(BFCache)하기 전에 가격을 지워, 되살아난 첫 장면에도 없게 한다
    const onHide = () => flushSync(() => feed.suspend());
    const onShow = () => feed.resume();
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("pagehide", onHide);
    window.addEventListener("pageshow", onShow);
    return () => {
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("pagehide", onHide);
      window.removeEventListener("pageshow", onShow);
      feed.stop();
    };
  }, [create, router]);

  const start = useCallback(() => feedRef.current?.start(), []);
  const more = useCallback(() => feedRef.current?.more(), []);
  // 조건이 바뀐 첫 렌더에 앞 조건의 가격이 새 제목 아래 보이지 않게 한다
  const state: FeedState<P, O> = latest?.from === create ? latest.state : { kind: "loading", outline: null };
  return { state, start, more };
}
