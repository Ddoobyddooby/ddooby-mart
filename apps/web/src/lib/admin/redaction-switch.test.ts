import { describe, expect, it } from "vitest";

import { switchDecision } from "./redaction-switch";

describe("switchDecision", () => {
  it("진행 중이면 전환·닫기·확인 창 모두 막는다", () => {
    expect(switchDecision({ dirty: true, busy: true }, true)).toBe("blocked");
    expect(switchDecision({ dirty: false, busy: true }, true)).toBe("blocked");
    // 전환 확인 창을 연 채 저장이 시작된 뒤 '버리고 옮기기'(편집기 상태를 보지 않는 최종 확인)도 막힌다
    expect(switchDecision({ dirty: true, busy: true }, false)).toBe("blocked");
  });
  it("저장 안 한 변경이 있으면 묻고, 없으면 바로 전환", () => {
    expect(switchDecision({ dirty: true, busy: false }, true)).toBe("ask");
    expect(switchDecision({ dirty: false, busy: false }, true)).toBe("switch");
    expect(switchDecision({ dirty: true, busy: false }, false)).toBe("switch");
  });
});
