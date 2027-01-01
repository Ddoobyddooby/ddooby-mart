"use client";

import { useSyncExternalStore } from "react";

const noChange = () => () => {};

/**
 * 스크립트가 없으면 화면이 "불러오는 중"에 머무는 이유와 할 일(T34 넘김). 서버가 그려 두고 스크립트가 붙으면 없앤다.
 * 꺼져 있으면 바로, 파일을 받지 못했으면 10초 뒤에 보인다. 그 전에는 자리도 차지하지 않아 켜진 화면은 그대로다.
 */
export function ScriptNotice() {
  const waiting = useSyncExternalStore(noChange, () => false, () => true);
  if (!waiting) return null;
  return (
    <div className="animate-[unfold_0s_10s_backwards] overflow-hidden noscript:animate-none">
      <div className="px-5 py-8 text-center">
        <p className="text-[17px] font-bold">화면을 다 불러오지 못했어요</p>
        <p className="mt-1 text-sm text-muted-foreground">
          JavaScript가 꺼져 있거나 실행되지 않았어요.
          <br />
          브라우저 설정에서 JavaScript를 켠 뒤 새로 고쳐 주세요.
        </p>
      </div>
    </div>
  );
}
