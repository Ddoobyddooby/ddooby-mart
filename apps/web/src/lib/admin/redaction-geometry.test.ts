import { describe, expect, it } from "vitest";

import { addBox, boxFromPoints, boxStyle, clampBox, DEFAULT_BOX, MAX_BOXES, nudgeBox, removeBox, resizeBox, sameBoxes, toNormalized } from "./redaction-geometry";

const rect = { left: 100, top: 50, width: 200, height: 400 };

describe("toNormalized", () => {
  it("표시 영역 기준 0~1로 바꾼다", () => {
    expect(toNormalized(200, 250, rect)).toEqual({ x: 0.5, y: 0.5 });
  });
  it("영역 밖은 경계로 자른다", () => {
    expect(toNormalized(0, 9999, rect)).toEqual({ x: 0, y: 1 });
  });
  it("축소 표시여도 같은 비율이면 같은 좌표다", () => {
    const small = { left: 10, top: 10, width: 100, height: 200 };
    expect(toNormalized(60, 110, small)).toEqual(toNormalized(200, 250, rect));
  });
  it("크기가 0인 영역은 null", () => {
    expect(toNormalized(1, 1, { ...rect, width: 0 })).toBeNull();
    expect(toNormalized(1, 1, { ...rect, height: Number.NaN })).toBeNull();
  });
});

describe("boxFromPoints", () => {
  it("어느 방향으로 끌어도 같은 상자", () => {
    const a = boxFromPoints({ x: 0.2, y: 0.2 }, { x: 0.6, y: 0.5 });
    const b = boxFromPoints({ x: 0.6, y: 0.5 }, { x: 0.2, y: 0.2 });
    expect(a).toEqual(b);
    expect(a?.width).toBeCloseTo(0.4);
    expect(a?.height).toBeCloseTo(0.3);
  });
  it("크기 0·너무 작은 드래그는 무시", () => {
    expect(boxFromPoints({ x: 0.3, y: 0.3 }, { x: 0.3, y: 0.6 })).toBeNull();
    expect(boxFromPoints({ x: 0.3, y: 0.3 }, { x: 0.301, y: 0.9 })).toBeNull();
  });
  it("경계 밖 점은 안으로 자른다", () => {
    expect(boxFromPoints({ x: -1, y: -1 }, { x: 2, y: 0.5 })).toEqual({ x: 0, y: 0, width: 1, height: 0.5 });
  });
});

describe("clampBox", () => {
  it("넘친 부분을 자른다", () => {
    expect(clampBox({ x: 0.8, y: 0.8, width: 0.5, height: 0.5 })).toEqual({ x: 0.8, y: 0.8, width: expect.closeTo(0.2), height: expect.closeTo(0.2) });
  });
  it("최소 드래그 크기보다 얇아도 양수면 보존한다(서버가 가진 상자)", () => {
    expect(clampBox({ x: 0.55, y: 0.31, width: 0.25, height: 0.004 })).toEqual({ x: 0.55, y: 0.31, width: 0.25, height: 0.004 });
  });
  it("크기 0·음수·숫자가 아니면 null", () => {
    expect(clampBox({ x: 0.1, y: 0.1, width: 0, height: 0.2 })).toBeNull();
    expect(clampBox({ x: 0.1, y: 0.1, width: -0.2, height: 0.2 })).toBeNull();
    expect(clampBox({ x: 0.1, y: Number.NaN, width: 0.2, height: 0.2 })).toBeNull();
  });
  it("완전히 밖이면 null", () => {
    expect(clampBox({ x: 1.2, y: 0.1, width: 0.2, height: 0.2 })).toBeNull();
  });
});

describe("addBox / removeBox", () => {
  const box = { x: 0.1, y: 0.1, width: 0.2, height: 0.2 };
  it("null은 무시", () => {
    expect(addBox([], null)).toEqual([]);
  });
  it("50개 상한", () => {
    let list: ReturnType<typeof addBox> = [];
    for (let i = 0; i < MAX_BOXES + 5; i++) list = addBox(list, box);
    expect(list).toHaveLength(MAX_BOXES);
  });
  it("원본 배열을 바꾸지 않는다", () => {
    const base = [box];
    addBox(base, box);
    removeBox(base, 0);
    expect(base).toHaveLength(1);
  });
  it("해당 번호만 지운다", () => {
    const list = [box, { ...box, x: 0.5 }, { ...box, x: 0.7 }];
    expect(removeBox(list, 1).map((b) => b.x)).toEqual([0.1, 0.7]);
  });
});

describe("boxStyle / sameBoxes / nudgeBox", () => {
  it("퍼센트 문자열", () => {
    expect(boxStyle({ x: 0.25, y: 0.5, width: 0.5, height: 0.125 })).toEqual({ left: "25.000%", top: "50.000%", width: "50.000%", height: "12.500%" });
  });
  it("같은 목록 비교", () => {
    const b = { x: 0.1, y: 0.1, width: 0.2, height: 0.2 };
    expect(sameBoxes([b], [{ ...b }])).toBe(true);
    expect(sameBoxes([b], [{ ...b, x: 0.2 }])).toBe(false);
    expect(sameBoxes([b], [])).toBe(false);
  });
  it("이동은 경계 안에 머문다", () => {
    expect(nudgeBox({ x: 0.9, y: 0, width: 0.1, height: 0.1 }, 0.5, -0.5)).toEqual({ x: 0.9, y: 0, width: 0.1, height: 0.1 });
  });
});

describe("resizeBox", () => {
  it("경계와 최소 크기를 지킨다", () => {
    expect(resizeBox({ x: 0.9, y: 0.9, width: 0.05, height: 0.05 }, 0.5, 0.5)).toEqual({ x: 0.9, y: 0.9, width: expect.closeTo(0.1), height: expect.closeTo(0.1) });
    expect(resizeBox({ x: 0.1, y: 0.1, width: 0.1, height: 0.1 }, -1, -1).width).toBeGreaterThan(0);
  });
  it("기본 상자는 경계 안", () => {
    expect(DEFAULT_BOX.x + DEFAULT_BOX.width).toBeLessThanOrEqual(1);
    expect(DEFAULT_BOX.y + DEFAULT_BOX.height).toBeLessThanOrEqual(1);
  });
});

import { describeBox, focusAfterRemove } from "./redaction-geometry";

describe("키보드 안내", () => {
  it("낭독 설명은 위치·크기 네 값을 모두 담는다", () => {
    expect(describeBox({ x: 0.1, y: 0.25, width: 0.4, height: 0.08 })).toBe("가로 위치 10%, 세로 위치 25%, 폭 40%, 높이 8%");
  });
  it("삭제 뒤 초점: 같은 자리, 마지막이면 앞줄, 없으면 null(추가 버튼)", () => {
    expect(focusAfterRemove(1, 3)).toBe(1);
    expect(focusAfterRemove(2, 2)).toBe(1);
    expect(focusAfterRemove(0, 0)).toBeNull();
  });
});
