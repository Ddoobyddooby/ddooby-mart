"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

export type LeaveAttempt = { kind: "link"; href: string };

/**
 * 저장 안 한 작업이 있는 동안(active) 화면을 떠나기 전에 사용자에게 묻는다.
 * - 새로고침·탭 닫기·다른 주소로 이동·브라우저 뒤로 가기로 사이트를 벗어나는 경우: beforeunload
 * - 앱 안의 링크(목록으로 이동 등): 클릭을 가로채 attempt로 돌려준다. leave()가 실제로 이동한다
 *
 * 한계(의도한 단순화, T12 재리뷰 1): 앱 안에서 브라우저 뒤로 가기·앞으로 가기는 가로채지 않는다.
 * 기록(history)을 조작해 흡수하는 방식은 반복 편집에서 기록이 쌓이고 보호가 꺼지는 문제가 있어 쓰지 않는다.
 * 대신 저장 안 한 변경이 있을 때 화면에 "저장하지 않은 변경이 있어요" 안내를 계속 보여 준다.
 */
export function useLeaveGuard(active: boolean) {
  const router = useRouter();
  const [attempt, setAttempt] = useState<LeaveAttempt | null>(null);
  const bypass = useRef(false);

  useEffect(() => {
    if (!active) return;
    bypass.current = false;
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      if (bypass.current) return;
      event.preventDefault();
      event.returnValue = "";
    };
    const onClick = (event: MouseEvent) => {
      if (bypass.current || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const anchor = event.target instanceof Element ? event.target.closest("a[href]") : null;
      if (!(anchor instanceof HTMLAnchorElement) || anchor.target === "_blank" || anchor.hasAttribute("download")) return;
      const url = new URL(anchor.href, window.location.href);
      if (url.origin !== window.location.origin) return; // 다른 출처는 beforeunload가 맡는다
      if (url.pathname === window.location.pathname && url.search === window.location.search) return;
      event.preventDefault();
      event.stopPropagation();
      setAttempt({ kind: "link", href: `${url.pathname}${url.search}${url.hash}` });
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    document.addEventListener("click", onClick, true);
    return () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
      document.removeEventListener("click", onClick, true);
    };
  }, [active]);

  const stay = useCallback(() => setAttempt(null), []);
  const leave = useCallback(() => {
    const current = attempt;
    setAttempt(null);
    if (!current) return;
    // 이동하는 동안만 보호를 끈다. 이동이 끝나면 이 화면은 사라지고, 남아 있으면 active 효과가 보호를 다시 켠다
    bypass.current = true;
    router.push(current.href);
  }, [attempt, router]);

  return { attempt, stay, leave };
}
