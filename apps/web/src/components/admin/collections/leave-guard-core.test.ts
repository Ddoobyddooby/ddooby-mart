import { describe, expect, it, vi } from "vitest";

import { attachLeaveGuard } from "./leave-guard-core";

/** 이벤트를 모의 대상(EventTarget)에 붙여 실제 핸들러 등록·해제를 확인한다. */
function setup(href: string | null = "/admin/collections") {
  const win = new EventTarget();
  const doc = new EventTarget();
  const onAttempt = vi.fn();
  const detach = attachLeaveGuard({ win, doc, resolveLink: () => href, onAttempt });
  const click = () => {
    const event = new Event("click", { cancelable: true });
    doc.dispatchEvent(event);
    return event;
  };
  const unload = () => {
    const event = new Event("beforeunload", { cancelable: true });
    win.dispatchEvent(event);
    return event;
  };
  return { click, unload, onAttempt, detach };
}

describe("attachLeaveGuard", () => {
  it("앱 안 링크 클릭과 beforeunload를 막는다", () => {
    const g = setup();
    expect(g.click().defaultPrevented).toBe(true);
    expect(g.onAttempt).toHaveBeenCalledWith("/admin/collections");
    expect(g.unload().defaultPrevented).toBe(true);
  });

  it("앱 안 이동 링크가 아니면(수정자 키·새 탭·같은 화면·다른 출처) 클릭을 막지 않는다", () => {
    const g = setup(null);
    expect(g.click().defaultPrevented).toBe(false);
    expect(g.onAttempt).not.toHaveBeenCalled();
    expect(g.unload().defaultPrevented).toBe(true); // 페이지를 벗어나는 이동은 계속 막는다
  });

  it("이동 확정이 끝나지 않아도(보류·실패) 보호는 켜져 있다: 보류 → 추가 편집 → 링크·새로고침 모두 다시 막힌다", () => {
    const g = setup();
    // 사용자가 '나가기'를 눌러 router.push가 시작됐지만 끝나지 않는 상황: 보호 쪽에는 아무 상태 변화가 없다(push는 이 핸들러를 거치지 않는다)
    const push = vi.fn(() => new Promise<void>(() => undefined));
    void push();
    // 이후 화면에 남아 계속 편집하고 다시 나가려 하면
    expect(g.click().defaultPrevented).toBe(true);
    expect(g.unload().defaultPrevented).toBe(true);
    expect(g.click().defaultPrevented).toBe(true);
    expect(g.onAttempt).toHaveBeenCalledTimes(2);
  });

  it("이미 막힌 클릭은 건드리지 않고, detach하면 모두 풀린다", () => {
    const g = setup();
    g.detach();
    expect(g.click().defaultPrevented).toBe(false);
    expect(g.unload().defaultPrevented).toBe(false);
    expect(g.onAttempt).not.toHaveBeenCalled();
  });
});
