/**
 * 화면 이탈 보호의 핵심(DOM 주입형). React 훅(use-leave-guard)이 실제 window·document로 붙이고, 테스트는 가짜 대상으로 붙인다.
 * 상태를 갖지 않는다: 보호는 detach()를 부를 때까지 항상 켜져 있다.
 * - 링크 이동 확정(leave)은 router.push만 부르면 된다. 그 호출은 클릭 핸들러도 beforeunload도 거치지 않으므로 보호를 끌 필요가 없다.
 *   (이동이 끝나지 않거나 실패해도 보호가 꺼진 채로 남지 않는다)
 */
export type LeaveTarget = Pick<EventTarget, "addEventListener" | "removeEventListener">;

export type GuardOptions = {
  win: LeaveTarget;
  doc: LeaveTarget;
  /** 이 클릭이 앱 안의 다른 화면으로 가는 링크이면 그 주소, 아니면 null(수정자 키·새 탭·같은 화면·다른 출처 포함) */
  resolveLink: (event: Event) => string | null;
  onAttempt: (href: string) => void;
};

export function attachLeaveGuard({ win, doc, resolveLink, onAttempt }: GuardOptions): () => void {
  const onBeforeUnload = (event: Event) => {
    event.preventDefault();
    (event as BeforeUnloadEvent).returnValue = "";
  };
  const onClick = (event: Event) => {
    if (event.defaultPrevented) return;
    const href = resolveLink(event);
    if (href === null) return;
    event.preventDefault();
    event.stopPropagation();
    onAttempt(href);
  };
  win.addEventListener("beforeunload", onBeforeUnload);
  doc.addEventListener("click", onClick, { capture: true });
  return () => {
    win.removeEventListener("beforeunload", onBeforeUnload);
    doc.removeEventListener("click", onClick, { capture: true });
  };
}

/** 실제 브라우저 클릭 이벤트에서 앱 안 이동 링크의 주소를 꺼낸다. */
export function resolveInAppLink(event: Event, location: Pick<Location, "origin" | "pathname" | "search" | "href">): string | null {
  const click = event as MouseEvent;
  if (click.button !== 0 || click.metaKey || click.ctrlKey || click.shiftKey || click.altKey) return null;
  const anchor = event.target instanceof Element ? event.target.closest("a[href]") : null;
  if (!(anchor instanceof HTMLAnchorElement) || anchor.target === "_blank" || anchor.hasAttribute("download")) return null;
  const url = new URL(anchor.href, location.href);
  if (url.origin !== location.origin) return null; // 다른 출처는 beforeunload가 맡는다
  if (url.pathname === location.pathname && url.search === location.search) return null;
  return `${url.pathname}${url.search}${url.hash}`;
}
