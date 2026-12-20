"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

export type LeaveAttempt = { kind: "link"; href: string } | { kind: "back" };

/**
 * 저장 안 한 작업이 있는 동안(active) 화면 이동을 한 번 멈추고 사용자에게 묻는다.
 * - 새로고침·탭 닫기·다른 주소: beforeunload
 * - 앱 안의 링크(목록으로 이동 등): 클릭을 가로채 attempt로 돌려준다. leave()가 실제로 이동한다
 * - 뒤로 가기: 같은 주소의 기록을 하나 더 쌓아 두었다가(Next 상태를 그대로 복사) 뒤로 가기를 한 번 흡수한다
 *   (한계: 보호가 끝난 뒤에는 이 기록이 하나 남아 뒤로 가기를 한 번 더 눌러야 할 수 있다)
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
    const onPopState = () => {
      if (bypass.current) return;
      // 뒤로 가기를 흡수: 기록을 다시 쌓고 묻는다
      window.history.pushState(window.history.state, "", window.location.href);
      setAttempt({ kind: "back" });
    };
    window.history.pushState(window.history.state, "", window.location.href);
    window.addEventListener("beforeunload", onBeforeUnload);
    window.addEventListener("popstate", onPopState);
    document.addEventListener("click", onClick, true);
    return () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
      window.removeEventListener("popstate", onPopState);
      document.removeEventListener("click", onClick, true);
    };
  }, [active]);

  const stay = useCallback(() => setAttempt(null), []);
  const leave = useCallback(() => {
    const current = attempt;
    bypass.current = true;
    setAttempt(null);
    if (current?.kind === "link") router.push(current.href);
    else if (current?.kind === "back") window.history.go(-2); // 쌓아 둔 기록 + 원래 기록
  }, [attempt, router]);

  return { attempt, stay, leave };
}
