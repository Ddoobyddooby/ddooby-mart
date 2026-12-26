"use client";

import { useEffect } from "react";
import { watchInstall } from "@/lib/pwa/install";

/** 서비스 워커를 등록하고 설치 창 이벤트를 맡아 둔다. 화면에는 아무것도 그리지 않는다. 개발 서버에서는 등록하지 않는다. */
export function PwaSetup() {
  useEffect(() => {
    if (process.env.NODE_ENV === "production") {
      // 등록하지 못해도(차단·미지원) 온라인 화면은 그대로 쓴다
      void navigator.serviceWorker?.register("/sw.js").catch(() => undefined);
    }
    return watchInstall();
  }, []);
  return null;
}
